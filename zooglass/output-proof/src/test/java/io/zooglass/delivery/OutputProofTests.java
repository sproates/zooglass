package io.zooglass.delivery;

import io.zooglass.runtime.PublicationOutcome;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;
import java.util.List;

class OutputProofTests {
    @Test
    void inlineCorrectnessPathDrainsAndVerifiesWithoutRecordingTimings() throws Exception {
        verify("inline");
    }

    @Test
    void oneEncoderCorrectnessPathDrainsAndVerifiesWithoutRecordingTimings() throws Exception {
        verify("one");
    }

    @Test
    void fourEncoderCorrectnessPathDrainsAndVerifiesWithoutRecordingTimings() throws Exception {
        verify("four");
    }

    @Test
    void latestAndHotOraclePathsUseTheirActualShapesWithoutTiming() throws Exception {
        assertEquals("verified", OutputProofHost.correctnessBatch("balanced-latest", "one").get("cleanup"));
        assertEquals("verified", OutputProofHost.correctnessBatch("hot-history", "four").get("cleanup"));
    }

    private void verify(String arm) throws Exception {
        var result = OutputProofHost.correctnessBatch("balanced-history", arm);
        assertEquals(16, result.get("receipts"));
        assertEquals(16, result.get("frames"));
        assertEquals(16, result.get("snapshots"));
        assertEquals(0L, result.get("elapsedNanos"));
        assertEquals(0L, result.get("eligibleCpuNanos"));
        assertEquals("verified", result.get("cleanup"));
    }

    @Test
    void authoredOracleRejectsChangedReceiptAndCanonicalisesOnlyObjectOrder() {
        var fixture = new OutputProofFixture("balanced-history", "inline");
        var bad = new PublicationOutcome("applied", "memory", fixture.event(0, 1).stream(),
                1L, 999L, List.of("state"), List.of());
        assertThrows(IllegalStateException.class, () -> fixture.verifyReceipt(bad, 0, 1, 1));
        var first = OutputProofFixture.JSON.readTree("{\"z\":1,\"a\":[2,3]}");
        var reordered = OutputProofFixture.JSON.readTree("{\"a\":[2,3],\"z\":1}");
        var changed = OutputProofFixture.JSON.readTree("{\"a\":[3,2],\"z\":1}");
        assertEquals(OutputProofFixture.canonical(first).toString(), OutputProofFixture.canonical(reordered).toString());
        assertNotEquals(OutputProofFixture.canonical(first), OutputProofFixture.canonical(changed));
        var intVersion = OutputProofFixture.JSON.createObjectNode().put("version", 1);
        var longVersion = OutputProofFixture.JSON.createObjectNode().put("version", 1L);
        assertTrue(OutputProofFixture.equivalent(intVersion, longVersion));
        assertFalse(OutputProofFixture.equivalent(intVersion,
                OutputProofFixture.JSON.createObjectNode().put("version", "1")));
    }
}
