package io.zooglass.embedded;

import static io.zooglass.embedded.EmbeddedFixtures.configuration;
import static io.zooglass.embedded.EmbeddedFixtures.publication;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import io.zooglass.runtime.StoreAdoption;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class EmbeddedPersistenceTests {
    @TempDir Path directory;

    @Test
    void sqliteOwnsOneStoreAndReopensItsOriginalReceiptAndPublicState() {
        var options = EmbeddedOptions.sqlite(directory.resolve("state.db"), 1);
        String config = configuration("sqlite"), input = publication(7, "{\"value\":9007199254740993}");
        PublicationReceipt original;
        EmbeddedSnapshot snapshot;
        try (var runtime = EmbeddedRuntime.open(config, options)) {
            original = runtime.publish(input);
            assertThat(original.status()).isEqualTo("committed");
            assertThat(original.reason()).isEqualTo("sqlite");
            snapshot = runtime.snapshot("view", "item").orElseThrow();
            assertThatThrownBy(() -> EmbeddedRuntime.open(config, options))
                    .isInstanceOf(RuntimeUnavailableException.class);
            assertThat(runtime.snapshot("view", "item").orElseThrow()).isEqualTo(snapshot);
            try (var independent = EmbeddedRuntime.open(config,
                    EmbeddedOptions.sqlite(directory.resolve("other.db"), 1))) {
                assertThat(independent.snapshot("view", "item").orElseThrow().version()).isZero();
            }
        }
        try (var reopened = EmbeddedRuntime.open(config, options)) {
            assertThat(reopened.snapshot("view", "item").orElseThrow()).isEqualTo(snapshot);
            var retry = reopened.publish(input);
            assertThat(retry.status()).isEqualTo("duplicate");
            assertThat(retry.reason()).isEqualTo("alreadyCommitted");
            assertThat(retry.version()).isEqualTo(original.version());
            assertThat(retry.targets()).isEqualTo(original.targets());
            assertThat(retry.changedViews()).isEmpty();
        }
    }

    @Test
    void memoryOwnersAreIndependentAndClosedHandlesCannotBeRevived() {
        var first = EmbeddedRuntime.open(configuration("memory"), EmbeddedOptions.memory(1));
        try (var second = EmbeddedRuntime.open(configuration("memory"), EmbeddedOptions.memory(1))) {
            first.publish(publication(1, "{}"));
            assertThat(second.snapshot("view", "item").orElseThrow().version()).isZero();
        } finally {
            first.close();
        }
        first.close();
        assertThatThrownBy(() -> first.publish(publication(2, "{}"))).isInstanceOf(RuntimeClosedException.class);
        assertThatThrownBy(() -> first.snapshot("view", "item")).isInstanceOf(RuntimeClosedException.class);
        try (var fresh = EmbeddedRuntime.open(configuration("memory"), EmbeddedOptions.memory(1))) {
            assertThat(fresh.snapshot("view", "item").orElseThrow().version()).isZero();
        }
    }

    @Test
    void publicFacadeCannotOpenAProtectedStoreOrDamageItsOwnershipMarker() {
        Path database = directory.resolve("protected.db");
        var options = EmbeddedOptions.sqlite(database, 1);
        try (var initial = EmbeddedRuntime.open(configuration("sqlite"), options)) {
            initial.publish(publication(1, "{\"private\":true}"));
        }
        // Fixture setup uses the existing offline ownership tool, not an embedded bypass API.
        StoreAdoption.adopt(database, "tenant-a");
        assertThatThrownBy(() -> EmbeddedRuntime.open(configuration("sqlite"), options))
                .isInstanceOf(RuntimeUnavailableException.class)
                .hasRootCauseMessage("Open demo mode cannot open a tenant-bound store");
        StoreAdoption.adopt(database, "tenant-a");
        assertThatThrownBy(() -> StoreAdoption.adopt(database, "tenant-b"))
                .hasRootCauseMessage("Database tenant does not match the configured tenant");
        assertThatThrownBy(() -> EmbeddedRuntime.open(configuration("sqlite"), options))
                .isInstanceOf(RuntimeUnavailableException.class);
    }
}
