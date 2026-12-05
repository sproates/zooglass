package io.zooglass.rabbitmq;

import com.rabbitmq.client.*;
import io.zooglass.rabbitmq.journal.Journal;
import java.io.IOException;
import java.lang.reflect.InvocationHandler;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;
import static io.zooglass.rabbitmq.DeliverySession.Reason;

/** Controls the Java client's actual callback interfaces at cancellation and ACK write boundaries. */
public final class DeliverySessionTest {
    private static final AdapterConfig CONFIG = new AdapterConfig("127.0.0.1", 5672, 15672, "fixture",
            "/", "events", "input", List.of("orders"), new AdapterConfig.QueueLimits(100, 1048576, 60000),
            new InputMapping.Source("feed", "e", "type", List.of(new InputMapping.RequiredField("view", "field"))),
            "http://127.0.0.1:9090", "queue-history", "target-history", new Journal.Limits(10, 65536, 2048, 2),
            new BrokerSecurity("loopback-plaintext", "adapter", null));
    private static final AMQP.BasicProperties PERSISTENT = new AMQP.BasicProperties.Builder().deliveryMode(2).build();
    private static final byte[] BODY = "hello".getBytes(StandardCharsets.UTF_8);
    private static final Duration NOW = Duration.ZERO;

    private record Ack(long tag, boolean multiple) {}
    private interface Operation { void run() throws Exception; }

    /** No alternate broker abstraction in production; unexpected Channel calls fail the test. */
    private static final class RawChannel implements InvocationHandler {
        final Channel channel;
        boolean open = true;
        boolean failSubscription;
        boolean failAck;
        int prefetch;
        int closes;
        String consumerTag;
        DeliverCallback delivery;
        CancelCallback cancel;
        ShutdownListener shutdown;
        final List<Ack> acks = new ArrayList<>();
        final CountDownLatch writeStarted = new CountDownLatch(1);
        CountDownLatch finishWrite;

        RawChannel() { this(Channel.class); }
        RawChannel(Class<? extends Channel> type) {
            channel = (Channel) Proxy.newProxyInstance(type.getClassLoader(), new Class<?>[]{type}, this);
        }

        @Override public Object invoke(Object proxy, Method method, Object[] args) throws Exception {
            return switch (method.getName()) {
                case "addShutdownListener" -> { shutdown = (ShutdownListener) args[0]; yield null; }
                case "basicQos" -> {
                    require(args.length == 1 && (int) args[0] == 1, "Prefetch was not exactly one");
                    prefetch++;
                    yield null;
                }
                case "basicConsume" -> {
                    require(prefetch == 1 && "input".equals(args[0]) && Boolean.FALSE.equals(args[1]) && args.length == 6,
                            "Subscribed before QoS or without manual ACK and lifecycle callbacks");
                    if (failSubscription) throw new IOException("Subscription refused");
                    consumerTag = (String) args[2];
                    delivery = (DeliverCallback) args[3];
                    cancel = (CancelCallback) args[4];
                    yield consumerTag;
                }
                case "basicAck" -> {
                    acks.add(new Ack((long) args[0], (boolean) args[1]));
                    writeStarted.countDown();
                    if (finishWrite != null && !finishWrite.await(5, TimeUnit.SECONDS))
                        throw new AssertionError("Callback waited on the ACK write");
                    if (failAck) throw new IOException("ACK write result unknown");
                    yield null;
                }
                case "isOpen" -> open;
                case "getCloseReason" -> null;
                case "abort" -> { closes++; open = false; yield null; }
                case "toString" -> "controlled raw channel";
                default -> throw new AssertionError("Unexpected broker operation " + method.getName());
            };
        }

        void send(long tag) throws IOException { send(tag, "events", "orders", PERSISTENT, BODY); }
        void send(long tag, String exchange, String key, AMQP.BasicProperties properties, byte[] body) throws IOException {
            delivery.handle(consumerTag, new com.rabbitmq.client.Delivery(new Envelope(tag, false, exchange, key), properties, body));
        }
    }

    private static void require(boolean value, String message) {
        if (!value) throw new AssertionError(message);
    }

    private static DeliverySession.Stopped stopped(Reason reason, Operation operation) throws Exception {
        try { operation.run(); }
        catch (DeliverySession.Stopped stopped) {
            require(stopped.reason() == reason, "Expected " + reason + ", got " + stopped.reason());
            return stopped;
        }
        throw new AssertionError("Expected stop " + reason);
    }

    private static void invalidToken(Operation operation) throws Exception {
        try { operation.run(); }
        catch (IllegalStateException expected) { return; }
        throw new AssertionError("Stale token retained ACK authority");
    }

    private static void ownership() throws Exception {
        var first = new RawChannel();
        var old = DeliverySession.open(first.channel, CONFIG);
        byte[] original = BODY.clone();
        first.send(1, "events", "orders", PERSISTENT, original);
        original[0] = 0;
        var oldToken = old.next(NOW);
        require(oldToken.tag() == 1 && oldToken.body()[0] == 'h', "Mutable callback body escaped");
        oldToken.body()[0] = 0;
        require(oldToken.body()[0] == 'h', "Mutable return changed stored delivery");
        first.cancel.handle(first.consumerTag);
        require(first.open, "Cancellation closed the raw channel in its callback");
        stopped(Reason.CANCELLED, () -> old.acknowledge(oldToken));
        stopped(Reason.CANCELLED, old::close);
        require(first.acks.isEmpty() && first.closes == 1, "Cancelled delivery acknowledged or channel leaked");

        var second = new RawChannel();
        try (var current = DeliverySession.open(second.channel, CONFIG)) {
            require(current.next(NOW) == null, "No-delivery poll produced a token");
            second.send(1);
            var next = current.next(NOW);
            invalidToken(() -> current.acknowledge(oldToken));
            require(second.acks.isEmpty(), "Old tag acknowledged on a replacement channel");
            current.acknowledge(next);
            invalidToken(() -> current.acknowledge(next));
            second.send(2);
            current.acknowledge(current.next(NOW));
        }
        require(second.acks.equals(List.of(new Ack(1, false), new Ack(2, false))) && second.closes == 1,
                "Expected only individual acknowledgements on current channel");
    }

    private static void localDeadlines() throws Exception {
        long budget = TimeUnit.MILLISECONDS.toNanos(CONFIG.queueLimits().consumerTimeoutMs());
        for (String action : List.of("next", "checkLive", "acknowledge", "close")) {
            // Elapsed-time subtraction remains valid even if the monotonic counter wraps.
            var clock = new AtomicLong(Long.MAX_VALUE - budget / 2);
            var raw = new RawChannel();
            var session = DeliverySession.open(raw.channel, CONFIG, clock::get);
            raw.send(1);
            var token = action.equals("next") ? null : session.next(NOW);
            clock.addAndGet(budget - 1);
            session.checkLive();
            clock.incrementAndGet();
            Operation operation = switch (action) {
                case "next" -> () -> session.next(NOW);
                case "checkLive" -> session::checkLive;
                case "acknowledge" -> () -> session.acknowledge(token);
                default -> session::close;
            };
            var failure = stopped(Reason.LOCAL_DELIVERY_TIMEOUT, operation);
            require("2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824".equals(failure.bodyDigest()),
                    "Local timeout lost the original body witness");
            if (!action.equals("close")) stopped(Reason.LOCAL_DELIVERY_TIMEOUT, session::close);
            require(raw.acks.isEmpty() && raw.closes == 1, "Elapsed delivery acknowledged or channel leaked");
        }

        var clock = new AtomicLong();
        var raw = new RawChannel();
        try (var session = DeliverySession.open(raw.channel, CONFIG, clock::get)) {
            clock.addAndGet(2 * budget); // Idle time before the first delivery does not consume its budget.
            raw.send(1);
            clock.addAndGet(budget - 1);
            session.acknowledge(session.next(NOW));
            raw.send(2);
            clock.addAndGet(budget - 1);
            session.acknowledge(session.next(NOW));
        }
        require(raw.acks.equals(List.of(new Ack(1, false), new Ack(2, false))), "Delivery deadlines were shared");
    }

    private static void callbackAgeIncludesMonitorWait() throws Exception {
        var raw = new RawChannel();
        var clock = new AtomicLong();
        var sampled = new CountDownLatch(1);
        var session = DeliverySession.open(raw.channel, CONFIG, () -> {
            long now = clock.get();
            sampled.countDown();
            return now;
        });
        try (var executor = Executors.newSingleThreadExecutor()) {
            java.util.concurrent.Future<?> callback;
            synchronized (session) {
                callback = executor.submit(() -> { raw.send(1); return null; });
                require(sampled.await(2, TimeUnit.SECONDS), "Callback waited for the monitor before measuring age");
                clock.addAndGet(TimeUnit.MILLISECONDS.toNanos(CONFIG.queueLimits().consumerTimeoutMs()));
            }
            callback.get(2, TimeUnit.SECONDS);
        }
        stopped(Reason.LOCAL_DELIVERY_TIMEOUT, () -> session.next(NOW));
        stopped(Reason.LOCAL_DELIVERY_TIMEOUT, session::close);
        require(raw.acks.isEmpty(), "Delayed callback retained acknowledgement authority");
    }

    private static void metadata() throws Exception {
        for (String defect : List.of("exchange", "key", "transient", "missing-mode", "expiration", "priority", "no-tag")) {
            var raw = new RawChannel();
            var session = DeliverySession.open(raw.channel, CONFIG);
            var props = new AMQP.BasicProperties.Builder();
            if (!defect.equals("missing-mode")) props.deliveryMode(defect.equals("transient") ? 1 : 2);
            if (defect.equals("expiration")) props.expiration("120000");
            if (defect.equals("priority")) props.priority(0);
            raw.send(defect.equals("no-tag") ? 0 : 1, defect.equals("exchange") ? "" : "events",
                    defect.equals("key") ? "other" : "orders", props.build(), BODY);
            var failure = stopped(Reason.INVALID_DELIVERY, () -> session.next(NOW));
            require("2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824".equals(failure.bodyDigest()),
                    "Original body digest missing for " + defect);
            stopped(Reason.INVALID_DELIVERY, session::close);
            require(raw.acks.isEmpty(), "Rejected metadata was acknowledged");
        }
    }

    private static void failures() throws Exception {
        for (boolean alreadyTaken : List.of(false, true)) {
            var raw = new RawChannel();
            var session = DeliverySession.open(raw.channel, CONFIG);
            raw.send(1);
            if (alreadyTaken) session.next(NOW);
            raw.send(2);
            stopped(Reason.MAILBOX_OVERFLOW, session::checkLive);
            stopped(Reason.MAILBOX_OVERFLOW, session::close);
            require(raw.acks.isEmpty(), "Overflow authorised an ACK");
        }
        var raw = new RawChannel();
        var session = DeliverySession.open(raw.channel, CONFIG);
        raw.send(1);
        var token = session.next(NOW);
        raw.failAck = true;
        stopped(Reason.ACK_UNCERTAIN, () -> session.acknowledge(token));
        stopped(Reason.ACK_UNCERTAIN, () -> session.acknowledge(token));
        stopped(Reason.ACK_UNCERTAIN, session::close);
        require(raw.acks.equals(List.of(new Ack(1, false))), "Retried an uncertain ACK");

        var rejected = new RawChannel();
        rejected.failSubscription = true;
        try { DeliverySession.open(rejected.channel, CONFIG); throw new AssertionError("Opened refused subscription"); }
        catch (IOException expected) { require(rejected.closes == 1, "Failed startup leaked channel"); }
        var auto = new RawChannel(RecoverableChannel.class);
        try { DeliverySession.open(auto.channel, CONFIG); throw new AssertionError("Opened automatically recovering channel"); }
        catch (IllegalArgumentException expected) { require(auto.closes == 1 && auto.prefetch == 0, "Recovering channel used"); }
    }

    private static void shutdownBeforeCallback() throws Exception {
        for (Reason reason : List.of(Reason.BODY_LIMIT, Reason.FRAME_LIMIT, Reason.CHANNEL_SHUTDOWN)) {
            var raw = new RawChannel();
            var session = DeliverySession.open(raw.channel, CONFIG);
            Throwable cause = switch (reason) {
                case BODY_LIMIT -> new IllegalStateException("Message body is too large (32769), maximum configured size is 32769.");
                case FRAME_LIMIT -> new MalformedFrameException("Frame size is invalid (8193), maximum configured size is 8192.");
                default -> new IOException("connection lost");
            };
            // AMQConnection.startShutdown explicitly attaches the underlying I/O or assembler failure.
            var signal = new ShutdownSignalException(true, false, null, null);
            signal.initCause(cause);
            raw.shutdown.shutdownCompleted(signal);
            require(stopped(reason, () -> session.next(NOW)).bodyDigest() == null, "Fabricated a body digest");
            stopped(reason, session::close);
        }
    }

    private static void cancellationDuringWrite() throws Exception {
        var raw = new RawChannel();
        raw.finishWrite = new CountDownLatch(1);
        var session = DeliverySession.open(raw.channel, CONFIG);
        raw.send(1);
        var token = session.next(NOW);
        try (var worker = Executors.newSingleThreadExecutor()) {
            var result = worker.submit(() -> stopped(Reason.CANCELLED, () -> session.acknowledge(token)));
            try {
                require(raw.writeStarted.await(3, TimeUnit.SECONDS), "ACK was not reserved");
                raw.cancel.handle(raw.consumerTag);
                stopped(Reason.CANCELLED, session::checkLive);
            } finally { raw.finishWrite.countDown(); }
            result.get(3, TimeUnit.SECONDS);
        }
        require(raw.acks.equals(List.of(new Ack(1, false))), "Reserved ACK redelivered or redirected");
        stopped(Reason.CANCELLED, session::close);
    }

    public static void main(String[] args) throws Exception {
        localDeadlines();
        callbackAgeIncludesMonitorWait();
        ownership();
        metadata();
        failures();
        shutdownBeforeCallback();
        cancellationDuringWrite();
        System.out.println("RabbitMQ captured-channel delivery session contracts passed");
    }

    private DeliverySessionTest() {}
}
