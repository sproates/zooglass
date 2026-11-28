package io.zooglass.delivery;

import io.zooglass.access.AdmissionAccess;
import io.zooglass.runtime.OutputProofRuntime;
import io.zooglass.runtime.Publication;
import io.zooglass.runtime.PublicationOutcome;
import io.zooglass.runtime.ViewCoordinator;
import java.lang.management.ManagementFactory;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

/** One fixed shape/arm process. Launch only through the prepared-artifact campaign runner. */
public final class OutputProofHost {
    private static final int WARM_BATCHES = 4;
    private static final int MEASURED_BATCHES = 128;
    private static final com.sun.management.ThreadMXBean THREADS =
            (com.sun.management.ThreadMXBean) ManagementFactory.getThreadMXBean();

    public static void main(String[] args) throws Exception {
        if (args.length != 3) throw new IllegalArgumentException("shape arm output.json");
        OutputProofFixture.require(Runtime.getRuntime().availableProcessors() >= 4, "Four logical CPUs required");
        OutputProofFixture.require(THREADS.isThreadCpuTimeSupported()
                && THREADS.isThreadAllocatedMemorySupported(), "Thread CPU/allocation counters required");
        THREADS.setThreadCpuTimeEnabled(true);
        THREADS.setThreadAllocatedMemoryEnabled(true);
        var fixture = new OutputProofFixture(args[0], args[1]);
        var results = new ArrayList<Map<String, Object>>();
        for (int batch = 0; batch < WARM_BATCHES + MEASURED_BATCHES; batch++) {
            var result = batch(fixture, OutputProofFixture.MEASURED, true);
            if (batch >= WARM_BATCHES) results.add(result);
        }
        long elapsed = results.stream().mapToLong(row -> (long) row.get("elapsedNanos")).sum();
        long cpu = results.stream().mapToLong(row -> (long) row.get("eligibleCpuNanos")).sum();
        var report = new LinkedHashMap<String, Object>();
        report.put("format", "output-component-process/v2");
        report.put("shape", args[0]); report.put("arm", args[1]);
        report.put("status", elapsed >= TimeUnit.SECONDS.toNanos(1) ? "valid" : "inconclusive");
        report.put("reason", elapsed >= TimeUnit.SECONDS.toNanos(1) ? "complete" : "measuredDurationBelowOneSecond");
        report.put("warmupBatches", WARM_BATCHES); report.put("measuredBatches", MEASURED_BATCHES);
        report.put("elapsedNanos", elapsed); report.put("eligibleCpuNanos", cpu);
        report.put("cpuRatio", (double) cpu / elapsed);
        report.put("java", System.getProperty("java.runtime.version"));
        report.put("processors", Runtime.getRuntime().availableProcessors());
        report.put("batches", results);
        Files.writeString(Path.of(args[2]), OutputProofFixture.JSON.writeValueAsString(report) + "\n");
    }

    static Map<String, Object> correctnessBatch(String shape, String arm) throws Exception {
        return batch(new OutputProofFixture(shape, arm), 16, false);
    }

    private static Map<String, Object> batch(OutputProofFixture fixture, int publications, boolean timed) throws Exception {
        try (var runtime = OutputProofRuntime.create(fixture.configuration()); var sink = new OutputProofSink()) {
            var broadcaster = new SnapshotBroadcaster(OutputProofFixture.JSON, runtime, new AdmissionAccess(), sink);
            try {
                int[] sequence = new int[fixture.active + 84];
                long version = 0;
                for (int index = 0; index < sequence.length; index++) {
                    for (int n = 0; n < (index < fixture.active ? 32 : 1); n++) {
                        var outcome = runtime.apply(fixture.event(index, ++sequence[index]));
                        fixture.verifyReceipt(outcome, index, sequence[index], ++version);
                    }
                }
                broadcaster.registerSession(sink.session);
                for (int index = 0; index < fixture.active; index++) {
                    long before = sink.received();
                    OutputProofFixture.require(broadcaster.subscribe(sink.session, "state", fixture.entity(index)),
                            "Baseline subscription failed");
                    sink.await(before + 2);
                    var opening = sink.take();
                    OutputProofFixture.require(opening.size() == 2, "Opening pair count");
                    var ack = OutputProofFixture.JSON.readTree(opening.getFirst().wire());
                    OutputProofFixture.require(ack.equals(OutputProofFixture.JSON.valueToTree(Map.of(
                            "type", "subscribed", "viewId", "state", "entityId", fixture.entity(index),
                            "recovery", "freshSnapshot"))), "Opening acknowledgement mismatch");
                    verifyFrame(fixture, opening.getLast(), index, 32, (index + 1L) * 32);
                }
                for (int n = 0; n < 32; n++) {
                    int index = n % fixture.active;
                    long before = sink.received();
                    var outcome = runtime.apply(fixture.event(index, ++sequence[index]));
                    fixture.verifyReceipt(outcome, index, sequence[index], ++version);
                    sink.await(before + 1);
                    var frames = sink.take();
                    OutputProofFixture.require(frames.size() == 1, "Warm-up frame count");
                    verifyFrame(fixture, frames.getFirst(), index, sequence[index], version);
                }
                awaitQuiescent(broadcaster);
                broadcaster.resetOutputMetrics();
                var metrics = broadcaster.outputMetrics();
                var threadIds = new ArrayList<>(metrics.workerThreadIds());
                long submitter = Thread.currentThread().threadId();
                if (!fixture.arm.equals("four")) threadIds.add(submitter);
                var allThreadIds = new ArrayList<>(metrics.workerThreadIds());
                allThreadIds.add(submitter);
                var events = new ArrayList<Publication>();
                int[] expectedSequence = sequence.clone();
                for (int n = 0; n < publications; n++) {
                    int index = n % fixture.active;
                    events.add(fixture.event(index, ++expectedSequence[index]));
                }
                long beforeFrames = sink.received();
                var receipts = new ArrayList<PublicationOutcome>(publications);
                long gcBefore = timed ? gcCount() : 0;
                long begin = timed ? System.nanoTime() : 0;
                var cpuBefore = timed ? counters(allThreadIds, false) : Map.<Long, Long>of();
                var allocatedBefore = timed ? counters(allThreadIds, true) : Map.<Long, Long>of();
                long applyNanos = 0;
                for (int n = 0; n < events.size(); n++) {
                    // Four unsettled publication credits, shared by all authored entities/arms.
                    if (n >= 4) sink.await(beforeFrames + n - 3);
                    long applyBegin = timed ? System.nanoTime() : 0;
                    receipts.add(runtime.apply(events.get(n)));
                    if (timed) applyNanos += System.nanoTime() - applyBegin;
                }
                sink.await(beforeFrames + events.size());
                awaitQuiescent(broadcaster);
                var cpuAfter = timed ? counters(allThreadIds, false) : Map.<Long, Long>of();
                var allocatedAfter = timed ? counters(allThreadIds, true) : Map.<Long, Long>of();
                long elapsed = timed ? System.nanoTime() - begin : 0;
                long gcAfter = timed ? gcCount() : 0;
                var after = broadcaster.outputMetrics();
                var frames = sink.take();
                OutputProofFixture.require(frames.size() == events.size(), "Measured output count");
                long bytes = 0;
                var digest = OutputProofFixture.sha256();
                var rawDigest = OutputProofFixture.sha256();
                for (int n = 0; n < events.size(); n++) {
                    int index = n % fixture.active;
                    int expected = ++sequence[index];
                    fixture.verifyReceipt(receipts.get(n), index, expected, ++version);
                    var tree = verifyFrame(fixture, frames.get(n), index, expected, version);
                    byte[] canonical = OutputProofFixture.JSON.writeValueAsBytes(OutputProofFixture.canonical(tree));
                    digest.update(canonical); digest.update((byte) '\n');
                    bytes += frames.get(n).declaredBytes();
                    rawDigest.update(frames.get(n).wire().getBytes(StandardCharsets.UTF_8));
                    rawDigest.update((byte) '\n');
                }
                for (int index = 0; index < fixture.active; index++) {
                    var snapshot = runtime.snapshot("state", fixture.entity(index)).orElseThrow();
                    var tree = OutputProofFixture.JSON.valueToTree(ViewUpdate.from(snapshot));
                    long last = fixture.seedVersion + 32 + publications - fixture.active + index + 1;
                    OutputProofFixture.require(OutputProofFixture.equivalent(tree, fixture.expectedUpdate(index, sequence[index], last)),
                            "Terminal snapshot mismatch");
                }
                var result = new LinkedHashMap<String, Object>();
                result.put("elapsedNanos", elapsed);
                result.put("coordinatorCallNanos", applyNanos);
                result.put("workerThreadIds", metrics.workerThreadIds());
                result.put("eligibleThreadIds", threadIds);
                result.put("coordinatorThreadId", submitter);
                result.put("eligibleCpuNanos", timed ? delta(threadIds, cpuBefore, cpuAfter) : 0L);
                result.put("threadCpuNanos", timed ? perThread(allThreadIds, cpuBefore, cpuAfter) : Map.of());
                result.put("allocatedBytes", timed ? delta(allThreadIds, allocatedBefore, allocatedAfter) : 0L);
                result.put("gcCollections", gcAfter - gcBefore);
                result.put("receipts", receipts.size()); result.put("frames", frames.size());
                result.put("snapshots", fixture.active); result.put("frameBytes", bytes);
                result.put("semanticSha256", OutputProofFixture.digest(digest));
                result.put("rawWireSha256", OutputProofFixture.digest(rawDigest));
                result.put("peakPendingMessages", after.peakPendingMessages());
                result.put("peakActiveEncoders", after.peakActiveEncoders());
                result.put("queueDelayNanos", after.queueDelayNanos());
                result.put("encodingNanos", after.encodingNanos());
                result.put("completedJobs", after.completedJobs()); result.put("inlineFallbacks", 0);
                broadcaster.close();
                OutputProofFixture.require(broadcaster.outputMetrics().terminated(), "Encoder cleanup incomplete");
                result.put("cleanup", "verified");
                return result;
            } finally { broadcaster.close(); }
        }
    }

    private static tools.jackson.databind.JsonNode verifyFrame(OutputProofFixture fixture,
            OutputProofSink.Captured frame, int index, int sequence, long version) {
        byte[] bytes = frame.wire().getBytes(StandardCharsets.UTF_8);
        OutputProofFixture.require(bytes.length == frame.declaredBytes(), "UTF-8 size mismatch");
        var actual = OutputProofFixture.JSON.readTree(bytes);
        OutputProofFixture.require(OutputProofFixture.equivalent(actual, fixture.expectedUpdate(index, sequence, version)), "Live frame mismatch");
        return actual;
    }

    private static void awaitQuiescent(SnapshotBroadcaster broadcaster) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(10);
        while (true) {
            var metrics = broadcaster.outputMetrics();
            if (metrics.pendingMessages() == 0 && metrics.activeEncoders() == 0) return;
            if (System.nanoTime() >= deadline) throw new IllegalStateException("Output pipeline did not quiesce");
            Thread.sleep(0, 100_000);
        }
    }

    private static Map<Long, Long> counters(List<Long> ids, boolean allocation) {
        var values = new LinkedHashMap<Long, Long>();
        for (long id : ids) {
            long value = allocation ? THREADS.getThreadAllocatedBytes(id) : THREADS.getThreadCpuTime(id);
            OutputProofFixture.require(value >= 0, "Missing live thread counter"); values.put(id, value);
        }
        return values;
    }

    private static long delta(List<Long> ids, Map<Long, Long> before, Map<Long, Long> after) {
        return ids.stream().mapToLong(id -> after.get(id) - before.get(id)).peek(value ->
                OutputProofFixture.require(value >= 0, "Thread counter moved backwards")).sum();
    }

    private static Map<String, Long> perThread(List<Long> ids, Map<Long, Long> before, Map<Long, Long> after) {
        var result = new LinkedHashMap<String, Long>();
        for (long id : ids) result.put(Long.toString(id), after.get(id) - before.get(id));
        return result;
    }

    private static long gcCount() {
        return ManagementFactory.getGarbageCollectorMXBeans().stream()
                .mapToLong(bean -> Math.max(0, bean.getCollectionCount())).sum();
    }
}
