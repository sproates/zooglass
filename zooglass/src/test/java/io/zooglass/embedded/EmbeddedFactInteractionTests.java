package io.zooglass.embedded;

import static io.zooglass.embedded.EmbeddedFactFixtures.*;
import static io.zooglass.embedded.EmbeddedFactPublicationTests.score;
import static org.assertj.core.api.Assertions.assertThat;

import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.JsonNode;

class EmbeddedFactInteractionTests {
    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void unknownFactRollsBackEarlierTargetsAndProgressThenExactCorrectionSucceedsAfterCreate(String storage) {
        String document = tracked(configuration(storage, 10)).replace("\"views\":[", """
                "views":[{"id":"plain","fields":{
                 "goal":{"sourceId":"match","type":"goal","mode":"arrival"}}},
                """);
        try (var runtime = EmbeddedRuntime.open(document, options(storage, "unknown"))) {
            var initial = List.of(snapshot(runtime, "plain"), snapshot(runtime, "original"), snapshot(runtime, "corrected"));
            String correction = points(2, 1, 2, "2");
            var rejected = runtime.publish(correction);
            assertThat(rejected).isEqualTo(new PublicationReceipt("rejected", "unknownFact",
                    new PublicationReceipt.Stream("match", "v1", "game"), 2L, 0L, List.of(),
                    List.of(new PublicationReceipt.Target("original", "game", "rejected", "unknownFact", List.of(),
                            List.of(new PublicationReceipt.Field("goals", "rejected", "unknownFact", false))))));
            assertThat(List.of(snapshot(runtime, "plain"), snapshot(runtime, "original"), snapshot(runtime, "corrected")))
                    .isEqualTo(initial);
            assertThat(snapshot(runtime, "corrected").at("/status/inputs/match/state").asText()).isEqualTo("notObserved");
            assertThat(runtime.publish(points(1, 1, 1, "1")).version()).isEqualTo(1L);
            var accepted = runtime.publish(correction);
            assertThat(accepted.status()).isEqualTo(storage.equals("sqlite") ? "committed" : "applied");
            assertThat(accepted.version()).isEqualTo(2L);
            assertThat(accepted.targets()).containsExactly(
                    new PublicationReceipt.Target("plain", "game", "accepted", null, List.of("goal"),
                            List.of(new PublicationReceipt.Field("goal", "accepted", null, true))),
                    EmbeddedFactPublicationTests.rejected("original", "factImmutable"),
                    EmbeddedFactPublicationTests.accepted("corrected"));
            assertThat(snapshot(runtime, "plain").at("/data/goal")).isEqualTo(JSON.readTree("{\"points\":2}"));
            score(runtime, "original", "1");
            score(runtime, "corrected", "2");
            var input = snapshot(runtime, "corrected").at("/status/inputs/match");
            assertThat(input.path("observedThrough").longValue()).isEqualTo(2);
            assertThat(input.path("missingRanges")).isEmpty();
            var duplicate = runtime.publish(correction);
            assertThat(duplicate.status()).isEqualTo("duplicate");
            assertThat(duplicate.version()).isEqualTo(2L);
            assertThat(duplicate.targets()).isEqualTo(accepted.targets());
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void removingAnOffsettingContributionCannotPartiallyRetireAnotherFieldOrPersistFloors(String storage) {
        String document = configuration(storage, 10);
        var options = options(storage, "overflow");
        String maximum = "9".repeat(38);
        JsonNode before;
        try (var runtime = EmbeddedRuntime.open(document, options)) {
            runtime.publish(points(1, 1, 1, "-1"));
            runtime.publish(points(2, 2, 1, maximum));
            runtime.publish(points(3, 3, 1, "1"));
            score(runtime, "corrected", maximum);
            before = snapshot(runtime, "corrected");
            var rejected = runtime.retireFacts(retire("corrected", 2));
            assertThat(rejected).isEqualTo(new FactRetirementReceipt("factRetirement", "rejected", "numericRange",
                    new FactRetirementReceipt.Control("corrected", "game", List.of("goals", "score"), 2),
                    3L, Map.of(), List.of()));
            assertThat(snapshot(runtime, "corrected")).isEqualTo(before);
            assertThat(before.at("/status/fields/goals/facts/minimumBirthSequence").longValue()).isEqualTo(1);
            assertThat(before.at("/status/fields/score/facts/minimumBirthSequence").longValue()).isEqualTo(1);
            assertThat(before.at("/data/goals")).hasSize(3);
        }
        if (storage.equals("sqlite")) {
            try (var reopened = EmbeddedRuntime.open(document, options)) {
                assertThat(snapshot(reopened, "corrected")).isEqualTo(before);
                assertThat(reopened.retireFacts(retire("corrected", 2)).reason()).isEqualTo("numericRange");
                assertThat(reopened.publish(points(4, 4, 1, "-1")).version()).isEqualTo(4L);
                var accepted = reopened.retireFacts(retire("corrected", 2));
                assertThat(accepted.status()).isEqualTo("committed");
                assertThat(accepted.version()).isEqualTo(5L);
                assertThat(accepted.floors()).isEqualTo(Map.of("goals", 2L, "score", 2L));
                score(reopened, "corrected", maximum);
                assertThat(snapshot(reopened, "corrected").at("/data/goals/0/birthSequence").longValue()).isEqualTo(2);
            }
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void canonicalMappingRetirementReservesCapacityWithoutObservationOrRequiredContribution(String storage) {
        String document = mappedConfiguration(storage);
        var options = options(storage, "mapping");
        JsonNode observer;
        try (var runtime = EmbeddedRuntime.open(document, options)) {
            observer = snapshot(runtime, "observer");
            assertThat(runtime.retireFacts(mappedRetirement("game", 2)).reason()).isEqualTo("unknownEntityMapping");
            var reserved = runtime.retireFacts(mappedRetirement("A", 2));
            assertThat(reserved.status()).isEqualTo(storage.equals("sqlite") ? "committed" : "applied");
            assertThat(reserved.changedViews()).containsExactly("mapped");
            assertReserved(runtime);
            assertThat(snapshot(runtime, "observer")).isEqualTo(observer);
            assertThat(runtime.retireFacts(mappedRetirement("B", 2)).reason()).isEqualTo("streamLimit");
            assertThat(runtime.retireFacts(mappedRetirement("B", 1)).status()).isEqualTo("unchanged");
            if (storage.equals("memory")) exerciseMappedCreateAndEmptyContribution(runtime);
        }
        if (storage.equals("sqlite")) {
            try (var reopened = EmbeddedRuntime.open(document, options)) {
                assertReserved(reopened);
                assertThat(snapshot(reopened, "observer")).isEqualTo(observer);
                exerciseMappedCreateAndEmptyContribution(reopened);
            }
        }
    }

    private static void exerciseMappedCreateAndEmptyContribution(EmbeddedRuntime runtime) {
        assertThat(runtime.publish(points(2, 2, 1, "1")).targets().getFirst().entityId()).isEqualTo("A");
        var present = JSON.readTree(runtime.snapshot("mapped", "A").orElseThrow().json());
        assertThat(present.at("/status/publication").asText()).isEqualTo("ready");
        assertThat(present.at("/status/inputs/match/sourceEntityId").asText()).isEqualTo("game");
        runtime.publish(event(3, 2, 2, "retract", "{}"));
        var empty = JSON.readTree(runtime.snapshot("mapped", "A").orElseThrow().json());
        assertThat(empty.at("/status/publication").asText()).isEqualTo("ready");
        assertThat(empty.at("/data/goals")).isEmpty();
        assertThat(empty.at("/status/fields/goals/facts/activeCount").longValue()).isZero();
        assertThat(empty.at("/status/fields/goals/facts/retainedCount").longValue()).isEqualTo(1);
    }

    private static void assertReserved(EmbeddedRuntime runtime) {
        var reserved = JSON.readTree(runtime.snapshot("mapped", "A").orElseThrow().json());
        assertThat(reserved.path("version").longValue()).isEqualTo(1);
        assertThat(reserved.at("/status/publication").asText()).isEqualTo("waiting");
        assertThat(reserved.path("data")).isEmpty();
        assertThat(reserved.at("/status/inputs/match/state").asText()).isEqualTo("notObserved");
        assertThat(reserved.at("/status/inputs/match/observedThrough").isNull()).isTrue();
        assertThat(reserved.at("/status/fields/goals/facts/minimumBirthSequence").longValue()).isEqualTo(2);
    }

    private EmbeddedOptions options(String storage, String name) {
        return storage.equals("sqlite") ? EmbeddedOptions.sqlite(directory.resolve(name + ".sqlite"), 1)
                : EmbeddedOptions.memory(1);
    }

    static String tracked(String document) {
        return document.replace("\"epoch\":\"v1\"", """
                "epoch":"v1","progress":{"mode":"contiguousSequence","startSequence":1,
                "maxReceivedRanges":20,"maxMissingRanges":20}
                """);
    }

    private static String mappedRetirement(String entity, long floor) {
        return retire("mapped", "[\"goals\"]", floor).replace("\"game\"", "\"" + entity + "\"");
    }

    private static String mappedConfiguration(String storage) {
        return tracked("""
                {"contractVersion":2,"storage":"%s","maxStreams":1,"identityWindow":20,"maxHistoryEntries":20,
                 "sources":[{"id":"match","epoch":"v1"}],"views":[
                  {"id":"mapped","entities":{"match":{"mode":"lookupEntity","keys":{"game":"A","other":"B"}}},
                   "publication":{"mode":"requireContributions","fields":["goals"],"maxPendingEntities":1},
                   "fields":{"goals":{"sourceId":"match","type":"goal","mode":"activeFacts",
                    "facts":{"revision":"latestFactRevision","maxRetainedFacts":10,"minimumBirthSequence":1}}}},
                  {"id":"observer","fields":{"goal":{"sourceId":"match","type":"goal","mode":"arrival"}}}]}
                """.formatted(storage));
    }
}
