package io.zooglass.delivery;

import io.zooglass.access.ActiveViewGrants;
import io.zooglass.access.ViewResource;
import io.zooglass.logging.ViewerLog;
import io.zooglass.runtime.RuntimeConfiguration.OutputExecution;
import io.zooglass.runtime.ViewCoordinator;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.WebSocketSession;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.IdentityHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;

/** Pending admission and ordered transfer. Its monitor never encloses encoding, writer wakes or cleanup callbacks. */
final class ParallelOutput implements AutoCloseable {
    static final CloseStatus OVERLOADED = new CloseStatus(1013, "Output capacity exceeded");
    record Failure(CloseStatus status, ViewerLog.Event event) {}
    interface FailureHandler { void close(WebSocketSession session, OutboundWriter writer, Failure failure); }
    record Metrics(List<Long> workerThreadIds, int pendingMessages, int peakPendingMessages,
                   int activeEncoders, int peakActiveEncoders, long completedJobs,
                   long queueDelayNanos, long encodingNanos, int sessions, boolean terminated) {
        static final Metrics INLINE = new Metrics(List.of(), 0, 0, 0, 0, 0, 0, 0, 0, true);
    }

    private static final class Quota {
        int unfinished;
        boolean detached;
    }

    private static final class Channel {
        final WebSocketSession session;
        final OutboundWriter writer;
        final Quota quota = new Quota();
        final ArrayDeque<Slot> pending = new ArrayDeque<>();
        int count;
        boolean retiring;
        Channel(WebSocketSession session, OutboundWriter writer) { this.session = session; this.writer = writer; }
    }

    private static final class Slot {
        final Channel channel;
        final int count;
        final Long generation;
        final ActiveViewGrants.Lease lease;
        Job job;
        List<OutboundQueue.Frame> frames;
        Failure failure;
        Slot(Channel channel, int count, Long generation, ActiveViewGrants.Lease lease) {
            this.channel = channel;
            this.count = count;
            this.generation = generation;
            this.lease = lease;
        }
    }

    private final OutputExecution settings;
    private final PreparedOutputCodec codec;
    private final OutputWorkers workers;
    private final ActiveViewGrants grants;
    private final FailureHandler onFailure;
    private final Map<WebSocketSession, Channel> channels = new IdentityHashMap<>();
    private int quotas, pending, peakPending, active, peakActive;
    private long completed, queueDelay, encoding;
    private boolean unavailable;

    ParallelOutput(OutputExecution settings, PreparedOutputCodec codec, OutputWorkers workers,
                   ActiveViewGrants grants, FailureHandler onFailure) {
        this.settings = settings;
        this.codec = codec;
        this.workers = workers;
        this.grants = grants;
        this.onFailure = onFailure;
    }

    synchronized boolean available(WebSocketSession session) {
        var existing = channels.get(session);
        return !unavailable && (existing != null ? !existing.retiring : quotas < settings.maxSessions());
    }

    synchronized void register(WebSocketSession session, OutboundWriter writer) {
        if (channels.containsKey(session)) return;
        if (!available(session)) throw new IllegalStateException("No output session quota");
        channels.put(session, new Channel(session, writer));
        quotas++;
    }

    synchronized boolean registered(WebSocketSession session) {
        var channel = channels.get(session);
        return channel != null && !channel.retiring;
    }

    synchronized void remove(WebSocketSession session) {
        Channel channel = channels.remove(session);
        if (channel == null) return;
        retire(channel);
        channel.quota.detached = true;
        if (channel.quota.unfinished == 0) quotas--;
    }

    void fail(WebSocketSession session, Failure failure) {
        List<Runnable> effects = new ArrayList<>();
        synchronized (this) { fail(channels.get(session), failure, effects); }
        effects.forEach(Runnable::run);
    }

    void update(ViewCoordinator.Snapshot snapshot, Map<WebSocketSession, Long> recipients) {
        List<Runnable> effects = new ArrayList<>();
        try {
            OutputCapture.check(snapshot, settings);
        } catch (OutputCapture.Limit limit) {
            synchronized (this) {
                for (var session : recipients.keySet())
                    fail(channels.get(session), new Failure(OVERLOADED, ViewerLog.Event.CAPTURE_LIMIT), effects);
            }
            effects.forEach(Runnable::run);
            return;
        }

        synchronized (this) {
            var job = new Job(snapshot);
            var resource = new ViewResource(snapshot.viewId(), snapshot.entityId());
            recipients.forEach((session, generation) -> {
                var lease = grants == null ? null : grants.capture(session, resource);
                var slot = reserve(session, 1, generation, lease, effects);
                if (slot != null) {
                    slot.job = job;
                    job.owners.add(slot);
                }
            });
            if (!job.owners.isEmpty()) {
                try {
                    workers.execute(job);
                } catch (RuntimeException rejected) {
                    unavailable = true;
                    job.capture = null;
                    for (var slot : job.owners) slot.job = null;
                    job.owners.clear();
                    for (var channel : channels.values())
                        fail(channel, new Failure(CloseStatus.SERVER_ERROR, ViewerLog.Event.OUTPUT_EXECUTOR), effects);
                }
            }
        }
        effects.forEach(Runnable::run);
    }

    void failedOperation(WebSocketSession session, int count, ActiveViewGrants.Lease lease, Failure failure) {
        List<Runnable> effects = new ArrayList<>();
        synchronized (this) {
            var slot = reserve(session, count, null, lease, effects);
            if (slot != null) {
                slot.failure = failure;
                drain(slot.channel, effects);
            }
        }
        effects.forEach(Runnable::run);
    }

    void writeFailed(WebSocketSession session, OutboundWriter writer) {
        List<Runnable> effects = new ArrayList<>();
        synchronized (this) {
            var channel = channels.get(session);
            if (channel != null && channel.writer == writer)
                fail(channel, new Failure(OVERLOADED, ViewerLog.Event.WRITE), effects);
        }
        effects.forEach(Runnable::run);
    }

    void protectedFrames(WebSocketSession session, List<OutboundQueue.Frame> frames) {
        List<Runnable> effects = new ArrayList<>();
        synchronized (this) {
            var slot = reserve(session, frames.size(), null, frames.getFirst().lease(), effects);
            if (slot != null) {
                slot.frames = frames;
                drain(slot.channel, effects);
            }
        }
        effects.forEach(Runnable::run);
    }

    private Slot reserve(WebSocketSession session, int count, Long generation, ActiveViewGrants.Lease lease,
                         List<Runnable> effects) {
        Channel channel = channels.get(session);
        if (channel == null || channel.retiring) return null;
        if (count > settings.pendingMessagesPerSession() - channel.count) {
            fail(channel, new Failure(OVERLOADED, ViewerLog.Event.PENDING_FULL), effects);
            return null;
        }
        var slot = new Slot(channel, count, generation, lease);
        channel.pending.addLast(slot);
        channel.count += count;
        pending += count;
        peakPending = Math.max(peakPending, pending);
        return slot;
    }

    private void fail(Channel channel, Failure failure, List<Runnable> effects) {
        if (channel == null || channel.retiring) return;
        retire(channel);
        effects.add(() -> onFailure.close(channel.session, channel.writer, failure));
    }

    private void retire(Channel channel) {
        if (channel.retiring) return;
        channel.retiring = true;
        for (Slot slot : channel.pending) {
            Job job = slot.job;
            if (job == null) continue;
            job.owners.remove(slot);
            channel.quota.unfinished++;
            job.retired.add(channel.quota);
            if (job.owners.isEmpty() && workers.remove(job)) job.discard();
        }
        pending -= channel.count;
        channel.count = 0;
        channel.pending.clear();
    }

    private void drain(Channel channel, List<Runnable> effects) {
        boolean wake = false;
        while (!channel.pending.isEmpty() && !channel.retiring) {
            Slot slot = channel.pending.getFirst();
            if (slot.job != null) break;
            channel.pending.removeFirst();
            channel.count -= slot.count;
            pending -= slot.count;
            if (grants != null && grants.superseded(slot.lease)) continue;
            if (slot.failure != null) {
                fail(channel, slot.failure, effects);
                break;
            }
            OutboundQueue.Admission admitted = slot.generation == null
                    ? channel.writer.offerProtected(slot.frames)
                    : channel.writer.offerUpdate(slot.generation, slot.frames.getFirst().forLease(slot.lease));
            if (admitted != OutboundQueue.Admission.ACCEPTED) {
                boolean oversized = admitted == OutboundQueue.Admission.TOO_LARGE;
                fail(channel, new Failure(oversized ? CloseStatus.TOO_BIG_TO_PROCESS : OVERLOADED,
                        oversized ? ViewerLog.Event.TOO_LARGE : ViewerLog.Event.FULL), effects);
                break;
            }
            wake = true;
        }
        if (wake && !channel.retiring) effects.add(channel.writer::wake);
    }

    private final class Job implements Runnable {
        ViewCoordinator.Snapshot capture;
        final long queued = System.nanoTime();
        final LinkedHashSet<Slot> owners = new LinkedHashSet<>();
        final List<Quota> retired = new ArrayList<>();

        Job(ViewCoordinator.Snapshot capture) { this.capture = capture; }

        void discard() {
            capture = null;
            for (Quota quota : retired) {
                if (--quota.unfinished == 0 && quota.detached) quotas--;
            }
            retired.clear();
        }

        public void run() {
            long start = System.nanoTime();
            synchronized (ParallelOutput.this) {
                if (capture == null) return;
                if (owners.isEmpty()) { discard(); return; }
                active++;
                peakActive = Math.max(peakActive, active);
                queueDelay += start - queued;
            }

            OutboundQueue.Frame frame = null;
            Failure failure = null;
            try {
                frame = codec.encode(ViewUpdate.from(capture));
            } catch (PreparedOutputCodec.TooLarge limit) {
                failure = new Failure(OVERLOADED, ViewerLog.Event.PREPARED_LIMIT);
            } catch (OutputCapture.Limit limit) {
                failure = new Failure(OVERLOADED, ViewerLog.Event.CAPTURE_LIMIT);
            } catch (RuntimeException unexpected) {
                failure = new Failure(CloseStatus.SERVER_ERROR, ViewerLog.Event.UPDATE);
            } finally {
                List<Runnable> effects = new ArrayList<>();
                synchronized (ParallelOutput.this) {
                    encoding += System.nanoTime() - start;
                    active--;
                    completed++;
                    discard();
                    // Attach all results first: retiring one channel can cancel its later operations.
                    for (Slot slot : owners) {
                        slot.job = null;
                        slot.frames = frame == null ? null : List.of(frame);
                        slot.failure = failure != null || frame != null ? failure
                                : new Failure(CloseStatus.SERVER_ERROR, ViewerLog.Event.UPDATE);
                    }
                    for (Slot slot : owners) drain(slot.channel, effects);
                    owners.clear();
                }
                effects.forEach(Runnable::run);
            }
        }
    }

    synchronized Metrics metrics() {
        return new Metrics(workers.threadIds(), pending, peakPending, active, peakActive, completed,
                queueDelay, encoding, quotas, workers.terminated());
    }

    synchronized void resetMetrics() {
        if (active != 0 || pending != 0) throw new IllegalStateException("Output preparation is not quiescent");
        peakActive = peakPending = 0;
        completed = queueDelay = encoding = 0;
    }

    public void close() {
        synchronized (this) {
            unavailable = true;
            for (WebSocketSession session : List.copyOf(channels.keySet())) remove(session);
        }
        workers.close();
        synchronized (this) {
            if (quotas != 0 || active != 0 || pending != 0)
                throw new IllegalStateException("Output ownership remains after shutdown");
        }
    }
}
