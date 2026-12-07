package io.zooglass.embedded;

import static io.zooglass.embedded.EmbeddedFactFixtures.*;
import static io.zooglass.embedded.EmbeddedFactInteractionTests.tracked;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.Duration;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

@Timeout(15)
class EmbeddedFactProgressDeliveryTests {
    @Test
    void latePolicyUsesPublicationSequenceAndRetirementStatusUpdatesUseBoundedDelivery() throws Exception {
        try (var runtime = EmbeddedRuntime.open(configuration(), EmbeddedOptions.memory(1))) {
            runtime.publish(points(1, 1, 1, "1"));
            assertThat(runtime.advanceProgress("""
                    {"sourceId":"match","epoch":"v1","sourceEntityId":"game","throughSequence":5}
                    """).version()).isEqualTo(2L);
            // Old birth 1 is allowed because this correction's publication sequence is after watermark 5.
            var correction = runtime.publish(points(6, 1, 3, "3"));
            assertThat(correction.targets()).containsExactly(new PublicationReceipt.Target("mixed", "game", "accepted", null,
                    List.of("accept", "reject"), List.of(
                            new PublicationReceipt.Field("accept", "accepted", null, true),
                            new PublicationReceipt.Field("reject", "accepted", null, true))));
            var late = runtime.publish(event(4, 1, 4, "retract", "{}"));
            assertThat(late.targets()).containsExactly(new PublicationReceipt.Target("mixed", "game", "accepted", null,
                    List.of("accept"), List.of(
                            new PublicationReceipt.Field("accept", "accepted", null, true),
                            new PublicationReceipt.Field("reject", "rejected", "behindWatermark", false))));
            var before = snapshot(runtime, "mixed");
            assertThat(before.path("version").longValue()).isEqualTo(4);
            assertThat(before.path("data")).isEqualTo(JSON.readTree("""
                    {"accept":[],"reject":[{"birthSequence":1,"revision":3,"payload":{"points":3}}]}
                    """));
            var input = before.at("/status/inputs/match");
            assertThat(input.path("watermarkThrough").longValue()).isEqualTo(5);
            assertThat(input.path("observedThrough").longValue()).isEqualTo(6);
            assertThat(input.path("completeness").asText()).isEqualTo("violated");
            assertThat(input.path("missingRanges")).isEqualTo(JSON.readTree("""
                    [{"from":2,"through":3,"status":"confirmed"},{"from":5,"through":5,"status":"confirmed"}]
                    """));

            try (var subscription = runtime.subscribe("mixed", "game")) {
                assertThat(subscription.next(Duration.ZERO).orElseThrow().version()).isEqualTo(4);
                var retired = runtime.retireFacts(retire("mixed", "[\"accept\"]", 2));
                assertThat(retired.version()).isEqualTo(5L);
                assertThat(retired.changedViews()).containsExactly("mixed");
                var update = JSON.readTree(subscription.next(Duration.ZERO).orElseThrow().json());
                assertThat(update.path("version").longValue()).isEqualTo(5);
                assertThat(update.path("data")).isEqualTo(before.path("data"));
                assertThat(update.at("/status/inputs/match")).isEqualTo(input);
                assertThat(update.at("/status/fields/accept/facts/retainedCount").longValue()).isZero();
                assertThat(update.at("/status/fields/accept/facts/minimumBirthSequence").longValue()).isEqualTo(2);
                assertThat(update.at("/status/fields/reject/facts/retainedCount").longValue()).isEqualTo(1);
                assertThat(runtime.retireFacts(retire("mixed", "[\"accept\"]", 2)).status()).isEqualTo("unchanged");
                assertThat(subscription.next(Duration.ZERO)).isEmpty();
                runtime.retireFacts(retire("mixed", "[\"accept\"]", 3));
                runtime.retireFacts(retire("mixed", "[\"accept\"]", 4));
                runtime.retireFacts(retire("mixed", "[\"accept\"]", 5));
                assertThatThrownBy(() -> subscription.next(Duration.ZERO)).isInstanceOfSatisfying(
                        SubscriptionClosedException.class,
                        failure -> assertThat(failure.reason()).isEqualTo(SubscriptionClosedException.Reason.OVERFLOW));
            }
            try (var replacement = runtime.subscribe("mixed", "game")) {
                var baseline = JSON.readTree(replacement.next(Duration.ZERO).orElseThrow().json());
                assertThat(baseline.path("version").longValue()).isEqualTo(8);
                assertThat(baseline.at("/status/fields/accept/facts/minimumBirthSequence").longValue()).isEqualTo(5);
                assertThat(baseline.path("data")).isEqualTo(before.path("data"));
                assertThat(baseline.at("/status/inputs/match")).isEqualTo(input);
            }
        }
    }

    private static String configuration() {
        return tracked("""
                {"contractVersion":2,"storage":"memory","maxStreams":10,"identityWindow":20,"maxHistoryEntries":20,
                 "sources":[{"id":"match","epoch":"v1"}],
                 "delivery":{"slowClient":"disconnectOnOverflow","maxQueuedMessages":2,"maxQueuedBytes":65536},
                 "views":[{"id":"mixed","fields":{
                  "accept":{"sourceId":"match","type":"goal","mode":"activeFacts",
                   "facts":{"revision":"latestFactRevision","maxRetainedFacts":10,"minimumBirthSequence":1}},
                  "reject":{"sourceId":"match","type":"goal","mode":"activeFacts",
                   "late":{"mode":"rejectBehindWatermark"},
                   "facts":{"revision":"latestFactRevision","maxRetainedFacts":10,"minimumBirthSequence":1}}}}]}
                """);
    }
}
