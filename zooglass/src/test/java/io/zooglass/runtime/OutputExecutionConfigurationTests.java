package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;

class OutputExecutionConfigurationTests {
    private static final String EXECUTION = """
            {"mode":"parallelOutput","workers":4,"maxSessions":16,
             "pendingMessagesPerSession":8,"maxSnapshotNodes":32768,
             "maxSnapshotUtf16Units":262144,"maxPreparedBytes":1048576}
            """;

    static String configuration(String execution) {
        return """
                {"contractVersion":2,"storage":"memory","maxStreams":1000,
                 "identityWindow":64,"maxHistoryEntries":1000,
                 "sources":[{"id":"s","epoch":"e"}],
                 "views":[{"id":"v","fields":{"value":{"sourceId":"s","type":"value","mode":"arrival"}}}],
                 "delivery":%s}
                """.formatted(execution == null ? "{}" : "{\"execution\":" + execution + "}");
    }

    @Test
    void explicitParallelLimitsAreEffectiveAndInlineDoesNotChangeStoredIdentity() {
        var parallel = RuntimeConfiguration.parseConfiguration(configuration(EXECUTION));
        assertThat(parallel.delivery().execution().parallelOutput()).isTrue();
        assertThat(parallel.delivery().execution().workers()).isEqualTo(4);
        var implicit = RuntimeConfiguration.parseConfiguration(configuration(null));
        var explicit = RuntimeConfiguration.parseConfiguration(configuration("{\"mode\":\"inline\"}"));
        assertThat(explicit).isEqualTo(implicit);
        var json = JsonMapper.builder().build();
        assertThat(json.valueToTree(implicit).path("delivery").has("execution")).isFalse();
        assertThat(json.valueToTree(parallel).path("delivery").path("execution").path("workers").intValue())
                .isEqualTo(4);
    }

    @Test
    void rejectsMissingCoercedUnknownAndInlineLimits() {
        for (String invalid : new String[] {
                "null", "{}", "{\"mode\":\"inline\",\"workers\":0}",
                "{\"mode\":\"inline\",\"workers\":null}",
                "{\"mode\":\"unknown\"}", EXECUTION.replace("\"workers\":4,", ""),
                EXECUTION.replace("\"workers\":4", "\"workers\":null"),
                EXECUTION.replace("\"workers\":4", "\"workers\":\"4\""),
                EXECUTION.replace("\"workers\":4", "\"workers\":4.5"),
                EXECUTION.replace("\"workers\":4", "\"workers\":33"),
                EXECUTION.replace("\"workers\":4", "\"workers\":2147483648"),
                EXECUTION.replace("\"workers\":4", "\"workers\":4,\"unknown\":1")}) {
            assertThatThrownBy(() -> RuntimeConfiguration.parseConfiguration(configuration(invalid)))
                    .as(invalid).isInstanceOf(RuntimeException.class);
        }
    }

    @Test
    void rejectsAggregateCaptureAndReadyLimitsEvenWhenIndividualLimitsFit() {
        for (String invalid : new String[] {
                EXECUTION.replace("\"maxPreparedBytes\":1048576", "\"maxPreparedBytes\":4194304"),
                EXECUTION.replace("\"maxSnapshotNodes\":32768", "\"maxSnapshotNodes\":32769"),
                EXECUTION.replace("\"maxSnapshotUtf16Units\":262144", "\"maxSnapshotUtf16Units\":262145")}) {
            assertThatThrownBy(() -> RuntimeConfiguration.parseConfiguration(configuration(invalid)))
                    .hasMessageContaining("Aggregate");
        }
        for (String ready : new String[] {"\"maxQueuedBytes\":16777217,", "\"maxQueuedMessages\":2049,"}) {
            var wire = configuration(EXECUTION).replace("\"execution\":", ready + "\"execution\":");
            assertThatThrownBy(() -> RuntimeConfiguration.parseConfiguration(wire))
                    .isInstanceOf(RuntimeException.class);
        }
    }

    @Test
    void rejectsUnsupportedProfilesAndDynamicRegistrationWithoutMutation() {
        for (String wire : new String[] {
                configuration(EXECUTION).replace("\"memory\"", "\"sqlite\""),
                configuration(EXECUTION).replace("\"epoch\":\"e\"", "\"epoch\":\"e\",\"progress\":{\"mode\":\"contiguousSequence\",\"startSequence\":1,\"maxReceivedRanges\":10,\"maxMissingRanges\":10}"),
                configuration(EXECUTION).replace("\"mode\":\"arrival\"", "\"mode\":\"arrival\",\"freshness\":{\"mode\":\"receiptAge\",\"staleAfterMillis\":50}")}) {
            assertThatThrownBy(() -> RuntimeConfiguration.parseConfiguration(wire))
                    .isInstanceOf(IllegalArgumentException.class);
        }
        try (var runtime = new ViewCoordinator(RuntimeConfiguration.parseConfiguration(configuration(EXECUTION)))) {
            var before = runtime.snapshot("v", "entity");
            assertThatThrownBy(() -> runtime.applyExplained(null))
                    .isInstanceOf(IllegalArgumentException.class).hasMessageContaining("Parallel output");
            assertThatThrownBy(() -> runtime.define(null)).isInstanceOf(UnsupportedOperationException.class);
            assertThat(runtime.snapshot("v", "entity")).isEqualTo(before);
        }
    }
}
