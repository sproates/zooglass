package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import io.zooglass.api.ViewSnapshot;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ArrayNode;
import tools.jackson.databind.node.JsonNodeFactory;
import tools.jackson.databind.node.ObjectNode;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.BiConsumer;
import java.util.function.BiPredicate;

class ProjectedSnapshotTests {
    private static final JsonMapper JSON = new JsonMapper();
    private static final BiPredicate<String, String> HISTORY =
            (view, entity) -> view.equals("history");
    private static final BiConsumer<String, String> UNEXPECTED_FAILURE = (view, entity) -> {
        throw new AssertionError("Projection failed for " + view + "/" + entity);
    };

    @Test
    void nestedPublicationAndCancellationPreserveTheOuterImageAndRegistrationOrder() {
        try (var runtime = new ViewCoordinator(IdentityFixtures.configuration(10, 1, 10))) {
            var observed = new ArrayList<String>();
            var cancel = new Runnable[1];
            runtime.listenProjected(HISTORY, snapshot -> {
                observed.add("first:" + snapshot.version());
                ((ObjectNode) snapshot.data().get("position").get(0)).put("value", -99);
                ((ArrayNode) snapshot.data().get("position")).removeAll();
                if (snapshot.version() == 1) {
                    cancel[0].run();
                    runtime.listenProjected(HISTORY,
                            nested -> observed.add("new:" + nested.version()), UNEXPECTED_FAILURE);
                    runtime.apply(IdentityFixtures.event(2));
                }
            }, UNEXPECTED_FAILURE);
            runtime.listen(HISTORY, raw -> {
                observed.add("raw:" + raw.version());
                assertThat(raw.data().get("position").get(0).at("/payload/value").intValue())
                        .isOne();
                ((ObjectNode) raw.data().get("position").get(0).get("payload")).put("value", -88);
            });
            runtime.listenProjected((view, entity) -> false, ignored -> {
                throw new AssertionError("Uninterested listener called");
            }, UNEXPECTED_FAILURE);
            cancel[0] = runtime.listenProjected(HISTORY, snapshot -> {
                observed.add("cancelled:" + snapshot.version());
                assertThat(snapshot.status().inputs().get("fleet").admissionFloor()).isOne();
                assertThat(snapshot.data().get("position"))
                        .isEqualTo(JSON.readTree("[{\"value\":1}]"));
                assertThat(snapshot.publicationSequences().get("position")).containsExactly(1L);
            }, UNEXPECTED_FAILURE);
            var input = IdentityFixtures.event(1);
            runtime.apply(input);
            ((ObjectNode) input.payload()).put("value", -77);
            assertThat(observed).containsExactly(
                    "first:1", "first:2", "raw:2", "new:2", "raw:1", "cancelled:1");
            var current = runtime.projectedSnapshot("history", "car").orElseThrow();
            assertThat(current.version()).isEqualTo(2);
            assertThat(current.data().get("position"))
                    .isEqualTo(JSON.readTree("[{\"value\":1},{\"value\":2}]"));
            assertThat(current.status().inputs().get("fleet").admissionFloor()).isEqualTo(2);
        }
    }

    @Test
    void callbackAndPredicateFailuresAreIsolatedWithoutInvokingProjectionFailureHook() {
        try (var runtime = new ViewCoordinator(IdentityFixtures.configuration(10, 10, 10))) {
            var delivered = new ArrayList<Long>();
            runtime.listenProjected(
                    (view, entity) -> {
                        throw new IllegalStateException("predicate");
                    },
                    ignored -> {
                        throw new AssertionError();
                    },
                    UNEXPECTED_FAILURE);
            runtime.listenProjected(HISTORY, ignored -> {
                throw new IllegalStateException("callback");
            }, UNEXPECTED_FAILURE);
            runtime.listenProjected(
                    HISTORY, snapshot -> delivered.add(snapshot.version()), UNEXPECTED_FAILURE);
            assertThat(runtime.apply(IdentityFixtures.event(1)).status()).isEqualTo("applied");
            assertThat(delivered).containsExactly(1L);
        }
    }

    @Test
    void projectionCopiesEachPublicPayloadOnceWithoutChangingTheDefensiveRawConversion() {
        var copies = new AtomicInteger();
        var payload = new CountedPayload(copies);
        payload.put("value", 19);
        try (var runtime = new ViewCoordinator(IdentityFixtures.configuration(10, 10, 10))) {
            runtime.apply(new Publication("fleet", "trip-1", "car", 1, "position", payload));
            copies.set(0);
            var projected = runtime.projectedSnapshot("history", "car").orElseThrow();
            assertThat(copies.get()).isOne();
            copies.set(0);
            var raw = runtime.snapshot("history", "car").orElseThrow();
            var converted = ViewSnapshot.from(raw);
            assertThat(copies.get()).isEqualTo(2);
            assertThat(projected.data().get("position"))
                    .isEqualTo(JSON.readTree("[{\"value\":19}]"));
            ((ObjectNode) raw.data().get("position").get(0).get("payload")).put("value", 20);
            assertThat(projected).isEqualTo(converted);
        }
    }

    private static final class CountedPayload extends ObjectNode {
        final AtomicInteger copies;
        CountedPayload(AtomicInteger copies) {
            super(JsonNodeFactory.instance);
            this.copies = copies;
        }
        @Override
        public ObjectNode deepCopy() {
            copies.incrementAndGet();
            return new CountedPayload(copies).setAll(super.deepCopy());
        }
    }

    @Test
    void independentSourceHistoriesPreservePayloadsLocalSequencesAndImmutableMetadata() {
        var fields = Map.of("first",
                new RuntimeConfiguration.Field("a", "event", "historyBySequence"), "second",
                new RuntimeConfiguration.Field("b", "event", "historyBySequence"));
        var config = new RuntimeConfiguration(2, "memory", 10, 10, 10,
                List.of(new RuntimeConfiguration.Source("a", "run"),
                        new RuntimeConfiguration.Source("b", "run")),
                List.of(new RuntimeConfiguration.View("history", fields)));
        try (var runtime = new ViewCoordinator(config)) {
            runtime.apply(IdentityFixtures.parse("b", "run", "id", 90, "event", "{\"n\":90}"));
            runtime.apply(IdentityFixtures.parse("a", "run", "id", 2, "event", "{\"n\":2}"));
            runtime.apply(IdentityFixtures.parse("a", "run", "id", 1, "event", "{\"n\":1}"));
            var dto = runtime.projectedSnapshot("history", "id").orElseThrow();
            assertThat(dto.data().get("first")).isEqualTo(JSON.readTree("[{\"n\":1},{\"n\":2}]"));
            assertThat(dto.data().get("second")).isEqualTo(JSON.readTree("[{\"n\":90}]"));
            assertThat(dto.publicationSequences().get("first")).containsExactly(1L, 2L);
            assertThat(dto.publicationSequences().get("second")).containsExactly(90L);
            assertThat(dto.provenance())
                    .containsExactlyInAnyOrderEntriesOf(
                            Map.of("first", new Provenance("a", "run", "id"), "second",
                                    new Provenance("b", "run", "id")));
            assertThat(dto.status().missingFields()).isEmpty();
            assertThat(dto.status().inputs().keySet()).containsExactlyInAnyOrder("a", "b");
            assertThatThrownBy(() -> dto.status().fields().get("first").inputs().clear())
                    .isInstanceOf(UnsupportedOperationException.class);
            assertThatThrownBy(() -> dto.status().inputs().get("a").missingRanges().clear())
                    .isInstanceOf(UnsupportedOperationException.class);
            assertThatThrownBy(() -> dto.publicationSequences().get("first").clear())
                    .isInstanceOf(UnsupportedOperationException.class);
            assertThatThrownBy(() -> dto.provenance().clear())
                    .isInstanceOf(UnsupportedOperationException.class);
        }
    }

    @Test
    void factsArePublicValuesAndRetirementCanProduceAnEmptyPositiveVersion() {
        try (var runtime = new ViewCoordinator(FactFixtures.scores("memory"))) {
            assertThat(runtime.projectedSnapshot("unknown", "game")).isEmpty();
            var empty = runtime.projectedSnapshot("corrected", "game").orElseThrow();
            assertThat(empty.version()).isZero();
            assertThat(empty.data()).isEmpty();
            assertThat(empty.status().missingFields()).containsExactlyInAnyOrder("goals", "score");
            runtime.apply(FactFixtures.event(1, 1, 1, "create", "{\"points\":3}"));
            var dto = runtime.projectedSnapshot("corrected", "game").orElseThrow();
            assertThat(dto.data().get("score").intValue()).isEqualTo(3);
            assertThat(dto.data().get("goals").get(0).at("/payload/points").intValue())
                    .isEqualTo(3);
            assertThat(dto.publicationSequences()).isEmpty();
            ((ArrayNode) dto.data().get("goals")).removeAll();
            assertThat(runtime.projectedSnapshot("corrected", "game")
                               .orElseThrow()
                               .data()
                               .get("goals"))
                    .hasSize(1);
            runtime.retire(FactFixtures.retire("corrected", 4));
            var retired = runtime.projectedSnapshot("corrected", "game").orElseThrow();
            assertThat(retired.version()).isGreaterThan(dto.version());
            assertThat(retired.data().get("goals")).isEmpty();
        }
        try (var runtime = new ViewCoordinator(FactFixtures.configuration("memory", 10, false))) {
            runtime.retire(FactFixtures.retire("corrected", 4));
            var reserved = runtime.projectedSnapshot("corrected", "game").orElseThrow();
            assertThat(reserved.version()).isPositive();
            assertThat(reserved.data()).isEmpty();
        }
    }

    @Test
    void projectedReadExpiresAtTheSameControlledClockBoundaryAsRawReads() {
        var clock = new ReceiptAgeTests.Clock();
        var alarms = new FreshnessSchedulingTests.ManualAlarms(clock);
        try (var runtime = new ViewCoordinator(
                     FreshnessSchedulingTests.config(), "", clock, null, () -> alarms)) {
            runtime.apply(ProgressTests.event(1));
            clock.advance(100);
            var result = runtime.projectedSnapshot("fleet", "car").orElseThrow();
            assertThat(result.version()).isEqualTo(2);
            assertThat(result.status().fields().get("position").freshness()).isEqualTo("stale");
            assertThat(result).isEqualTo(
                    ViewSnapshot.from(runtime.snapshot("fleet", "car").orElseThrow()));
        }
    }
}
