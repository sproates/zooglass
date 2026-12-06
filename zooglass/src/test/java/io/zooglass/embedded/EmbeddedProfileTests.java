package io.zooglass.embedded;

import static io.zooglass.embedded.EmbeddedFixtures.configuration;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class EmbeddedProfileTests {
    @TempDir Path directory;

    @Test
    void optionsRequireBoundedCapacityAndAnExplicitSqlitePath() {
        for (int count : new int[] {0, -1, 1025, Integer.MAX_VALUE}) {
            assertThatThrownBy(() -> EmbeddedOptions.memory(count)).isInstanceOf(IllegalArgumentException.class);
            assertThatThrownBy(() -> EmbeddedOptions.sqlite(directory.resolve("store.db"), count))
                    .isInstanceOf(IllegalArgumentException.class);
        }
        for (int count : new int[] {1, 1024}) {
            assertThat(EmbeddedOptions.memory(count).maxSubscriptions()).isEqualTo(count);
        }
        assertThat(EmbeddedOptions.memory(1).database()).isNull();
        assertThat(EmbeddedOptions.memory(1).storage()).isEqualTo(EmbeddedOptions.Storage.MEMORY);
        assertThatThrownBy(() -> EmbeddedOptions.sqlite(null, 1)).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> EmbeddedOptions.sqlite(Path.of(""), 1)).isInstanceOf(IllegalArgumentException.class);
        var sqlite = EmbeddedOptions.sqlite(directory.resolve("child/../state.db"), 1);
        assertThat(sqlite.storage()).isEqualTo(EmbeddedOptions.Storage.SQLITE);
        assertThat(sqlite.database()).isEqualTo(directory.resolve("state.db").toAbsolutePath());
        assertThatThrownBy(() -> EmbeddedRuntime.open(configuration("memory"), null))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void defaultsAndBothQueueBoundaryValuesOpenWithoutExposingDeliveryInternals() {
        try (var runtime = EmbeddedRuntime.open(configuration("memory"), EmbeddedOptions.memory(1))) {
            assertThat(runtime.snapshot("view", "item")).isPresent();
        }
        for (String delivery : List.of(
                "{\"slowClient\":\"disconnectOnOverflow\",\"maxQueuedMessages\":2,\"maxQueuedBytes\":1}",
                "{\"slowClient\":\"disconnectOnOverflow\",\"maxQueuedMessages\":65536,\"maxQueuedBytes\":67108864}")) {
            try (var runtime = EmbeddedRuntime.open(withDelivery(delivery), EmbeddedOptions.memory(1024))) {
                assertThat(runtime.snapshot("view", "item").orElseThrow().version()).isZero();
            }
        }
    }

    @Test
    void unsupportedProfilesAndUnknownSettingsAreRejectedBeforeStoreCreation() throws Exception {
        String base = configuration("sqlite");
        var invalid = List.of(
                base.replace("\"epoch\":\"v1\"", "\"epoch\":\"v1\",\"progress\":{\"mode\":\"contiguousSequence\",\"startSequence\":1,\"maxReceivedRanges\":2,\"maxMissingRanges\":2}"),
                base.replace("\"mode\":\"latestBySequence\"", "\"mode\":\"activeFacts\",\"facts\":{\"revision\":\"latestFactRevision\",\"maxRetainedFacts\":10,\"minimumBirthSequence\":1}"),
                base.replace("\"storage\":\"sqlite\"", "\"storage\":\"postgres\""),
                base.replaceFirst("\\{", "{\"ha\":{},"),
                base.replaceFirst("\\{", "{\"delivery\":{\"slowClient\":\"coalesceLatestState\"},"),
                base.replaceFirst("\\{", "{\"delivery\":{\"maxQueuedMessages\":65537},"),
                base.replaceFirst("\\{", "{\"delivery\":{\"maxQueuedMessages\":1},"),
                base.replaceFirst("\\{", "{\"delivery\":{\"maxQueuedBytes\":67108865},"),
                base.replaceFirst("\\{", "{\"delivery\":{\"maxQueuedBytes\":0},"),
                base.replaceFirst("\\{", "{\"unknown\":true,"),
                base.replace("\"storage\":\"sqlite\"", "\"storage\":\"memory\""));
        Path parent = directory.resolve("must-not-open");
        for (String document : invalid) {
            assertThatThrownBy(() -> EmbeddedRuntime.open(document, EmbeddedOptions.sqlite(parent.resolve("state.db"), 1)))
                    .isInstanceOf(EmbeddedConfigurationException.class);
            assertThat(Files.exists(parent)).isFalse();
        }
        assertThatThrownBy(() -> EmbeddedRuntime.open(base, EmbeddedOptions.memory(1)))
                .isInstanceOf(EmbeddedConfigurationException.class).hasMessageContaining("/storage");
    }

    @Test
    void validExcludedPoliciesReachTheEmbeddedAdmissionBoundary() {
        String base = configuration("sqlite");
        var documents = List.of(
                base.replace("\"epoch\":\"v1\"", "\"epoch\":\"v1\",\"progress\":{\"mode\":\"contiguousSequence\",\"startSequence\":1,\"maxReceivedRanges\":2,\"maxMissingRanges\":2}"),
                base.replace("\"mode\":\"latestBySequence\"", "\"mode\":\"activeFacts\",\"facts\":{\"revision\":\"latestFactRevision\",\"maxRetainedFacts\":10,\"minimumBirthSequence\":1}"),
                base.replaceFirst("\\{", "{\"delivery\":{\"slowClient\":\"coalesceLatestState\"},"));
        var paths = List.of("/sources/0/progress", "/views", "/delivery/slowClient");
        for (int index = 0; index < documents.size(); index++) {
            String document = documents.get(index);
            var failure = assertThrows(EmbeddedConfigurationException.class,
                    () -> EmbeddedRuntime.open(document, EmbeddedOptions.sqlite(directory.resolve("excluded/state.db"), 1)));
            assertThat(failure.code()).isEqualTo("unsupported-embedded-profile");
            assertThat(failure.path()).isEqualTo(paths.get(index));
            assertThat(Files.exists(directory.resolve("excluded"))).isFalse();
        }
    }

    @Test
    void invalidConfigurationReportsSafePathAndReasonWithoutRawPayloadOrParserCause() {
        String secret = "private-configuration-sentinel";
        for (String document : List.of(
                "{\"secret\":\"" + secret + "\",",
                configuration("memory").replace("\"maxStreams\":10", "\"maxStreams\":\"" + secret + "\""),
                configuration("memory") + " {\"secret\":\"" + secret + "\"}")) {
            var failure = assertThrows(EmbeddedConfigurationException.class,
                    () -> EmbeddedRuntime.open(document, EmbeddedOptions.memory(1)));
            assertThat(failure.code()).isNotBlank();
            assertThat(failure.reason()).isNotBlank();
            assertThat(failure.getCause()).isNull();
            assertThat(failure.getMessage()).doesNotContain(secret);
            assertThat(failure.reason()).doesNotContain(secret);
        }
        var mismatch = assertThrows(EmbeddedConfigurationException.class,
                () -> EmbeddedRuntime.open(configuration("sqlite"), EmbeddedOptions.memory(1)));
        assertThat(mismatch.path()).isEqualTo("/storage");
        assertThat(mismatch.code()).isEqualTo("unsupported-embedded-profile");
    }

    private static String withDelivery(String delivery) {
        return configuration("memory").replaceFirst("\\{", "{\"delivery\":" + delivery + ",");
    }
}
