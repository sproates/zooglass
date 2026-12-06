package io.zooglass.embedded;

import static io.zooglass.embedded.EmbeddedFixtures.configuration;
import static io.zooglass.embedded.EmbeddedFixtures.publication;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.math.BigDecimal;
import java.util.List;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.json.JsonMapper;

class EmbeddedReceiptTests {
    private static final JsonMapper JSON = JsonMapper.builder()
            .enable(DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS).build();

    @Test
    void snapshotWrappersRetainTheMaximumAcceptedPublicationDepth() {
        int depth = tools.jackson.core.StreamReadConstraints.defaults().getMaxNestingDepth();
        String payload = "{\"nested\":" + "[".repeat(depth - 2) + "0" + "]".repeat(depth - 2) + "}";
        var factory = tools.jackson.core.json.JsonFactory.builder()
                .streamReadConstraints(tools.jackson.core.StreamReadConstraints.builder()
                        .maxNestingDepth(depth + 32).build()).build();
        var reader = new JsonMapper(factory);
        try (var runtime = EmbeddedRuntime.open(configuration("memory"), EmbeddedOptions.memory(1))) {
            assertThat(runtime.publish(publication(1, payload)).status()).isEqualTo("applied");
            var snapshot = runtime.snapshot("view", "item").orElseThrow();
            assertThat(reader.readTree(snapshot.json()).at("/data/value")).isEqualTo(reader.readTree(payload));
            assertThat(runtime.publish(publication(2, "{\"healthy\":true}")).status()).isEqualTo("applied");
            assertThat(reader.readTree(runtime.snapshot("view", "item").orElseThrow().json())
                    .at("/data/value/healthy").asBoolean()).isTrue();
        }
    }

    @Test
    void exactNumbersPublicProjectionAndRetainedDuplicatesUseTheOrdinaryFacade() {
        String input = publication(9007199254740991L,
                "{\"whole\":9007199254740993,\"fraction\":0.123456789012345678}");
        try (var runtime = EmbeddedRuntime.open(configuration("memory"), EmbeddedOptions.memory(1))) {
            assertThat(runtime.snapshot("absent", "item")).isEmpty();
            var baseline = runtime.snapshot("view", "item").orElseThrow();
            assertThat(baseline.version()).isZero();
            assertThat(JSON.readTree(baseline.json()).path("data").isEmpty()).isTrue();
            var original = runtime.publish(input);
            assertThat(original.status()).isEqualTo("applied");
            assertThat(original.reason()).isEqualTo("memory");
            assertThat(original.stream()).isEqualTo(new PublicationReceipt.Stream("feed", "v1", "item"));
            assertThat(original.publicationSequence()).isEqualTo(9007199254740991L);
            assertThat(original.version()).isEqualTo(1L);
            assertThat(original.changedViews()).containsExactly("view");
            assertThat(original.targets()).containsExactly(new PublicationReceipt.Target("view", "item", "accepted", null,
                    List.of("value"), List.of(new PublicationReceipt.Field("value", "accepted", null, true))));

            var snapshot = runtime.snapshot("view", "item").orElseThrow();
            var envelope = JSON.readTree(snapshot.json());
            assertThat(snapshot.viewId()).isEqualTo("view");
            assertThat(snapshot.entityId()).isEqualTo("item");
            assertThat(snapshot.version()).isEqualTo(1L);
            assertThat(envelope.at("/data/value/whole").longValue()).isEqualTo(9007199254740993L);
            assertThat(envelope.at("/data/value/fraction").decimalValue())
                    .isEqualByComparingTo(new BigDecimal("0.123456789012345678"));
            assertThat(envelope.path("data")).isEqualTo(JSON.readTree(
                    "{\"value\":{\"whole\":9007199254740993,\"fraction\":0.123456789012345678}}"));
            assertThat(envelope.at("/provenance/value/sourceId").asText()).isEqualTo("feed");
            assertThat(envelope.at("/publicationSequences/value/0").longValue()).isEqualTo(9007199254740991L);
            assertThat(baseline.version()).isZero();
            assertThat(JSON.readTree(baseline.json()).path("data").isEmpty()).isTrue();

            var duplicate = runtime.publish(input);
            assertThat(duplicate.status()).isEqualTo("duplicate");
            assertThat(duplicate.reason()).isEqualTo("alreadyApplied");
            assertThat(duplicate.version()).isEqualTo(original.version());
            assertThat(duplicate.targets()).isEqualTo(original.targets());
            assertThat(duplicate.changedViews()).isEmpty();
            assertThat(runtime.publish(input.replace("9007199254740993", "2")).reason()).isEqualTo("identityConflict");
            assertThat(runtime.snapshot("view", "item").orElseThrow()).isEqualTo(snapshot);
        }
    }

    @Test
    void malformedEnvelopesReturnUnidentifiedRejectionsAndDoNotPoisonTheRuntime() {
        String valid = publication(1, "{}");
        var invalid = new java.util.ArrayList<>(List.of(
                "", "null", "[]", "{", valid + " {}",
                valid.replace("\"publicationSequence\":1", "\"publicationSequence\":1.0"),
                valid.replace("\"publicationSequence\":1", "\"publicationSequence\":9007199254740992"),
                valid.replace("\"payload\":{}", "\"payload\":{\"value\":1,\"value\":2}"),
                valid.replace("\"item\"", "\"\\ud800\""),
                valid.replace("\"payload\":{}", "\"payload\":{},\"fact\":{}")));
        invalid.add(null);
        try (var runtime = EmbeddedRuntime.open(configuration("memory"), EmbeddedOptions.memory(1))) {
            for (String input : invalid) {
                var result = runtime.publish(input);
                assertThat(result.status()).isEqualTo("rejected");
                assertThat(result.reason()).isEqualTo("invalidEnvelope");
                assertThat(result.stream()).isNull();
                assertThat(result.publicationSequence()).isNull();
                assertThat(result.version()).isNull();
                assertThat(result.targets()).isEmpty();
            }
            assertThat(runtime.publish(valid).status()).isEqualTo("applied");
            assertThat(runtime.snapshot("view", "item").orElseThrow().version()).isEqualTo(1L);
            assertThatThrownBy(() -> runtime.snapshot("", "item")).isInstanceOf(IllegalArgumentException.class);
            assertThatThrownBy(() -> runtime.snapshot("view", null)).isInstanceOf(IllegalArgumentException.class);
            assertThatThrownBy(() -> runtime.snapshot("view", "\ud800")).isInstanceOf(IllegalArgumentException.class);
            assertThat(runtime.snapshot("view", "item")).isPresent();
        }
    }

    @Test
    void wellFormedFactsKeepSourceAndEpochAdmissionOrderAndRejectedIdentity() {
        String fact = publication(1, "{}").replace("\"payload\":{}",
                "\"payload\":{},\"fact\":{\"birthSequence\":1,\"revision\":1,\"operation\":\"create\"}");
        try (var runtime = EmbeddedRuntime.open(configuration("memory"), EmbeddedOptions.memory(1))) {
            assertThat(runtime.publish(fact.replace("\"feed\"", "\"unknown\"")).reason()).isEqualTo("unknownSource");
            assertThat(runtime.publish(fact.replace("\"v1\"", "\"other\"")).reason()).isEqualTo("unknownEpoch");
            var refused = runtime.publish(fact);
            assertThat(refused.status()).isEqualTo("rejected");
            assertThat(refused.reason()).isEqualTo("factsNotConfigured");
            assertThat(refused.stream()).isEqualTo(new PublicationReceipt.Stream("feed", "v1", "item"));
            assertThat(refused.publicationSequence()).isEqualTo(1L);
            assertThat(refused.version()).isZero();
            assertThat(refused.targets()).isEmpty();
            assertThat(runtime.publish(publication(1, "{}")).status()).isEqualTo("applied");
        }
    }

    @Test
    void topLevelSuccessRetainsRejectedMappedTargetAndItsNullEntity() {
        String mapped = """
                {"contractVersion":2,"storage":"memory","maxStreams":10,"identityWindow":10,
                 "maxHistoryEntries":3,"sources":[{"id":"feed","epoch":"v1"}],"views":[
                  {"id":"summary","entities":{"feed":{"mode":"lookupEntity","keys":{"known":"order"}}},
                   "fields":{"value":{"sourceId":"feed","type":"reading","mode":"latestBySequence"}}},
                  {"id":"detail","fields":{"value":{"sourceId":"feed","type":"reading","mode":"latestBySequence"}}}]}
                """;
        try (var runtime = EmbeddedRuntime.open(mapped, EmbeddedOptions.memory(1))) {
            var result = runtime.publish(publication(1, "{\"paid\":true}"));
            assertThat(result.status()).isEqualTo("applied");
            assertThat(result.changedViews()).containsExactly("detail");
            assertThat(result.targets()).containsExactly(
                    new PublicationReceipt.Target("summary", null, "rejected", "unknownEntityMapping", List.of(), List.of()),
                    new PublicationReceipt.Target("detail", "item", "accepted", null, List.of("value"),
                            List.of(new PublicationReceipt.Field("value", "accepted", null, true))));
            var duplicate = runtime.publish(publication(1, "{\"paid\":true}"));
            assertThat(duplicate.targets()).isEqualTo(result.targets());
            assertThat(duplicate.changedViews()).isEmpty();
            assertThat(JSON.readTree(runtime.snapshot("summary", "order").orElseThrow().json()).path("data").isEmpty()).isTrue();
            assertThat(JSON.readTree(runtime.snapshot("detail", "item").orElseThrow().json()).at("/data/value/paid").booleanValue()).isTrue();
        }
    }
}
