package io.zooglass.delivery;

import io.zooglass.runtime.PublicationOutcome;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.web.socket.TextMessage;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.FutureTask;

import static org.junit.jupiter.api.Assertions.*;

class ProjectionProofTests {
    @ParameterizedTest
    @ValueSource(strings = {"balanced-history", "hot-history", "balanced-latest"})
    void verifiesRealInlineDeliveryWithoutTiming(String shape) throws Exception {
        var result = ProjectionProofHost.correctnessBatch(shape);
        assertEquals(512, result.get("receipts"));
        assertEquals(512, result.get("frames"));
        assertEquals(shape.equals("hot-history") ? 1 : 16, result.get("snapshots"));
        assertEquals(512L, result.get("completedCallbacks"));
        assertEquals(result.get("acceptedTurns"), result.get("completedTurns"));
        assertTrue((long) result.get("completedTurns") >= 512);
        assertEquals(0L, result.get("elapsedNanos"));
        assertFalse(result.containsKey("cpuNanos"));
        assertEquals(true, result.get("fullDrain"));
        assertEquals("verified", result.get("cleanup"));
    }

    @Test
    void checksBothThreadDeltasAndRejectsBackwardsOrOverflowingCounters() {
        var start = new ProjectionCounters.Sample(19, 6, 80, 20);
        var end = new ProjectionCounters.Sample(29, 9, 200, 50);
        var report = new LinkedHashMap<String, Object>();
        end.minus(start).report(report, 4, 7);
        assertEquals(13L, report.get("cpuNanos"));
        assertEquals(150L, report.get("allocatedBytes"));
        assertEquals(Map.of(4L, 10L, 7L, 3L), report.get("threadCpuNanos"));
        assertEquals(Map.of(4L, 120L, 7L, 30L), report.get("threadAllocatedBytes"));
        assertThrows(IllegalStateException.class, () -> start.minus(end));
        var overflow = new ProjectionCounters.Sample(0, 0, Long.MAX_VALUE, 1);
        assertThrows(ArithmeticException.class, () -> overflow.report(report, 4, 7));
    }

    @Test
    void fenceWaitsForCallbackReturnAndItsLastAcceptedTurn() throws Exception {
        try (var sink = new ProjectionSink()) {
            var writer = sink.writer(sink.session, null);
            var inCallback = new CountDownLatch(1);
            var allowReturn = new CountDownLatch(1);
            var inFinalTurn = new CountDownLatch(1);
            var allowLastTurn = new CountDownLatch(1);
            try {
                var frame = new OutboundQueue.Frame(new TextMessage("x"), 1, null);
                writer.execute(() -> writer.send(frame, failure -> {
                    inCallback.countDown();
                    await(allowReturn);
                    writer.execute(() -> {
                        inFinalTurn.countDown();
                        await(allowLastTurn);
                    });
                }));
                await(inCallback);
                var duringCallback = sink.progress();
                assertEquals(1, duringCallback.received());
                assertEquals(0, duringCallback.callbacks());
                assertFalse(duringCallback.drained(1));
                var waiter = awaitActualFence(sink);
                allowReturn.countDown();
                await(inFinalTurn);
                var duringLastTurn = sink.progress();
                assertEquals(1, duringLastTurn.callbacks());
                assertEquals(2, duringLastTurn.accepted());
                assertEquals(1, duringLastTurn.completed());
                assertFalse(duringLastTurn.drained(1));
                var lastTurnWaiter = awaitActualFence(sink);
                allowLastTurn.countDown();
                waiter.get(3, TimeUnit.SECONDS);
                lastTurnWaiter.get(3, TimeUnit.SECONDS);
                assertTrue(sink.progress().drained(1));
            } finally {
                allowReturn.countDown();
                allowLastTurn.countDown();
            }
        }
    }

    @Test
    void authoredOracleRejectsWrongReceiptAndChangedOrderedValue() {
        var fixture = new ProjectionFixture("balanced-history");
        var receipt = new PublicationOutcome("applied", "memory", fixture.event(0, 1).stream(), 1L, 999L,
                List.of("state"), List.of());
        assertThrows(IllegalStateException.class, () -> fixture.verifyReceipt(receipt, 0, 1, 1));
        var first = ProjectionFixture.JSON.readTree("{\"z\":1,\"a\":[2,3]}");
        var reordered = ProjectionFixture.JSON.readTree("{\"a\":[2,3],\"z\":1}");
        var changed = ProjectionFixture.JSON.readTree("{\"a\":[3,2],\"z\":1}");
        assertTrue(ProjectionFixture.equivalent(first, reordered));
        assertFalse(ProjectionFixture.equivalent(first, changed));
    }

    private static FutureTask<Void> awaitActualFence(ProjectionSink sink) throws InterruptedException {
        var wait = new FutureTask<Void>(() -> {
            sink.await(1, true);
            return null;
        });
        var thread = Thread.ofPlatform().daemon().start(wait);
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(3);
        while (thread.getState() != Thread.State.TIMED_WAITING) {
            assertFalse(wait.isDone(), "Fence returned before release");
            assertTrue(System.nanoTime() < deadline, "Fence never waited");
            Thread.sleep(1);
        }
        return wait;
    }

    private static void await(CountDownLatch latch) {
        try {
            assertTrue(latch.await(3, TimeUnit.SECONDS), "Controlled writer barrier timed out");
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException(interrupted);
        }
    }
}
