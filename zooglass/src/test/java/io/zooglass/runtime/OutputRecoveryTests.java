package io.zooglass.runtime;

import static io.zooglass.runtime.SqliteOutputTests.*;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.nio.file.Files;
import java.nio.file.Path;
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
        for (var other : java.util.List.of(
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
        for (var config : java.util.List.of(RequiredContributionTests.configuration("memory"),
                RequiredContributionTests.configuration("sqlite"))) {
            assertThatThrownBy(() -> OutputProfile.create(file, config, "worker", 10, 50000, 10000))
                    .isInstanceOf(IllegalArgumentException.class);
            assertThat(file).doesNotExist();
        }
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
