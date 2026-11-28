package io.zooglass.delivery;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.*;

import io.zooglass.access.ActiveViewGrants;
import io.zooglass.access.AdmissionAccess;
import io.zooglass.access.ViewResource;
import io.zooglass.logging.ViewerLog;
import io.zooglass.runtime.Publication;
import io.zooglass.runtime.RuntimeConfiguration;
import io.zooglass.runtime.RuntimeConfiguration.OutputExecution;
import io.zooglass.runtime.ViewCoordinator;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import org.junit.jupiter.api.Test;
import org.springframework.web.socket.WebSocketSession;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.RejectedExecutionException;

class ParallelOutputTests {
    private static final JsonMapper JSON = new JsonMapper();
    private static class ManualWorkers implements OutputWorkers {
        final ArrayDeque<Runnable> work = new ArrayDeque<>();
        boolean stopped, reject;
        public void execute(Runnable job) {
            if (reject) throw new RejectedExecutionException();
            work.add(job);
        }
        public boolean remove(Runnable job) { return work.remove(job); }
        public List<Long> threadIds() { return List.of(); }
        public boolean terminated() { return stopped; }
        public void close() { stopped = true; assertThat(work).isEmpty(); }
    }

    private static OutputExecution limits(int sessions, int pending, int nodes, int text, int bytes) {
        return new OutputExecution("parallelOutput", 2, sessions, pending, nodes, text, bytes);
    }

    private static final class Fixture implements AutoCloseable {
        final ManualWorkers workers = new ManualWorkers();
        final ControlledDeliveryDriver driver = new ControlledDeliveryDriver();
        final ViewCoordinator runtime;
        final SnapshotBroadcaster broadcaster;
        Fixture(OutputExecution execution) { this(execution, "disconnectOnOverflow", 16, 4096); }
        Fixture(OutputExecution execution, String policy, int messages, long bytes) {
            var config = new RuntimeConfiguration(2, "memory", 10, 10, 10,
                    List.of(new RuntimeConfiguration.Source("feed", "epoch")),
                    List.of(new RuntimeConfiguration.View("view", Map.of("value",
                            new RuntimeConfiguration.Field("feed", "event", "arrival")))),
                    new RuntimeConfiguration.Delivery(null, SlowClientPolicy.select(policy), messages, bytes, execution));
            runtime = new ViewCoordinator(config);
            broadcaster = new SnapshotBroadcaster(JSON, runtime, new AdmissionAccess(), driver, ViewerLog.NONE, workers);
        }
        WebSocketSession open(String id, String entity) {
            var session = ResumableWriterTests.session(id);
            broadcaster.registerSession(session);
            assertThat(broadcaster.subscribe(session, "view", entity)).isTrue();
            assertThat(drain()).extracting(node -> node.path("type").asString())
                    .containsExactly("subscribed", "view-update");
            return session;
        }
        List<JsonNode> drain() {
            var result = new ArrayList<JsonNode>();
            driver.runTurns();
            while (!driver.handoffs.isEmpty()) {
                var frame = driver.handoffs.remove();
                result.add(JSON.readTree(frame.payload()));
                frame.finish();
                driver.runTurns();
            }
            return result;
        }
        void apply(String id, long sequence, String value) {
            var payload = JSON.createObjectNode().put("v", value);
            var outcome = runtime.apply(new Publication("feed", "epoch", id, sequence, "event", payload));
            assertThat(outcome.status()).isEqualTo("applied");
            payload.put("v", "caller changed after commit");
        }
        public void close() {
            try { broadcaster.close(); } finally { runtime.close(); }
            assertThat(broadcaster.outputMetrics().sessions()).isZero();
            assertThat(workers.terminated()).isTrue();
        }
    }

    @Test void completionCannotOvertakeUpdateControlOrNewOpening() {
        try (var f = new Fixture(limits(2, 8, 2000, 8192, 4096))) {
            var viewer = f.open("viewer", "a");
            f.apply("a", 1, "first");
            f.apply("a", 2, "second");
            f.broadcaster.unsubscribe(viewer, "view", "a");
            f.broadcaster.subscribe(viewer, "view", "a");
            var second = f.workers.work.removeLast();
            second.run();
            second.run(); // Duplicate completion must not manufacture a second frame.
            assertThat(f.drain()).isEmpty();
            f.workers.work.remove().run();
            var delivered = f.drain();
            assertThat(delivered).extracting(node -> node.path("type").asString())
                    .containsExactly("view-update", "view-update", "unsubscribed", "subscribed", "view-update");
            assertThat(delivered.get(0).path("data").path("value").path("v").asString()).isEqualTo("first");
            assertThat(delivered.get(1).path("data").path("value").path("v").asString()).isEqualTo("second");
            assertThat(delivered.get(4).path("version").longValue()).isEqualTo(2);
            assertThat(f.broadcaster.outputMetrics().completedJobs()).isEqualTo(2);
        }
    }

    @Test void sharedJobSurvivesOneRetirementAndChargesRetiringQuotaUntilExit() {
        try (var f = new Fixture(limits(2, 4, 2000, 8192, 4096))) {
            var gone = f.open("gone", "a");
            f.open("live", "a");
            f.apply("a", 1, "committed");
            assertThat(f.workers.work).hasSize(1);
            f.broadcaster.removeSession(gone);
            var replacement = ResumableWriterTests.session("replacement");
            f.broadcaster.registerSession(replacement);
            f.drain();
            assertThat(f.driver.closes).containsExactly("replacement:1013");
            f.workers.work.remove().run();
            assertThat(f.drain()).hasSize(1);
            assertThat(f.broadcaster.outputMetrics().sessions()).isOne();
            f.broadcaster.registerSession(replacement);
            assertThat(f.broadcaster.outputMetrics().sessions()).isEqualTo(2);
        }
    }

    @Test void orphanRemovedFromQueueAndLateClaimCannotAffectNewIncarnation() {
        try (var f = new Fixture(limits(1, 4, 2000, 8192, 4096))) {
            var session = f.open("viewer", "a");
            f.apply("a", 1, "cancelled");
            var old = f.workers.work.element();
            f.broadcaster.removeSession(session);
            assertThat(f.workers.work).isEmpty();
            f.broadcaster.registerSession(session);
            old.run();
            f.broadcaster.sendError(session, "still current");
            assertThat(f.drain()).extracting(node -> node.path("message").asString()).containsExactly("still current");
        }
    }

    @Test void pendingOverflowRetiresOnlyAffectedViewerAndPreservesCommittedSnapshots() {
        try (var f = new Fixture(limits(2, 2, 2000, 8192, 4096))) {
            f.open("held", "slow");
            f.open("other", "fast");
            for (int i = 1; i <= 3; i++) f.apply("slow", i, "s" + i);
            assertThat(f.workers.work).isEmpty();
            f.apply("fast", 1, "healthy");
            f.workers.work.remove().run();
            assertThat(f.drain()).extracting(node -> node.path("entityId").asString()).containsExactly("fast");
            assertThat(f.driver.closes).containsExactly("held:1013");
            assertThat(f.runtime.snapshot("view", "slow").orElseThrow().version()).isEqualTo(3);
        }
    }

    @Test void oversizedOutputAndCaptureFailuresDoNotTurnCommitsIntoRejections() {
        try (var f = new Fixture(limits(2, 4, 2000, 8192, 1000))) {
            f.open("viewer", "a");
            f.apply("a", 1, "x".repeat(2000));
            f.workers.work.remove().run();
            assertThat(f.drain()).isEmpty();
            assertThat(f.driver.closes).containsExactly("viewer:1013");
            assertThat(f.runtime.snapshot("view", "a").orElseThrow().version()).isOne();
        }
        try (var f = new Fixture(limits(2, 4, 2000, 1000, 4096))) {
            f.open("viewer", "a");
            f.apply("a", 1, "x".repeat(1200));
            assertThat(f.workers.work).isEmpty();
            f.drain();
            assertThat(f.driver.closes).containsExactly("viewer:1013");
        }
    }

    @Test void executorRejectionStopsAdmissionAndClearsOwnedWork() {
        try (var f = new Fixture(limits(2, 4, 2000, 8192, 4096))) {
            f.open("one", "a");
            f.open("two", "b");
            f.apply("b", 1, "b");
            f.workers.reject = true;
            f.apply("a", 1, "a");
            assertThat(f.drain()).isEmpty();
            assertThat(f.driver.closes).containsExactlyInAnyOrder("one:1011", "two:1011");
            assertThat(f.workers.work).isEmpty();
            assertThat(f.broadcaster.outputMetrics().sessions()).isZero();
        }
    }

    @Test void boundedCodecUsesExactUtf8SizeAndRejectsUnsupportedOrOversizedOwnedGraphs() {
        String unicode = "é🚌";
        byte[] inlineBytes = JSON.writeValueAsString(unicode).getBytes(StandardCharsets.UTF_8);
        int length = inlineBytes.length;
        var exact = new PreparedOutputCodec(JSON, limits(1, 2, 5, 8, length));
        var frame = exact.encode(unicode);
        assertThat(frame.bytes()).isEqualTo(length);
        assertThat(frame.message().getPayload().getBytes(StandardCharsets.UTF_8)).isEqualTo(inlineBytes);
        var smaller = new PreparedOutputCodec(JSON, limits(1, 2, 5, 8, length - 1));
        assertThatThrownBy(() -> smaller.encode(unicode)).isInstanceOf(PreparedOutputCodec.TooLarge.class);
        var cap = limits(1, 2, 20, 50, 1024);
        var repeated = JSON.createArrayNode();
        for (int i = 0; i < 50; i++) repeated.addNull();
        assertThatThrownBy(() -> OutputCapture.check(repeated, cap)).isInstanceOf(OutputCapture.Limit.class);
        assertThatThrownBy(() -> OutputCapture.check(BigInteger.ONE.shiftLeft(4096), cap)).isInstanceOf(OutputCapture.Limit.class);
        assertThatThrownBy(() -> OutputCapture.check(new BigDecimal(BigInteger.ONE, Integer.MIN_VALUE), cap))
                .isInstanceOf(OutputCapture.Limit.class);
        assertThatThrownBy(() -> OutputCapture.check(JSON.createObjectNode().put("binary", new byte[200]), cap))
                .isInstanceOf(OutputCapture.Limit.class);
    }
    @Test void deepCaptureUsesAnExplicitTraversalStackAndStopsAtItsBudget() {
        var root = JSON.createArrayNode();
        var current = root;
        for (int i = 0; i < 12_000; i++) current = current.addArray();
        OutputCapture.check(root, limits(1, 2, 24_001, 100, 1024));
        assertThatThrownBy(() -> OutputCapture.check(root, limits(1, 2, 24_000, 100, 1024)))
                .isInstanceOf(OutputCapture.Limit.class);
    }

    @Test void revocationDuringPreparationDiscardsStaleFailureAndFreshGenerationKeepsItsLease() {
        var execution = limits(1, 4, 2000, 8192, 4096);
        var workers = new ManualWorkers();
        var grants = mock(ActiveViewGrants.class);
        var session = ResumableWriterTests.session("protected");
        var writer = mock(OutboundWriter.class);
        var first = mock(ActiveViewGrants.Lease.class);
        var second = mock(ActiveViewGrants.Lease.class);
        when(grants.capture(eq(session), any(ViewResource.class))).thenReturn(first, second);
        when(writer.offerUpdate(anyLong(), any())).thenReturn(OutboundQueue.Admission.ACCEPTED);
        var codec = mock(PreparedOutputCodec.class);
        when(codec.encode(any())).thenThrow(new IllegalStateException("failed old frame"))
                .thenReturn(new OutboundQueue.Frame("new"));
        var failures = new ArrayList<ParallelOutput.Failure>();
        try (var fixture = new Fixture(execution);
             var output = new ParallelOutput(execution, codec, workers, grants,
                     (socket, owner, reason) -> failures.add(reason))) {
            output.register(session, writer);
            var snapshot = fixture.runtime.snapshot("view", "a").orElseThrow();
            output.update(snapshot, Map.of(session, 1L));
            when(grants.superseded(first)).thenReturn(true);
            workers.work.remove().run();
            output.update(snapshot, Map.of(session, 2L));
            workers.work.remove().run();
            assertThat(failures).isEmpty();
            verify(writer, never()).offerUpdate(eq(1L), any());
            verify(writer).offerUpdate(eq(2L), argThat(frame -> frame.lease() == second));
        }
    }

    @Test void laterEncodingFailureSettlesOnlyWhenItsOrderIsReached() {
        var execution = limits(1, 4, 2000, 8192, 4096);
        var workers = new ManualWorkers();
        var codec = mock(PreparedOutputCodec.class);
        when(codec.encode(any())).thenThrow(new IllegalStateException("late callback"))
                .thenReturn(new OutboundQueue.Frame("first"));
        var writer = mock(OutboundWriter.class);
        when(writer.offerUpdate(anyLong(), any())).thenReturn(OutboundQueue.Admission.ACCEPTED);
        var session = ResumableWriterTests.session("client");
        var outcomes = new ArrayList<ParallelOutput.Failure>();
        try (var fixture = new Fixture(execution);
             var output = new ParallelOutput(execution, codec, workers, null,
                     (socket, owner, failure) -> outcomes.add(failure))) {
            output.register(session, writer);
            var snapshot = fixture.runtime.snapshot("view", "a").orElseThrow();
            output.update(snapshot, Map.of(session, 1L));
            output.update(snapshot, Map.of(session, 2L));
            workers.work.removeLast().run();
            assertThat(outcomes).isEmpty();
            verifyNoInteractions(writer);
            workers.work.remove().run();
            verify(writer).offerUpdate(eq(1L), any());
            assertThat(outcomes).extracting(failure -> failure.status().getCode()).containsExactly(1011);
        }
    }

    @org.junit.jupiter.params.ParameterizedTest
    @org.junit.jupiter.params.provider.ValueSource(strings = {"coalesceLatestState", "disconnectOnOverflow"})
    void orderedTransferUsesConfiguredReadyQueuePolicy(String policy) {
        try (var f = new Fixture(limits(1, 8, 2000, 8192, 4096), policy, 2, 8192)) {
            var viewer = f.open("viewer", "a");
            f.broadcaster.subscribe(viewer, "view", "b");
            f.drain();
            f.apply("a", 1, "a1");
            f.apply("b", 1, "b1");
            f.apply("a", 2, "a2");
            f.workers.work.removeLast().run();
            f.workers.work.removeFirst().run();
            f.workers.work.removeFirst().run();
            var delivered = f.drain();
            if (policy.equals("coalesceLatestState")) {
                assertThat(delivered).extracting(node -> node.path("data").path("value").path("v").asString())
                        .containsExactly("b1", "a2");
                assertThat(f.driver.closes).isEmpty();
            } else {
                assertThat(delivered).isEmpty();
                assertThat(f.driver.closes).containsExactly("viewer:1013");
            }
        }
    }

    @Test void openingPairAdmitsAtExactUtf8BoundaryAndRejectsOneByteLess() {
        var settings = limits(1, 4, 2000, 8192, 4096);
        String id = "車🚌";
        long openingBytes;
        try (var fixture = new Fixture(settings)) {
            var baseline = fixture.runtime.snapshot("view", id).orElseThrow();
            openingBytes = FreshSnapshot.INSTANCE.openingMessages(baseline).stream()
                    .mapToLong(value -> JSON.writeValueAsString(value).getBytes(StandardCharsets.UTF_8).length).sum();
        }
        try (var exact = new Fixture(settings, "disconnectOnOverflow", 2, openingBytes)) {
            exact.open("exact", id);
            assertThat(exact.driver.closes).isEmpty();
        }
        try (var shortQueue = new Fixture(settings, "coalesceLatestState", 2, openingBytes - 1)) {
            var session = ResumableWriterTests.session("short");
            shortQueue.broadcaster.registerSession(session);
            shortQueue.broadcaster.subscribe(session, "view", id);
            assertThat(shortQueue.drain()).isEmpty();
            assertThat(shortQueue.driver.closes).containsExactly("short:1009");
        }
    }

    @Test void nativeWorkersThatIgnoreInterruptCannotReportSuccessfulShutdown() throws Exception {
        var workers = new OutputWorkers.Native(limits(1, 2, 2000, 8192, 4096));
        var began = new java.util.concurrent.CountDownLatch(1);
        var release = new java.util.concurrent.CountDownLatch(1);
        workers.execute(() -> {
            began.countDown();
            boolean done = false;
            while (!done) {
                try { release.await(); done = true; }
                catch (InterruptedException ignored) { /* model an uncooperative encoder */ }
            }
        });
        try {
            assertThat(began.await(3, java.util.concurrent.TimeUnit.SECONDS)).isTrue();
            assertThatThrownBy(workers::close).isInstanceOf(IllegalStateException.class)
                    .hasMessageContaining("failed to stop");
            assertThat(workers.terminated()).isFalse();
        } finally {
            release.countDown();
            workers.close();
        }
        assertThat(workers.terminated()).isTrue();
    }
}
