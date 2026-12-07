package io.zooglass.embedded;

import static io.zooglass.embedded.EmbeddedFactFixtures.*;
import static org.assertj.core.api.Assertions.assertThat;

import java.nio.file.Path;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class EmbeddedFactPublicationTests {
    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void revisionPoliciesWithdrawRestoreAndPreserveExactTotals(String storage) {
        var options = storage.equals("sqlite")
                ? EmbeddedOptions.sqlite(directory.resolve("facts.sqlite"), 1) : EmbeddedOptions.memory(1);
        PublicationReceipt original;
        try (var runtime = EmbeddedRuntime.open(configuration(storage, 10), options)) {
            original = runtime.publish(points(1, 1, 1, "0.1"));
            assertThat(original.status()).isEqualTo(storage.equals("sqlite") ? "committed" : "applied");
            assertThat(original.targets()).containsExactly(accepted("original"), accepted("corrected"));
            runtime.publish(points(2, 2, 1, "0.2"));
            score(runtime, "original", "0.3");
            score(runtime, "corrected", "0.3");
            var correction = runtime.publish(points(3, 1, 2, "0.125"));
            assertThat(correction.version()).isEqualTo(3L);
            assertThat(correction.targets()).containsExactly(rejected("original", "factImmutable"), accepted("corrected"));
            score(runtime, "original", "0.3");
            score(runtime, "corrected", "0.325");
            assertThat(snapshot(runtime, "corrected").at("/data/goals")).isEqualTo(JSON.readTree("""
                    [{"birthSequence":1,"revision":2,"payload":{"points":0.125}},
                     {"birthSequence":2,"revision":1,"payload":{"points":0.2}}]
                    """));
            var withdrawn = runtime.publish(event(4, 1, 3, "retract", "{}"));
            assertThat(withdrawn.targets()).containsExactly(rejected("original", "factImmutable"), accepted("corrected"));
            score(runtime, "corrected", "0.2");
            assertThat(snapshot(runtime, "corrected").at("/status/fields/goals/facts/retainedCount").longValue()).isEqualTo(2);
            assertThat(snapshot(runtime, "corrected").at("/status/fields/goals/facts/activeCount").longValue()).isEqualTo(1);
            runtime.publish(points(5, 1, 4, "0.3"));
            score(runtime, "corrected", "0.5");
            score(runtime, "original", "0.3");
            assertThat(snapshot(runtime, "corrected").at("/data/goals")).isEqualTo(JSON.readTree("""
                    [{"birthSequence":1,"revision":4,"payload":{"points":0.3}},
                     {"birthSequence":2,"revision":1,"payload":{"points":0.2}}]
                    """));
            var retired = runtime.retireFacts(retire("corrected", 2));
            assertThat(retired.version()).isEqualTo(6L);
            score(runtime, "corrected", "0.2");
            var duplicate = runtime.publish(points(1, 1, 1, "0.1"));
            assertThat(duplicate.status()).isEqualTo("duplicate");
            assertThat(duplicate.version()).isEqualTo(1L);
            assertThat(duplicate.targets()).isEqualTo(original.targets());
            assertThat(duplicate.changedViews()).isEmpty();
            score(runtime, "corrected", "0.2");
        }
        if (storage.equals("sqlite")) {
            try (var reopened = EmbeddedRuntime.open(configuration(storage, 10), options)) {
                score(reopened, "corrected", "0.2");
                score(reopened, "original", "0.3");
                assertThat(reopened.publish(points(1, 1, 1, "0.1")).targets()).isEqualTo(original.targets());
                var unchanged = reopened.retireFacts(retire("corrected", 2));
                assertThat(unchanged.status()).isEqualTo("unchanged");
                assertThat(unchanged.version()).isEqualTo(6L);
                assertThat(reopened.retireFacts(retire("corrected", 1)).reason()).isEqualTo("backwardsFactFloor");
            }
        }
    }

    @Test
    void conflictingAndObsoleteRevisionsRetainDistinctTargetReasons() {
        try (var runtime = EmbeddedRuntime.open(configuration("memory", 10), EmbeddedOptions.memory(1))) {
            runtime.publish(points(1, 1, 1, "1"));
            runtime.publish(points(2, 1, 3, "2"));
            var conflict = runtime.publish(points(3, 1, 3, "9"));
            assertThat(conflict.targets()).containsExactly(rejected("original", "factImmutable"), rejected("corrected", "revisionConflict"));
            var obsolete = runtime.publish(points(4, 1, 2, "9"));
            assertThat(obsolete.targets()).containsExactly(rejected("original", "factImmutable"), rejected("corrected", "obsoleteRevision"));
            score(runtime, "corrected", "2");
            assertThat(runtime.publish(points(4, 1, 3, "2")).reason()).isEqualTo("identityConflict");
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"{}", "{\"points\":null}", "{\"points\":\"1\"}", "{\"points\":[]}"})
    void invalidNumericContributionRejectsEveryTargetWithoutConsumingIdentity(String payload) {
        try (var runtime = EmbeddedRuntime.open(configuration("memory", 10), EmbeddedOptions.memory(1))) {
            assertThat(runtime.publish(event(1, 1, 1, "create", payload)).reason()).isEqualTo("invalidNumericContribution");
            assertThat(snapshot(runtime, "original").path("version").longValue()).isZero();
            assertThat(snapshot(runtime, "corrected").path("data")).isEmpty();
            assertThat(runtime.publish(points(1, 1, 1, "1")).status()).isEqualTo("applied");
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"1e38", "1e-19", "12345678901234567890123456789012345678.1"})
    void numericBoundsRejectRatherThanRound(String number) {
        try (var runtime = EmbeddedRuntime.open(configuration("memory", 10), EmbeddedOptions.memory(1))) {
            assertThat(runtime.publish(points(1, 1, 1, number)).reason()).isEqualTo("numericRange");
            assertThat(snapshot(runtime, "corrected").path("version").longValue()).isZero();
            assertThat(runtime.publish(points(1, 1, 1, "0.000000000000000001")).status()).isEqualTo("applied");
            score(runtime, "corrected", "0.000000000000000001");
        }
    }

    @Test
    void nonFactConfigurationStillRejectsFactEnvelopes() {
        try (var runtime = EmbeddedRuntime.open(EmbeddedFixtures.configuration("memory"), EmbeddedOptions.memory(1))) {
            String input = points(1, 1, 1, "1").replace("\"match\"", "\"feed\"");
            var rejection = runtime.publish(input);
            assertThat(rejection.status()).isEqualTo("rejected");
            assertThat(rejection.reason()).isEqualTo("factsNotConfigured");
        }
    }

    static PublicationReceipt.Target accepted(String view) {
        return new PublicationReceipt.Target(view, "game", "accepted", null, List.of("goals", "score"), List.of(
                new PublicationReceipt.Field("goals", "accepted", null, true),
                new PublicationReceipt.Field("score", "accepted", null, true)));
    }

    static PublicationReceipt.Target rejected(String view, String reason) {
        return new PublicationReceipt.Target(view, "game", "rejected", reason, List.of(), List.of(
                new PublicationReceipt.Field("goals", "rejected", reason, false),
                new PublicationReceipt.Field("score", "rejected", reason, false)));
    }

    static void score(EmbeddedRuntime runtime, String view, String expected) {
        assertThat(snapshot(runtime, view).at("/data/score").decimalValue()).isEqualByComparingTo(expected);
    }
}
