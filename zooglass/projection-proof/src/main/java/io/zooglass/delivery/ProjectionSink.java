package io.zooglass.delivery;

import io.zooglass.access.ActiveViewGrants;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.WebSocketSession;

import java.lang.reflect.Proxy;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;

import static io.zooglass.delivery.ProjectionFixture.require;

/** A single platform thread executes real writer turns. Only the socket handoff is controlled. */
final class ProjectionSink implements DeliveryDriver {
    record Captured(String wire, int declaredBytes) {
    }

    record Progress(long received, long callbacks, long accepted, long completed) {
        boolean drained(long expected) {
            return received == expected && callbacks == expected && accepted == completed;
        }
    }

    private final ArrayDeque<Runnable> turns = new ArrayDeque<>();
    private final ArrayList<Captured> frames = new ArrayList<>();
    private final Thread thread;
    private boolean stopping;
    private Throwable failure;
    private long received;
    private long callbacks;
    private long accepted;
    private long completed;
    private long retainedBytes;

    final WebSocketSession session = (WebSocketSession) Proxy.newProxyInstance(
            WebSocketSession.class.getClassLoader(), new Class<?>[] {WebSocketSession.class},
            (proxy, method, args) -> switch (method.getName()) {
                case "getId" -> "projection-proof-viewer";
                case "getAttributes" -> Map.of();
                case "isOpen" -> true;
                case "hashCode" -> System.identityHashCode(proxy);
                case "equals" -> proxy == args[0];
                case "toString" -> "ProjectionProofViewer";
                default -> throw new UnsupportedOperationException(method.getName());
            });

    ProjectionSink() {
        thread = Thread.ofPlatform().name("projection-proof-writer").start(this::run);
    }

    long threadId() {
        return thread.threadId();
    }

    private void run() {
        try {
            while (true) {
                Runnable turn;
                synchronized (this) {
                    while (turns.isEmpty() && !stopping) {
                        wait();
                    }
                    if (turns.isEmpty()) {
                        return;
                    }
                    turn = turns.removeFirst();
                }
                turn.run();
                synchronized (this) {
                    completed++;
                    notifyAll();
                }
            }
        } catch (Throwable problem) {
            synchronized (this) {
                failure = problem;
                notifyAll();
            }
        }
    }

    @Override
    public Writer writer(WebSocketSession viewer, ActiveViewGrants grants) {
        require(viewer == session && grants == null, "Unexpected proof viewer or grant");
        return new Writer() {
            private volatile boolean stopped;

            @Override
            public void execute(Runnable turn) {
                ProjectionSink.this.execute(() -> {
                    if (!stopped) {
                        turn.run();
                    }
                });
            }

            @Override
            public void send(OutboundQueue.Frame frame, Consumer<Exception> done) {
                require(!stopped, "Handoff on stopped writer");
                capture(frame);
                // OutboundWriter.complete can synchronously accept another turn here.
                done.accept(null);
                synchronized (ProjectionSink.this) {
                    callbacks++;
                    ProjectionSink.this.notifyAll();
                }
            }

            @Override
            public void stop() {
                stopped = true;
            }
        };
    }

    @Override
    public synchronized void execute(Runnable action) {
        check();
        require(!stopping && turns.size() < 256, "Writer queue unavailable");
        turns.addLast(action);
        accepted++;
        notifyAll();
    }

    @Override
    public synchronized void closeSession(WebSocketSession session, CloseStatus status) {
        failure = new IllegalStateException("Unexpected session closure " + status.getCode());
        notifyAll();
    }

    private synchronized void capture(OutboundQueue.Frame frame) {
        String wire = frame.message().getPayload();
        // Fixed shape caps the largest history at 576 entries. Reserve 16 MiB for one decoded
        // frame, its expected and canonical forms, and the bounded receipt/input inventory.
        require(wire.length() <= 256 * 1024 && frames.size() < ProjectionFixture.MEASURED,
                "Frame exceeds verification inventory");
        retainedBytes = Math.addExact(retainedBytes, 64L + 2L * wire.length());
        require(retainedBytes <= ProjectionFixture.BUFFER_LIMIT - 16L * 1024 * 1024,
                "Verification retention budget exceeded");
        frames.add(new Captured(wire, frame.bytes()));
        received++;
        notifyAll();
    }

    synchronized Progress progress() {
        check();
        return new Progress(received, callbacks, accepted, completed);
    }

    /**
     * Credit release needs a captured frame. The terminal fence also needs callback and turn
     * completion.
     */
    synchronized void await(long expected, boolean fullDrain) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(10);
        while (received < expected || (fullDrain && (callbacks != received || accepted != completed))) {
            check();
            long remaining = deadline - System.nanoTime();
            require(remaining > 0, "Timed out draining writer");
            TimeUnit.NANOSECONDS.timedWait(this, remaining);
        }
        check();
        if (fullDrain) {
            require(progress().drained(expected), "Unexpected frame after drain");
        }
    }

    synchronized List<Captured> take() {
        check();
        var result = List.copyOf(frames);
        frames.clear();
        retainedBytes = 0;
        return result;
    }

    private void check() {
        if (failure != null) {
            throw new IllegalStateException("Controlled writer failed", failure);
        }
    }

    @Override
    public void close() {
        synchronized (this) {
            stopping = true;
            notifyAll();
        }
        try {
            thread.join(2000);
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException("Interrupted while closing writer", interrupted);
        }
        synchronized (this) {
            require(!thread.isAlive(), "Writer did not stop");
            check();
            require(accepted == completed && received == callbacks, "Undrained writer at close");
        }
    }
}
