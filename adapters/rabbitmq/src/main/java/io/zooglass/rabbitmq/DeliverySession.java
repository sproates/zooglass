package io.zooglass.rabbitmq;

import com.rabbitmq.client.Channel;
import com.rabbitmq.client.MalformedFrameException;
import com.rabbitmq.client.RecoverableChannel;
import com.rabbitmq.client.ShutdownSignalException;
import java.io.IOException;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Duration;
import java.util.HexFormat;
import java.util.Objects;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import java.util.function.LongSupplier;

/** A single manual-ack subscription. Only the owner calls next, acknowledge and close. */
public final class DeliverySession implements AutoCloseable {
    public enum Reason { CANCELLED, LOCAL_DELIVERY_TIMEOUT, CHANNEL_SHUTDOWN, BODY_LIMIT, FRAME_LIMIT, INVALID_DELIVERY,
                         MAILBOX_OVERFLOW, ACK_UNCERTAIN, CLOSED }

    /** Opaque acknowledgement authority. Identical numeric tags on two channels are unrelated. */
    public static final class Delivery {
        private final long tag;
        private final byte[] body;
        private final long receivedNanos;
        private Delivery(long tag, byte[] body, long receivedNanos) {
            this.tag = tag;
            this.body = body.clone();
            this.receivedNanos = receivedNanos;
        }
        public long tag() { return tag; }
        public byte[] body() { return body.clone(); }
    }

    private record Failure(Reason reason, byte[] body) {}

    public static final class Stopped extends IOException {
        private final Failure failure;
        private Stopped(Failure failure) {
            super("RabbitMQ delivery session stopped: " + failure.reason());
            this.failure = failure;
        }
        public Reason reason() { return failure.reason(); }
        /** Computed by the owner only. A refusal before a body callback carries no digest. */
        public String bodyDigest() {
            if (failure.body() == null) return null;
            try { return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(failure.body())); }
            catch (NoSuchAlgorithmException impossible) { throw new IllegalStateException(impossible); }
        }
    }

    private final Channel channel;
    private final AdapterConfig config;
    private final LongSupplier nanoTime;
    private final long deliveryTimeoutNanos;
    private final String consumerTag = "zooglass-" + UUID.randomUUID();
    private Delivery queued;
    private Delivery inFlight;
    private long lastTag;
    private Failure failure;
    private boolean closed;

    private DeliverySession(Channel channel, AdapterConfig config, LongSupplier nanoTime) {
        this.channel = Objects.requireNonNull(channel);
        this.config = Objects.requireNonNull(config);
        this.nanoTime = Objects.requireNonNull(nanoTime);
        deliveryTimeoutNanos = TimeUnit.MILLISECONDS.toNanos(config.queueLimits().consumerTimeoutMs());
    }

    public static DeliverySession open(Channel channel, AdapterConfig config) throws IOException {
        return open(channel, config, System::nanoTime);
    }

    static DeliverySession open(Channel channel, AdapterConfig config, LongSupplier nanoTime) throws IOException {
        var session = new DeliverySession(channel, config, nanoTime);
        try {
            if (channel instanceof RecoverableChannel)
                throw new IllegalArgumentException("A non-recovering raw RabbitMQ channel is required");
            channel.addShutdownListener(session::shutdown);
            channel.basicQos(1);
            String registered = channel.basicConsume(config.queue(), false, session.consumerTag,
                    // Sample before acquiring the monitor so a queued callback cannot extend its budget.
                    (tag, delivery) -> session.received(tag, delivery, nanoTime.getAsLong()),
                    ignored -> session.stop(Reason.CANCELLED, null),
                    (ignored, signal) -> session.shutdown(signal));
            if (!session.consumerTag.equals(registered)) throw new IOException("Subscription tag differs");
            session.checkLive();
            return session;
        } catch (IOException | RuntimeException | Error problem) {
            try { session.close(); } catch (Exception cleanup) { problem.addSuppressed(cleanup); }
            throw problem;
        }
    }

    private synchronized void received(String tag, com.rabbitmq.client.Delivery delivery, long receivedNanos) {
        if (failure != null) return;
        if (delivery == null) {
            stop(Reason.INVALID_DELIVERY, null);
            return;
        }
        byte[] body = delivery.getBody();
        if (body != null && body.length > InputMapping.BODY_BYTES) {
            stop(Reason.BODY_LIMIT, null);
            return;
        }
        var envelope = delivery.getEnvelope();
        var properties = delivery.getProperties();
        if (body == null || envelope == null || properties == null || !consumerTag.equals(tag)
                || envelope.getDeliveryTag() <= lastTag || !config.exchange().equals(envelope.getExchange())
                || envelope.getRoutingKey() == null || !config.routingKeys().contains(envelope.getRoutingKey())
                || !Integer.valueOf(2).equals(properties.getDeliveryMode())
                || properties.getExpiration() != null || properties.getPriority() != null) {
            stop(Reason.INVALID_DELIVERY, body);
            return;
        }
        if (queued != null || inFlight != null) {
            stop(Reason.MAILBOX_OVERFLOW, body);
            return;
        }
        lastTag = envelope.getDeliveryTag();
        queued = new Delivery(lastTag, body, receivedNanos);
        notifyAll();
    }

    private void shutdown(ShutdownSignalException signal) {
        // These are explicit pre-callback size refusals in the pinned 5.38.0 client.
        Throwable cause = signal;
        for (int i = 0; cause != null && i < 8; i++, cause = cause.getCause()) {
            String detail = cause.getMessage();
            if (cause instanceof IllegalStateException && detail != null && detail.startsWith("Message body is too large (")) {
                stop(Reason.BODY_LIMIT, null);
                return;
            }
            if (cause instanceof MalformedFrameException && detail != null && detail.startsWith("Frame size is invalid (")) {
                stop(Reason.FRAME_LIMIT, null);
                return;
            }
        }
        stop(Reason.CHANNEL_SHUTDOWN, null);
    }

    private synchronized void stop(Reason reason, byte[] body) {
        if (failure == null) {
            failure = new Failure(reason, body == null ? null : body.clone());
            queued = null;
            inFlight = null;
            notifyAll();
        }
    }

    /** Called with the session monitor held, including immediately before an ACK reservation. */
    private void observeFailure() {
        if (failure != null) return;
        if (!channel.isOpen()) {
            shutdown(channel.getCloseReason());
            return;
        }
        Delivery active = queued != null ? queued : inFlight;
        if (active != null && nanoTime.getAsLong() - active.receivedNanos >= deliveryTimeoutNanos)
            stop(Reason.LOCAL_DELIVERY_TIMEOUT, active.body);
    }

    public synchronized void checkLive() throws Stopped {
        observeFailure();
        if (failure != null) throw new Stopped(failure);
    }

    public synchronized Delivery next(Duration timeout) throws Stopped, InterruptedException {
        if (timeout.isNegative()) throw new IllegalArgumentException("Negative delivery wait");
        checkLive();
        if (inFlight != null) throw new IllegalStateException("A delivery already has acknowledgement authority");
        long remaining = timeout.toNanos();
        long deadline = System.nanoTime() + remaining;
        while (queued == null && remaining > 0) {
            TimeUnit.NANOSECONDS.timedWait(this, remaining);
            checkLive();
            remaining = deadline - System.nanoTime();
        }
        inFlight = queued;
        queued = null;
        return inFlight;
    }

    public void acknowledge(Delivery delivery) throws Stopped {
        synchronized (this) {
            checkLive();
            if (delivery == null || delivery != inFlight)
                throw new IllegalStateException("Delivery does not own this session's acknowledgement");
            // Reserve this one write on the captured raw channel. A later cancellation may race
            // that write, but cannot redirect it or permit another acknowledgement for this tag.
            inFlight = null;
        }
        try { channel.basicAck(delivery.tag(), false); }
        catch (IOException | RuntimeException uncertain) { stop(Reason.ACK_UNCERTAIN, null); }
        checkLive();
    }

    @Override public void close() throws IOException {
        Failure before;
        synchronized (this) {
            if (closed) return;
            closed = true;
            observeFailure();
            before = failure;
            stop(Reason.CLOSED, null);
        }
        // Closing is an owner operation. No broker callback waits for this channel RPC.
        if (before == null) {
            if (channel.isOpen()) channel.abort();
        } else {
            var stopped = new Stopped(before);
            try { if (channel.isOpen()) channel.abort(); }
            catch (IOException | RuntimeException cleanup) { stopped.addSuppressed(cleanup); }
            throw stopped;
        }
    }
}
