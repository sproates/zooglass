package io.zooglass.embedded;

import static io.zooglass.embedded.EmbeddedProgressFixtures.*;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.Duration;
import org.junit.jupiter.api.Test;

class EmbeddedProgressCompositionTests {
    @Test
    void controlOnlyStreamsConsumeCapacityWithoutValuesOrPublicationIdentityFloorChanges() {
        String document = configuration("memory").replace("\"maxStreams\":10", "\"maxStreams\":1");
        try (var runtime = EmbeddedRuntime.open(document, EmbeddedOptions.memory(1))) {
            assertThat(runtime.advanceProgress(control(42)).version()).isEqualTo(1L);
            assertThat(snapshot(runtime).path("data")).isEmpty();
            assertThat(input(runtime).path("admissionFloor").longValue()).isEqualTo(1);
            var limit = runtime.advanceProgress(control("fleet", "another", 40));
            assertThat(limit.reason()).isEqualTo("streamLimit");
            assertThat(limit.version()).isEqualTo(1L);
            assertThat(runtime.publish(event(40)).status()).isEqualTo("applied");
            assertThat(runtime.publish(event(40)).status()).isEqualTo("duplicate");
            assertThat(runtime.advanceProgress(control(42)).version()).isEqualTo(1L);
            assertThat(input(runtime).path("sourceContractViolated").booleanValue()).isTrue();
        }
    }

    @Test
    void controlRangeOverflowAndPublicationRangeOverflowLeaveStateAndVersionUnchanged() {
        String document = configuration("memory").replace("\"maxReceivedRanges\":8", "\"maxReceivedRanges\":1")
                .replace("\"maxMissingRanges\":8", "\"maxMissingRanges\":1");
        try (var runtime = EmbeddedRuntime.open(document, EmbeddedOptions.memory(1))) {
            runtime.publish(event(42));
            var before = snapshot(runtime);
            var limit = runtime.advanceProgress(control(40));
            assertThat(limit.status()).isEqualTo("rejected");
            assertThat(limit.reason()).isEqualTo("progressLimit");
            assertThat(limit.version()).isEqualTo(1L);
            assertThat(limit.changedViews()).isEmpty();
            assertThat(runtime.publish(event(44)).reason()).isEqualTo("progressLimit");
            assertThat(snapshot(runtime)).isEqualTo(before);
            assertThat(runtime.publish(event(40)).version()).isEqualTo(2L);
            assertThat(runtime.advanceProgress(control(42)).version()).isEqualTo(3L);
        }
    }

    @Test
    void statusOnlyUpdatesDeliverAndOverflowWhileDuplicateControlsDoNotQueueAnotherSnapshot() throws Exception {
        String document = configuration("memory").replace("\"maxHistoryEntries\":20,", """
                "maxHistoryEntries":20,"delivery":{"slowClient":"disconnectOnOverflow",
                "maxQueuedMessages":2,"maxQueuedBytes":65536},
                """);
        try (var runtime = EmbeddedRuntime.open(document, EmbeddedOptions.memory(1));
                var subscription = runtime.subscribe("mixed", "car")) {
            assertThat(subscription.next(Duration.ZERO).orElseThrow().version()).isZero();
            runtime.advanceProgress(control(40));
            var statusOnly = subscription.next(Duration.ZERO).orElseThrow();
            assertThat(statusOnly.version()).isEqualTo(1);
            assertThat(JSON.readTree(statusOnly.json()).path("data")).isEmpty();
            assertThat(JSON.readTree(statusOnly.json()).at("/status/inputs/fleet/watermarkThrough").longValue()).isEqualTo(40);
            assertThat(runtime.advanceProgress(control(40)).status()).isEqualTo("duplicate");
            assertThat(subscription.next(Duration.ZERO)).isEmpty();
            runtime.advanceProgress(control(41));
            runtime.advanceProgress(control(42));
            runtime.advanceProgress(control(43));
            assertThatThrownBy(() -> subscription.next(Duration.ZERO))
                    .isInstanceOfSatisfying(SubscriptionClosedException.class,
                            failure -> assertThat(failure.reason()).isEqualTo(SubscriptionClosedException.Reason.OVERFLOW));
            try (var replacement = runtime.subscribe("mixed", "car")) {
                var baseline = replacement.next(Duration.ZERO).orElseThrow();
                assertThat(baseline.version()).isEqualTo(4);
                assertThat(JSON.readTree(baseline.json()).at("/status/inputs/fleet/watermarkThrough").longValue()).isEqualTo(43);
            }
        }
    }

    @Test
    void mappedSourcesRetainIndependentProgressAndUnmappedControlsLeavePublicViewUntouched() {
        String document = """
                {"contractVersion":2,"storage":"memory","maxStreams":10,"identityWindow":10,
                 "maxHistoryEntries":10,"sources":[
                  {"id":"fleet","epoch":"v1","progress":{"mode":"contiguousSequence",
                   "startSequence":40,"maxReceivedRanges":8,"maxMissingRanges":8}},
                  {"id":"other","epoch":"v1","progress":{"mode":"contiguousSequence",
                   "startSequence":900,"maxReceivedRanges":8,"maxMissingRanges":8}},
                  {"id":"shared","epoch":"v1"}],
                 "views":[{"id":"mapped","entities":{
                  "fleet":{"mode":"lookupEntity","keys":{"car":"order"}},
                  "other":{"mode":"lookupEntity","keys":{"truck":"order"}}},
                  "publication":{"mode":"requireContributions","fields":["position","payment"],"maxPendingEntities":8},
                  "fields":{"position":{"sourceId":"fleet","type":"position","mode":"latestBySequence"},
                   "payment":{"sourceId":"other","type":"position","mode":"latestBySequence"},
                   "untracked":{"sourceId":"shared","type":"position","mode":"latestBySequence"}}}]}
                """;
        try (var runtime = EmbeddedRuntime.open(document, EmbeddedOptions.memory(1))) {
            runtime.publish(event(40));
            runtime.advanceProgress(control(42));
            var waiting = snapshot(runtime, "mapped", "order");
            assertThat(waiting.at("/status/publication").asText()).isEqualTo("waiting");
            assertThat(waiting.path("data")).isEmpty();
            runtime.publish(event("other", "truck", 900));
            runtime.advanceProgress(control("other", "truck", 900));
            var state = snapshot(runtime, "mapped", "order");
            assertThat(state.at("/status/inputs/fleet/sourceEntityId").asText()).isEqualTo("car");
            assertThat(state.at("/status/inputs/fleet/watermarkThrough").longValue()).isEqualTo(42);
            assertThat(state.at("/status/inputs/fleet/completeness").asText()).isEqualTo("incomplete");
            assertThat(state.at("/status/inputs/other/sourceEntityId").asText()).isEqualTo("truck");
            assertThat(state.at("/status/inputs/other/completeThrough").longValue()).isEqualTo(900);
            assertThat(state.at("/status/inputs/shared/completeness").asText()).isEqualTo("unknown");
            assertThat(state.at("/status/publication").asText()).isEqualTo("partial");
            assertThat(state.path("data")).isEqualTo(JSON.readTree(
                    "{\"position\":{\"speed\":12},\"payment\":{\"speed\":12}}"));
            assertThat(runtime.advanceProgress(control("shared", "order", 40)).reason()).isEqualTo("progressUntracked");
            assertThat(runtime.advanceProgress(control("fleet", "unknown", 50)).changedViews()).isEmpty();
            assertThat(snapshot(runtime, "mapped", "order")).isEqualTo(state);
            assertThat(snapshot(runtime, "mapped", "unknown").path("version").longValue()).isZero();
        }
    }
}
