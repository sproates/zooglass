package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.EmbeddedSnapshot;
import java.nio.file.Path;
import java.time.Duration;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.json.JsonMapper;

@Timeout(15)
class EmbeddedFreshnessQualificationTest {
    private static final JsonMapper JSON = new JsonMapper();
    private static final String INPUT = """
            {"sourceId":"fleet","epoch":"v1","sourceEntityId":"car","publicationSequence":1,
             "type":"position","payload":{"speed":12}}
            """;
    @TempDir Path directory;

    @Test
    void realSchedulerDeliversFreshnessExpiryWithoutAnotherPublicationOrRead() throws Exception {
        try (var runtime = EmbeddedRuntime.open(configuration("memory"), EmbeddedOptions.memory(1));
                var subscription = runtime.subscribe("fleet", "car")) {
            assertThat(subscription.next(Duration.ZERO).orElseThrow().version()).isZero();
            assertThat(runtime.publish(INPUT).status()).isEqualTo("applied");
            var fresh = subscription.next(Duration.ofSeconds(5)).orElseThrow();
            assertState(fresh, 1, "fresh");
            // next only drains/waits on the delivery queue. It does not run reconciliation.
            var expired = subscription.next(Duration.ofSeconds(5)).orElseThrow();
            assertState(expired, 2, "stale");
            assertThat(JSON.readTree(expired.json()).at("/status/fields/position/receivedAtMillis"))
                    .isEqualTo(JSON.readTree(fresh.json()).at("/status/fields/position/receivedAtMillis"));
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"downtime", "wallRollback"})
    void injectedClockRecoveryReconcilesSqliteBeforeReturningTheSubscriptionBaseline(String movement) throws Exception {
        var file = directory.resolve(movement + ".sqlite");
        var clock = new ReceiptAgeTests.Clock();
        var definition = RuntimeConfiguration.parseConfiguration(configuration("sqlite"));
        try (var runtime = open(definition, file, clock)) {
            var committed = runtime.publish(INPUT);
            assertThat(committed.status()).isEqualTo("committed");
            assertThat(committed.version()).isEqualTo(1L);
            assertState(runtime.snapshot("fleet", "car").orElseThrow(), 1, "fresh");
        }
        if (movement.equals("downtime")) clock.advance(100);
        else clock.wall -= 1000;
        // A new process's monotonic origin is unrelated to the old one; only retained wall evidence survives.
        clock.elapsed = 0;
        String expected = movement.equals("downtime") ? "stale" : "ageUnknown";
        try (var reopened = open(definition, file, clock);
                var subscription = reopened.subscribe("fleet", "car")) {
            assertState(subscription.next(Duration.ZERO).orElseThrow(), 2, expected);
            var duplicate = reopened.publish(INPUT);
            assertThat(duplicate.status()).isEqualTo("duplicate");
            assertThat(duplicate.reason()).isEqualTo("alreadyCommitted");
            assertThat(duplicate.version()).isEqualTo(1L);
            assertThat(duplicate.changedViews()).isEmpty();
            assertThat(subscription.next(Duration.ZERO)).isEmpty();
            assertState(reopened.snapshot("fleet", "car").orElseThrow(), 2, expected);
        }
        try (var again = open(definition, file, clock)) {
            assertState(again.snapshot("fleet", "car").orElseThrow(), 2, expected);
        }
    }

    private static EmbeddedRuntimeOwner open(RuntimeConfiguration configuration, Path file, ReceiptAgeTests.Clock clock) {
        return EmbeddedRuntimeOwner.open(configuration, file.toString(), clock,
                new FreshnessSchedulingTests.ManualAlarms(clock));
    }

    private static void assertState(EmbeddedSnapshot snapshot, long version, String freshness) {
        assertThat(snapshot.version()).isEqualTo(version);
        var state = JSON.readTree(snapshot.json());
        assertThat(state.at("/status/fields/position/freshness").asText()).isEqualTo(freshness);
        assertThat(state.path("data")).isEqualTo(JSON.readTree("{\"position\":{\"speed\":12}}"));
        assertThat(state.at("/publicationSequences/position/0").longValue()).isEqualTo(1);
    }

    private static String configuration(String storage) {
        return """
                {"contractVersion":2,"storage":"%s","maxStreams":10,"identityWindow":10,"maxHistoryEntries":5,
                 "sources":[{"id":"fleet","epoch":"v1"}],"views":[{"id":"fleet","fields":{
                  "position":{"sourceId":"fleet","type":"position","mode":"latestBySequence",
                   "freshness":{"mode":"receiptAge","staleAfterMillis":100}}}}]}
                """.formatted(storage);
    }
}
