package io.zooglass.client;

import java.net.http.HttpClient;
import java.util.Objects;
import java.util.concurrent.TimeUnit;

/** One synchronous delivery at a time. Interrupt the calling thread to cancel an episode. */
public final class Producer implements AutoCloseable {
    private final ProducerSettings settings;
    private final HttpClient client;
    private boolean closed;
    private boolean delivering;
    private WebSocketAttempt active;

    public Producer(ProducerSettings settings) {
        this.settings = Objects.requireNonNull(settings);
        this.client = HttpClient.newBuilder()
                .followRedirects(HttpClient.Redirect.NEVER)
                .proxy(HttpClient.Builder.NO_PROXY).build();
    }

    public DeliveryResult deliver(PreparedPublication publication) {
        Objects.requireNonNull(publication).requireByteLimit(settings.maxPublicationBytes);
        synchronized (this) {
            if (delivering) throw new IllegalStateException("A producer permits only one active delivery");
            delivering = true;
        }
        int attempts = 0;
        boolean mayHaveSent = false;
        boolean terminalFailure = false;
        Receipt processingFailure = null;
        var reason = DeliveryResult.Reason.NETWORK;
        long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(settings.episodeTimeoutMs);
        try {
            while (attempts < settings.maxAttempts) {
                synchronized (this) {
                    if (closed || Thread.currentThread().isInterrupted()) break;
                    long remaining = deadline - System.nanoTime();
                    if (remaining <= 0) { reason = DeliveryResult.Reason.DEADLINE; break; }
                    if (attempts > 0) {
                        long backoff = TimeUnit.MILLISECONDS.toNanos(attempts * 250L);
                        boolean cannotFit = backoff >= remaining;
                        long resume = System.nanoTime() + Math.min(backoff, remaining);
                        while (!closed && resume - System.nanoTime() > 0) {
                            TimeUnit.NANOSECONDS.timedWait(this, resume - System.nanoTime());
                        }
                        if (closed) break;
                        if (cannotFit || deadline - System.nanoTime() <= 0) {
                            reason = DeliveryResult.Reason.DEADLINE;
                            break;
                        }
                    }
                    active = new WebSocketAttempt(settings, publication,
                            Math.min(deadline, System.nanoTime()
                                    + TimeUnit.MILLISECONDS.toNanos(settings.stepTimeoutMs)));
                    attempts++;
                    active.start(client);
                }
                WebSocketAttempt.Result result;
                try {
                    result = active.await();
                } finally {
                    synchronized (this) {
                        active.close();
                        mayHaveSent |= active.mayHaveSent();
                        active = null;
                    }
                }
                if (result.receipt() != null) {
                    if (!result.receipt().status().equals("failed")) {
                        return new DeliveryResult.Received(result.receipt(), attempts);
                    }
                    processingFailure = result.receipt();
                    reason = DeliveryResult.Reason.PROCESSING_FAILURE;
                } else {
                    reason = result.reason();
                    if (!result.retry()) { terminalFailure = true; break; }
                }
            }
            if (!terminalFailure && deadline - System.nanoTime() <= 0) reason = DeliveryResult.Reason.DEADLINE;
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            reason = DeliveryResult.Reason.ABORTED;
        } finally {
            synchronized (this) { delivering = false; }
        }
        synchronized (this) {
            if (closed) reason = DeliveryResult.Reason.CLOSED;
            else if (Thread.currentThread().isInterrupted()) reason = DeliveryResult.Reason.ABORTED;
        }
        return new DeliveryResult.Unresolved(publication, reason, attempts, mayHaveSent, processingFailure);
    }

    @Override public synchronized void close() {
        if (closed) return;
        closed = true;
        if (active != null) active.close();
        notifyAll();
        client.shutdownNow();
    }
}
