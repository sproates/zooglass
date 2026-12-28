package io.zooglass.runtime;

import static io.zooglass.runtime.SqliteOutputTests.*;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class OutputRecoveryTests {
    @TempDir Path directory;

    private OutputProfile seed(Path file) {
        try (var owner = OutputProfile.create(file, configuration(false), "worker", 10, 50000, 10000)) {
            owner.apply(event("order", 1, "open"));
            assertThatThrownBy(() -> owner.define(configuration(true).views().getFirst()))
                    .isInstanceOf(UnsupportedOperationException.class);
            return owner.outputProfile;
        }
    }

    @Test
    void pinsTheOriginalStoreAndRefusesOrdinaryOrProtectedAccess() throws Exception {
        var file = directory.resolve("orders");
        var profile = seed(file);
        var config = configuration(false);
        var before = Files.readAllBytes(file);
        assertThatThrownBy(() -> seed(file)).isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(() -> new ViewCoordinator(config, file.toString())).isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(() -> StoreAdoption.adopt(file, "tenant")).isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(() -> profile.reopen(file, configuration(true))).isInstanceOf(IllegalStateException.class);
        for (var other : List.of(
                new OutputProfile(UUID.randomUUID(), "worker", 10, 50000, 10000),
                new OutputProfile(profile.feedId(), "other", 10, 50000, 10000),
                new OutputProfile(profile.feedId(), "worker", 11, 50000, 10000))) {
            assertThatThrownBy(() -> other.reopen(file, config)).isInstanceOf(IllegalStateException.class);
        }
        assertThat(Files.readAllBytes(file)).isEqualTo(before);
        var absent = directory.resolve("absent");
        assertThatThrownBy(() -> profile.reopen(absent, config)).isInstanceOf(IllegalStateException.class);
        assertThat(absent).doesNotExist();
        try (var ordinary = new ViewCoordinator(config, absent.toString())) {
            ordinary.apply(event("order", 1, "open"));
        }
        assertThatThrownBy(() -> profile.reopen(absent, config)).isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(() -> seed(absent)).isInstanceOf(IllegalStateException.class);
    }

    @Test
    void rejectsUnsupportedDefinitionsBeforeCreatingAFile() {
        var file = directory.resolve("orders");
        assertThatThrownBy(() -> OutputProfile.create(file, configuration(false), "x".repeat(257), 1, 1, 1))
                .isInstanceOf(IllegalArgumentException.class);
        assertThat(file).doesNotExist();
        var base = configuration(false);
        var tracked = new RuntimeConfiguration.Source("order", "v1",
                new RuntimeConfiguration.Progress("contiguousSequence", 1L, 10L, 10L));
        var arrival = new RuntimeConfiguration.View("dispatch",
                Map.of("order", new RuntimeConfiguration.Field("order", "updated", "arrival")));
        var timed = new RuntimeConfiguration.View("dispatch", Map.of("order",
                new RuntimeConfiguration.Field("order", "updated", "latestBySequence", null, null, null,
                        new RuntimeConfiguration.Freshness("receiptAge", 100L))));
        for (var config : List.of(
                new RuntimeConfiguration(2, "memory", 30, 10, 10, base.sources(), base.views()),
                new RuntimeConfiguration(2, "sqlite", 30, 10, 10, base.sources(), List.of(arrival)),
                new RuntimeConfiguration(2, "sqlite", 30, 10, 10, base.sources(), List.of(timed)),
                new RuntimeConfiguration(2, "sqlite", 30, 10, 10,
                        List.of(tracked, base.sources().get(1), base.sources().get(2)), base.views()),
                RequiredContributionTests.configuration("sqlite"))) {
            config.validate();
            assertThatThrownBy(() -> OutputProfile.create(file, config, "worker", 10, 50000, 10000))
                    .isInstanceOf(IllegalArgumentException.class);
            assertThat(file).doesNotExist();
        }
    }

    @Test
    void aSecondOwnerCannotWriteWhileTheFirstIsLive() {
        var file = directory.resolve("orders");
        var config = configuration(false);
        var profile = seed(file);
        try (var first = profile.reopen(file, config)) {
            assertThatThrownBy(() -> profile.reopen(file, config)).isInstanceOf(IllegalStateException.class);
            assertThat(first.apply(event("order", 2, "closed")).status()).isEqualTo("committed");
        }
    }

    @Test
    void unchangedVersionCannotHideAChangedPublicFloor() throws Exception {
        var file = directory.resolve("orders");
        var config = configuration(false);
        OutputProfile profile;
        try (var owner = OutputProfile.create(file, config, "worker", 10, 50000, 10000)) {
            profile = owner.outputProfile;
            owner.apply(event("order", 2, "open"));
        }
        execute(file, "UPDATE streams SET state=json_set(state, '$.floor', 2)");
        assertThatThrownBy(() -> profile.reopen(file, config)).isInstanceOf(IllegalStateException.class)
                .hasRootCauseMessage("Output snapshot differs from recovered view");
    }

    @ParameterizedTest
    @ValueSource(strings = {"DELETE FROM output_records", "UPDATE output_records SET position=2",
            "UPDATE output_feed SET bytes=0", "UPDATE output_feed SET tail=2",
            "UPDATE output_records SET envelope=zeroblob(length(envelope))"})
    void refusesDamagedHistory(String sql) throws Exception {
        var file = directory.resolve("orders");
        var profile = seed(file);
        execute(file, sql);
        assertThatThrownBy(() -> profile.reopen(file, configuration(false))).isInstanceOf(IllegalStateException.class);
    }

    @Test
    void failedAppendRollsBackReceiptAndStopsOwner() throws Exception {
        var file = directory.resolve("orders");
        var profile = seed(file);
        var next = event("order", 2, "closed");
        execute(file, """
                CREATE TRIGGER fail BEFORE INSERT ON output_records
                BEGIN SELECT RAISE(ABORT, 'disk fault'); END
                """);
        try (var owner = profile.reopen(file, configuration(false))) {
            assertThatThrownBy(() -> owner.apply(next)).isInstanceOf(StorageUnavailable.class);
            assertThatThrownBy(() -> owner.apply(next)).isInstanceOf(StorageUnavailable.class);
        }
        assertThat(records(file)).hasSize(1);
        execute(file, "DROP TRIGGER fail");
        try (var owner = profile.reopen(file, configuration(false))) {
            assertThat(owner.apply(next).status()).isEqualTo("committed");
        }
        assertThat(records(file)).hasSize(2);
    }

    private void execute(Path file, String sql) throws Exception {
        try (var db = SqliteConnection.openExisting(file.toString()); var statement = db.createStatement()) {
            statement.execute(sql);
        }
    }
}
