package io.zooglass.delivery;

import io.zooglass.access.AdmissionAccess;
import io.zooglass.api.ViewSnapshot;
import io.zooglass.runtime.Publication;
import io.zooglass.runtime.PublicationOutcome;
import io.zooglass.runtime.ViewCoordinator;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.node.ObjectNode;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static io.zooglass.delivery.ProjectionFixture.JSON;
import static io.zooglass.delivery.ProjectionFixture.require;

final class ProjectionBatch {
    private final ProjectionFixture fixture;
    private final int[] sequences;
    private long version;

    ProjectionBatch(ProjectionFixture fixture) {
        this.fixture = fixture;
        sequences = new int[fixture.active + 84];
    }

    Map<String, Object> run(int count, int batchIndex, long processOrigin, boolean timed)
            throws Exception {
        var result = new LinkedHashMap<String, Object>();
        try (var runtime = new ViewCoordinator(fixture.configuration()); var sink = new ProjectionSink();
                var broadcaster = new SnapshotBroadcaster(JSON, runtime, new AdmissionAccess(), sink)) {
            prepare(runtime, sink, broadcaster);
            int[] next = sequences.clone();
            var events = new ArrayList<Publication>(count);
            for (int n = 0; n < count; n++) {
                int index = n % fixture.active;
                events.add(fixture.event(index, ++next[index]));
            }
            var receipts = new ArrayList<PublicationOutcome>(count);
            var before = sink.progress();
            require(before.drained(2L * fixture.active + 32), "Setup did not fully drain");

            long submitter = Thread.currentThread().threadId();
            long writer = sink.threadId();
            long gcBefore = timed ? ProjectionCounters.gcCount() : 0;
            long wallStart = timed ? System.nanoTime() - processOrigin : 0;
            var first = timed ? ProjectionCounters.Sample.read(submitter, writer) : null;
            long startsRead = timed ? System.nanoTime() - processOrigin : 0;
            for (int n = 0; n < count; n++) {
                if (n >= 4) {
                    sink.await(before.received() + n - 3, false);
                }
                receipts.add(runtime.apply(events.get(n)));
            }
            sink.await(before.received() + count, true);
            long drain = timed ? System.nanoTime() - processOrigin : 0;
            var last = timed ? ProjectionCounters.Sample.read(submitter, writer) : null;
            long endsRead = timed ? System.nanoTime() - processOrigin : 0;
            long wallEnd = timed ? System.nanoTime() - processOrigin : 0;
            long gcAfter = timed ? ProjectionCounters.gcCount() : 0;

            require(wallStart <= startsRead && startsRead <= drain && drain <= endsRead
                            && endsRead <= wallEnd,
                    "Counter and wall boundaries out of order");
            result.put("batchIndex", batchIndex);
            result.put("wallStartNanos", wallStart);
            result.put("counterStartsReadNanos", startsRead);
            result.put("drainCompletedNanos", drain);
            result.put("counterEndsReadNanos", endsRead);
            result.put("wallEndNanos", wallEnd);
            result.put("elapsedNanos", Math.subtractExact(wallEnd, wallStart));
            require(gcAfter >= gcBefore, "Decreasing GC count");
            result.put("gcCollections", Math.subtractExact(gcAfter, gcBefore));
            if (timed) {
                last.minus(first).report(result, submitter, writer);
            }

            var after = sink.progress();
            require(after.drained(before.received() + count), "Writer remained active");
            result.put("acceptedTurns", Math.subtractExact(after.accepted(), before.accepted()));
            result.put("completedTurns", Math.subtractExact(after.completed(), before.completed()));
            result.put("completedCallbacks", Math.subtractExact(after.callbacks(), before.callbacks()));
            result.put("fullDrain", true);
            verify(runtime, receipts, sink.take(), result);
        }
        // Runtime, broadcaster and writer (including its thread) have all finished closing.
        result.put("cleanup", "verified");
        return result;
    }

    private void prepare(ViewCoordinator runtime, ProjectionSink sink, SnapshotBroadcaster broadcaster)
            throws InterruptedException {
        for (int index = 0; index < sequences.length; index++) {
            for (int n = 0; n < (index < fixture.active ? 32 : 1); n++) {
                var outcome = runtime.apply(fixture.event(index, ++sequences[index]));
                fixture.verifyReceipt(outcome, index, sequences[index], ++version);
            }
        }
        broadcaster.registerSession(sink.session);
        for (int index = 0; index < fixture.active; index++) {
            require(broadcaster.subscribe(sink.session, "state", fixture.entity(index)),
                    "Opening failed");
            sink.await(2L * (index + 1), true);
            var opening = sink.take();
            require(opening.size() == 2, "Opening count mismatch");
            var ack = decode(opening.getFirst());
            require(ack.equals(JSON.valueToTree(Map.of("type", "subscribed", "viewId", "state",
                            "entityId", fixture.entity(index), "recovery", "freshSnapshot"))),
                    "Wrong opening acknowledgement");
            verifyFrame(opening.getLast(), index, 32, (index + 1L) * 32);
        }
        for (int n = 0; n < 32; n++) {
            int index = n % fixture.active;
            var receipt = runtime.apply(fixture.event(index, ++sequences[index]));
            fixture.verifyReceipt(receipt, index, sequences[index], ++version);
            sink.await(2L * fixture.active + n + 1, true);
            var frames = sink.take();
            require(frames.size() == 1, "Warm-up frame count mismatch");
            verifyFrame(frames.getFirst(), index, sequences[index], version);
        }
    }

    private void verify(ViewCoordinator runtime, List<PublicationOutcome> receipts,
            List<ProjectionSink.Captured> frames, Map<String, Object> result) {
        require(frames.size() == receipts.size(), "Live frame count mismatch");
        var semantic = ProjectionFixture.sha256();
        var raw = ProjectionFixture.sha256();
        long bytes = 0;
        for (int n = 0; n < receipts.size(); n++) {
            int index = n % fixture.active;
            var receipt = receipts.get(n);
            fixture.verifyReceipt(receipt, index, ++sequences[index], ++version);
            digestValue(semantic, JSON.valueToTree(receipt));
            var frame = frames.get(n);
            digestValue(semantic, verifyFrame(frame, index, sequences[index], version));
            raw.update(frame.wire().getBytes(StandardCharsets.UTF_8));
            raw.update((byte) '\n');
            bytes = Math.addExact(bytes, frame.declaredBytes());
        }
        for (int index = 0; index < fixture.active; index++) {
            var terminal = runtime.snapshot("state", fixture.entity(index)).orElseThrow();
            ObjectNode actual = JSON.valueToTree(ViewSnapshot.from(terminal));
            long last = fixture.seedVersion + 32 + receipts.size() - fixture.active + index + 1;
            ObjectNode expected = (ObjectNode) fixture.expectedUpdate(index, sequences[index], last);
            expected.remove("type");
            require(ProjectionFixture.equivalent(actual, expected), "Terminal snapshot mismatch");
            digestValue(semantic, actual);
        }
        result.put("receipts", receipts.size());
        result.put("frames", frames.size());
        result.put("snapshots", fixture.active);
        result.put("frameBytes", bytes);
        result.put("semanticSha256", ProjectionFixture.digest(semantic));
        result.put("rawWireSha256", ProjectionFixture.digest(raw));
    }

    private JsonNode verifyFrame(ProjectionSink.Captured frame, int index, int sequence, long version) {
        var actual = decode(frame);
        require(ProjectionFixture.equivalent(actual, fixture.expectedUpdate(index, sequence, version)),
                "Live frame differs from authored expectation");
        return actual;
    }

    private static JsonNode decode(ProjectionSink.Captured frame) {
        byte[] bytes = frame.wire().getBytes(StandardCharsets.UTF_8);
        require(bytes.length == frame.declaredBytes(), "UTF-8 size mismatch");
        return JSON.readTree(bytes);
    }

    private static void digestValue(MessageDigest digest, JsonNode node) {
        digest.update(JSON.writeValueAsBytes(ProjectionFixture.canonical(node)));
        digest.update((byte) '\n');
    }
}
