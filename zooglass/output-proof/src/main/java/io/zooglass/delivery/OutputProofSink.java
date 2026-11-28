package io.zooglass.delivery;

import io.zooglass.access.ActiveViewGrants;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.WebSocketSession;
import java.lang.reflect.Proxy;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Consumer;

/** Bounded controlled transport: actual writer queue/turns, no socket or receiver JSON work. */
final class OutputProofSink implements DeliveryDriver {
    record Captured(String wire, int declaredBytes) {}
    private final ArrayBlockingQueue<Runnable> turns = new ArrayBlockingQueue<>(256);
    private final Thread driver;
    private final AtomicBoolean open = new AtomicBoolean(true);
    private final ArrayList<Captured> frames = new ArrayList<>();
    private volatile boolean stopping;
    private Throwable failure;
    private long retainedUnits;
    private long received;
    final WebSocketSession session;

    OutputProofSink() {
        session = (WebSocketSession) Proxy.newProxyInstance(WebSocketSession.class.getClassLoader(),
                new Class<?>[]{WebSocketSession.class}, (proxy, method, args) -> switch (method.getName()) {
                    case "getId" -> "proof-viewer";
                    case "getAttributes" -> Map.of();
                    case "isOpen" -> open.get();
                    case "hashCode" -> System.identityHashCode(proxy);
                    case "equals" -> proxy == args[0];
                    case "toString" -> "ProofViewer";
                    case "close" -> { open.set(false); yield null; }
                    default -> throw new UnsupportedOperationException("Unexpected transport method " + method.getName());
                });
        driver = Thread.ofPlatform().name("output-proof-writer").start(() -> {
            try {
                while (!stopping || !turns.isEmpty()) {
                    var turn = turns.poll(100, TimeUnit.MILLISECONDS);
                    if (turn != null) turn.run();
                }
            } catch (Throwable problem) { fail(problem); }
        });
    }

    public Writer writer(WebSocketSession ignored, ActiveViewGrants grants) {
        OutputProofFixture.require(grants == null, "Proof expects unprotected fixture");
        return new Writer() {
            private volatile boolean stopped;
            public void execute(Runnable turn) { OutputProofSink.this.execute(() -> { if (!stopped) turn.run(); }); }
            public void send(OutboundQueue.Frame frame, Consumer<Exception> done) {
                if (stopped) return;
                try { capture(frame); done.accept(null); }
                catch (RuntimeException problem) { fail(problem); done.accept(problem); }
            }
            public void stop() { stopped = true; }
        };
    }

    public void execute(Runnable action) {
        if (stopping || !turns.offer(action)) throw new IllegalStateException("Proof writer queue unavailable");
    }

    public void closeSession(WebSocketSession ignored, CloseStatus status) {
        open.set(false);
        fail(new IllegalStateException("Unexpected viewer closure " + status.getCode()));
    }

    private synchronized void capture(OutboundQueue.Frame frame) {
        String wire = frame.message().getPayload();
        // Charge retained UTF-16 plus a bounded one-frame decode/expectation workspace.
        long next = Math.addExact(retainedUnits, Math.addExact(64, 2L * wire.length()));
        if (next > OutputProofFixture.BUFFER_LIMIT - 16L * 1024 * 1024)
            throw new IllegalStateException("Proof verification buffer limit");
        retainedUnits = next;
        frames.add(new Captured(wire, frame.bytes()));
        received++;
        notifyAll();
    }

    synchronized long received() { check(); return received; }

    synchronized void await(long count) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(10);
        while (received < count) {
            check();
            long remaining = deadline - System.nanoTime();
            if (remaining <= 0) throw new IllegalStateException("Proof output did not drain");
            TimeUnit.NANOSECONDS.timedWait(this, remaining);
        }
        check();
    }

    synchronized List<Captured> take() {
        check();
        var result = List.copyOf(frames);
        frames.clear(); retainedUnits = 0;
        return result;
    }

    synchronized void fail(Throwable problem) {
        if (failure == null) failure = problem;
        notifyAll();
    }

    synchronized void check() {
        if (failure != null) throw new IllegalStateException("Proof transport failed", failure);
    }

    public void close() {
        stopping = true;
        try { driver.join(2000); }
        catch (InterruptedException interrupted) { Thread.currentThread().interrupt(); throw new IllegalStateException(interrupted); }
        if (driver.isAlive()) throw new IllegalStateException("Proof writer did not terminate");
        check();
    }
}
