package io.zooglass.embedded;

import static io.zooglass.embedded.EmbeddedFixtures.configuration;
import static io.zooglass.embedded.EmbeddedFixtures.publication;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ArrayNode;

import java.nio.file.Path;
import java.time.Duration;

class EmbeddedViewRegistrationTests {
    private static final JsonMapper JSON = new JsonMapper();
    private static final String ADDED = """
            {"id":"added","fields":{"value":{
             "sourceId":"feed","type":"reading","mode":"latestBySequence"}}}
            """;
    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void registrationDoesNotBackfillOrBroadcastAndOnlyNewInputsPopulateTheView(String storage) throws Exception {
        try (var runtime = EmbeddedRuntime.open(configuration(storage), options(storage, 2))) {
            runtime.publish(publication(1, "{\"number\":11}"));
            try (var existing = runtime.subscribe("view", "item")) {
                assertThat(existing.next(Duration.ZERO).orElseThrow().version()).isEqualTo(1);
                assertThat(runtime.registerView(ADDED)).isEqualTo(ViewRegistrationResult.REGISTERED);
                assertThat(existing.next(Duration.ZERO)).isEmpty();
                var empty = runtime.snapshot("added", "item").orElseThrow();
                assertThat(empty.version()).isZero();
                assertThat(JSON.readTree(empty.json()).path("data")).isEmpty();
                try (var added = runtime.subscribe("added", "item")) {
                    assertThat(added.next(Duration.ZERO)).contains(empty);
                    assertThat(runtime.publish(publication(1, "{\"number\":11}")).status()).isEqualTo("duplicate");
                    assertThat(runtime.registerView(ADDED)).isEqualTo(ViewRegistrationResult.UNCHANGED);
                    assertThat(existing.next(Duration.ZERO)).isEmpty();
                    assertThat(added.next(Duration.ZERO)).isEmpty();
                    assertThat(runtime.publish(publication(2, "{\"number\":22}")).version()).isEqualTo(2L);
                    assertThat(existing.next(Duration.ZERO).orElseThrow().version()).isEqualTo(2);
                    var update = added.next(Duration.ZERO).orElseThrow();
                    assertThat(update.version()).isEqualTo(2);
                    assertThat(JSON.readTree(update.json()).at("/data/value/number").intValue()).isEqualTo(22);
                }
            }
        }
    }

    @Test
    void normalizedDefinitionsAreUnchangedAndConflictingOrInvalidDefinitionsDoNotReplaceTheView() throws Exception {
        String normalized = """
                {"entities":{"feed":{"mode":"envelopeEntity"}},"publication":{"mode":"publishPartial"},
                 "fields":{"value":{"mode":"latestBySequence","inputs":[{"type":"reading","sourceId":"feed"}],
                   "freshness":{"mode":"unspecified"},"late":{"mode":"acceptLate"}}},"id":"added"}
                """;
        try (var runtime = EmbeddedRuntime.open(configuration("memory"), EmbeddedOptions.memory(1))) {
            assertThat(runtime.registerView(ADDED)).isEqualTo(ViewRegistrationResult.REGISTERED);
            assertThat(runtime.registerView(normalized)).isEqualTo(ViewRegistrationResult.UNCHANGED);
            try (var reader = runtime.subscribe("added", "item")) {
                reader.next(Duration.ZERO).orElseThrow();
                assertThat(runtime.registerView(ADDED.replace("latestBySequence", "arrival")))
                        .isEqualTo(ViewRegistrationResult.CONFLICT);
                assertThatThrownBy(() -> runtime.registerView(ADDED.replace("feed", "missing")))
                        .isInstanceOfSatisfying(EmbeddedConfigurationException.class, problem -> {
                            assertThat(problem.path()).isEqualTo("/fields/value");
                            assertThat(problem.getCause()).isNull();
                            assertThat(problem.getSuppressed()).isEmpty();
                        });
                assertThat(reader.next(Duration.ZERO)).isEmpty();
                runtime.publish(publication(2, "{\"number\":22}"));
                assertThat(reader.next(Duration.ZERO).orElseThrow().version()).isEqualTo(1);
                runtime.publish(publication(1, "{\"number\":11}"));
                assertThat(reader.next(Duration.ZERO)).isEmpty();
                assertThat(JSON.readTree(runtime.snapshot("added", "item").orElseThrow().json())
                        .at("/data/value/number").intValue()).isEqualTo(22);
            }
        }
    }

    @Test
    void inputAndRequiredFieldOrderNormalizeButSourcePriorityOrderRemainsSignificant() {
        var config = JSON.readTree(configuration("memory"));
        ((ArrayNode) config.path("sources")).add(JSON.readTree("{\"id\":\"other\",\"epoch\":\"v1\"}"));
        String definition = """
                {"id":"priority","publication":{"mode":"requireContributions",
                 "fields":["value","aux"],"maxPendingEntities":4},"fields":{
                 "value":{"mode":"latestBySequence",
                  "inputs":[{"sourceId":"feed","type":"reading"},{"sourceId":"other","type":"reading"}],
                  "conflict":{"mode":"sourcePriority","sources":["feed","other"]}},
                 "aux":{"sourceId":"feed","type":"reading","mode":"latestBySequence"}}}
                """;
        String reordered = definition.replace(
                "[{\"sourceId\":\"feed\",\"type\":\"reading\"},{\"sourceId\":\"other\",\"type\":\"reading\"}]",
                "[{\"sourceId\":\"other\",\"type\":\"reading\"},{\"sourceId\":\"feed\",\"type\":\"reading\"}]")
                .replace("[\"value\",\"aux\"]", "[\"aux\",\"value\"]");
        try (var runtime = EmbeddedRuntime.open(JSON.writeValueAsString(config), EmbeddedOptions.memory(1))) {
            assertThat(runtime.registerView(definition)).isEqualTo(ViewRegistrationResult.REGISTERED);
            assertThat(runtime.registerView(reordered)).isEqualTo(ViewRegistrationResult.UNCHANGED);
            assertThat(runtime.registerView(definition.replace("[\"feed\",\"other\"]", "[\"other\",\"feed\"]")))
                    .isEqualTo(ViewRegistrationResult.CONFLICT);
            runtime.publish(publication(1, "{\"number\":11}"));
            runtime.publish(publication(1, "{\"number\":22}").replace("feed", "other"));
            assertThat(JSON.readTree(runtime.snapshot("priority", "item").orElseThrow().json())
                    .at("/data/value/number").intValue()).isEqualTo(11);
        }
    }

    @Test
    void sqliteReopensExpandedConfigurationAndIdenticalRegistrationIsUnchanged() {
        var options = options("sqlite", 1);
        try (var runtime = EmbeddedRuntime.open(configuration("sqlite"), options)) {
            assertThat(runtime.registerView(ADDED)).isEqualTo(ViewRegistrationResult.REGISTERED);
            runtime.publish(publication(1, "{\"number\":11}"));
        }
        assertThatThrownBy(() -> EmbeddedRuntime.open(configuration("sqlite"), options))
                .isInstanceOf(RuntimeUnavailableException.class);
        try (var runtime = EmbeddedRuntime.open(expanded(), options)) {
            assertThat(runtime.registerView(ADDED)).isEqualTo(ViewRegistrationResult.UNCHANGED);
            assertThat(runtime.snapshot("added", "item").orElseThrow().version()).isEqualTo(1);
            assertThat(runtime.publish(publication(1, "{\"number\":11}")).status()).isEqualTo("duplicate");
            assertThat(runtime.publish(publication(2, "{\"number\":22}")).version()).isEqualTo(2L);
        }
    }

    @Test
    void registrationInheritsExistingWatermarksAndIdentityRetentionWithoutContributions() {
        String view = """
                {"id":"added","fields":{"position":{"sourceId":"fleet","type":"position",
                 "mode":"latestBySequence","late":{"mode":"rejectBehindWatermark"}}}}
                """;
        try (var runtime = EmbeddedRuntime.open(EmbeddedProgressFixtures.configuration("memory"), EmbeddedOptions.memory(1))) {
            runtime.publish(EmbeddedProgressFixtures.event(40));
            runtime.advanceProgress(EmbeddedProgressFixtures.control(42));
            assertThat(runtime.registerView(view)).isEqualTo(ViewRegistrationResult.REGISTERED);
            var baseline = EmbeddedProgressFixtures.snapshot(runtime, "added", "car");
            assertThat(baseline.path("data")).isEmpty();
            assertThat(baseline.path("version").longValue()).isZero();
            assertThat(baseline.at("/status/inputs/fleet/watermarkThrough").longValue()).isEqualTo(42);
            var late = runtime.publish(EmbeddedProgressFixtures.event(41));
            assertThat(late.targets()).filteredOn(target -> target.viewId().equals("added"))
                    .singleElement().satisfies(target -> {
                        assertThat(target.status()).isEqualTo("rejected");
                        assertThat(target.reason()).isEqualTo("behindWatermark");
                    });
            runtime.publish(EmbeddedProgressFixtures.event(60));
            assertThat(runtime.registerView(view.replace("added", "later"))).isEqualTo(ViewRegistrationResult.REGISTERED);
            assertThat(runtime.publish(EmbeddedProgressFixtures.event(41)).reason()).isEqualTo("outsideRetention");
            runtime.advanceProgress(EmbeddedProgressFixtures.control(61));
            assertThat(EmbeddedProgressFixtures.snapshot(runtime, "later", "car")
                    .at("/status/inputs/fleet/watermarkThrough").longValue()).isEqualTo(61);
        }
    }

    @Test
    void closedOwnerRefusesRegistrationBeforeParsing() {
        var runtime = EmbeddedRuntime.open(configuration("memory"), EmbeddedOptions.memory(1));
        runtime.close();
        assertThatThrownBy(() -> runtime.registerView(null)).isInstanceOf(RuntimeClosedException.class);
        assertThatThrownBy(() -> runtime.registerView(ADDED)).isInstanceOf(RuntimeClosedException.class);
    }

    private EmbeddedOptions options(String storage, int subscriptions) {
        return storage.equals("memory") ? EmbeddedOptions.memory(subscriptions)
                : EmbeddedOptions.sqlite(directory.resolve("registration.sqlite"), subscriptions);
    }

    private static String expanded() {
        var document = JSON.readTree(configuration("sqlite"));
        ((ArrayNode) document.path("views")).add(JSON.readTree(ADDED));
        return JSON.writeValueAsString(document);
    }
}
