package io.zooglass.runtime;

import io.zooglass.api.ViewSnapshot;
import io.zooglass.embedded.EmbeddedSnapshot;
import io.zooglass.embedded.EmbeddedSubscription;
import io.zooglass.embedded.SubscriptionClosedException;
import io.zooglass.embedded.SubscriptionClosedException.Reason;

import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayDeque;
import java.util.HashSet;
import java.util.List;
import java.util.Optional;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

/** Registration and detachment run under the coordinator monitor. Readers only touch their queue. */
final class EmbeddedSubscriptions {
    private final ViewCoordinator coordinator;
    private final int capacity;
    private final RuntimeConfiguration.Delivery limits;
    private final Set<Handle> active = new HashSet<>();

    EmbeddedSubscriptions(ViewCoordinator coordinator, int capacity) {
        this.coordinator = coordinator;
        this.capacity = capacity;
        this.limits = coordinator.delivery();
    }

    void requireSlot() {
        if (active.size() >= capacity) throw new IllegalStateException("Embedded subscription limit reached");
    }

    EmbeddedSubscription open(EmbeddedSnapshot baseline) {
        var handle = new Handle(this);
        if (!handle.offer(baseline, limits)) {
            throw new SubscriptionClosedException(Reason.SNAPSHOT_TOO_LARGE);
        }
        String viewId = baseline.viewId();
        String entityId = baseline.entityId();
        active.add(handle);
        try {
            handle.detach = coordinator.listenProjected(
                    (view, entity) -> viewId.equals(view) && entityId.equals(entity),
                    snapshot -> deliver(handle, snapshot),
                    (view, entity) -> terminate(handle, Reason.PROJECTION_FAILED));
            return handle;
        } catch (RuntimeException | Error failure) {
            terminate(handle, Reason.PROJECTION_FAILED);
            throw failure;
        }
    }

    private void deliver(Handle handle, ViewSnapshot update) {
        boolean accepted;
        try {
            accepted = handle.offer(EmbeddedValues.snapshot(update), limits);
        } catch (RuntimeException failure) {
            // The coordinator isolates listener errors. A missed update must instead end this stream.
            terminate(handle, Reason.PROJECTION_FAILED);
            return;
        }
        if (!accepted) detach(handle);
    }

    void terminateAll(Reason reason) {
        for (var handle : List.copyOf(active)) terminate(handle, reason);
    }

    private void terminate(Handle handle, Reason reason) {
        handle.finish(reason);
        detach(handle);
    }

    private void detach(Handle handle) {
        if (!active.remove(handle)) return;
        if (handle.detach != null) handle.detach.run();
        // A caller may keep a terminal handle indefinitely. Release its links to the whole runtime.
        handle.detach = null;
        handle.owner = null;
    }

    private record Entry(EmbeddedSnapshot snapshot, int bytes) {}

    private static final class Handle implements EmbeddedSubscription {
        private volatile EmbeddedSubscriptions owner;
        private Runnable detach;
        private final AtomicBoolean reading = new AtomicBoolean();
        private final ArrayDeque<Entry> queue = new ArrayDeque<>();
        private long queuedBytes;
        private Reason terminal;

        Handle(EmbeddedSubscriptions owner) {
            this.owner = owner;
        }

        boolean offer(EmbeddedSnapshot snapshot, RuntimeConfiguration.Delivery limits) {
            String json = snapshot.json();
            long maximum = limits.maxQueuedBytes();
            int bytes = json.length() > maximum ? json.length() : json.getBytes(StandardCharsets.UTF_8).length;
            synchronized (queue) {
                if (terminal != null) return false;
                if (bytes > maximum) {
                    finish(Reason.SNAPSHOT_TOO_LARGE);
                    return false;
                }
                if (queue.size() >= limits.maxQueuedMessages() || queuedBytes + bytes > maximum) {
                    finish(Reason.OVERFLOW);
                    return false;
                }
                queue.addLast(new Entry(snapshot, bytes));
                queuedBytes += bytes;
                queue.notifyAll();
                return true;
            }
        }

        void finish(Reason reason) {
            synchronized (queue) {
                if (terminal != null) return;
                terminal = reason;
                queue.clear();
                queuedBytes = 0;
                queue.notifyAll();
            }
        }

        @Override
        public Optional<EmbeddedSnapshot> next(Duration timeout) throws InterruptedException {
            if (timeout == null || timeout.isNegative()) throw new IllegalArgumentException("Invalid timeout");
            long budget;
            try {
                budget = timeout.toNanos();
            } catch (ArithmeticException overflow) {
                throw new IllegalArgumentException("Timeout must fit in nanoseconds", overflow);
            }
            if (!reading.compareAndSet(false, true)) throw new IllegalStateException("Reader already active");
            try {
                long start = System.nanoTime();
                synchronized (queue) {
                    while (true) {
                        if (terminal != null) throw new SubscriptionClosedException(terminal);
                        if (Thread.interrupted()) throw new InterruptedException();
                        var item = queue.pollFirst();
                        if (item != null) {
                            queuedBytes -= item.bytes();
                            return Optional.of(item.snapshot());
                        }
                        long remaining = budget - (System.nanoTime() - start);
                        if (remaining <= 0) return Optional.empty();
                        TimeUnit.NANOSECONDS.timedWait(queue, remaining);
                    }
                }
            } finally {
                reading.set(false);
            }
        }

        @Override
        public void close() {
            var group = owner;
            if (group != null) {
                synchronized (group.coordinator) {
                    group.terminate(this, Reason.CLOSED);
                }
            }
        }
    }
}
