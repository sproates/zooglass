package io.zooglass.runtime;

import static io.zooglass.runtime.EmbeddedOutputTest.*;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedOutput;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.RuntimeUnavailableException;
import java.nio.file.Path;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class OutputAcknowledgementTest {
    @TempDir Path directory;

    private EmbeddedOptions options() {
        return EmbeddedOptions.sqlite(directory.resolve("orders"), 2);
    }

    private EmbeddedOutput.Change seed() {
        try (var owner = EmbeddedRuntime.createWithOutput(CONFIG, options(), LIMITS)) {
            owner.publish(event("A", 1));
            owner.publish(event("B", 1));
            return owner.output().peek().orElseThrow();
        }
    }

    private EmbeddedRuntime reopen(UUID id) {
        return EmbeddedRuntime.reopenWithOutput(CONFIG, options(), LIMITS, id);
    }

    private void execute(String... commands) throws Exception {
        try (var db = SqliteConnection.openExisting(options().database().toString()); var statement = db.createStatement()) {
            for (var command : commands) statement.execute(command);
        }
    }

    @Test
    void failureAfterDeletionRollsBackTheHeadAccountingAndCursor() throws Exception {
        var first = seed();
        execute("""
                CREATE TRIGGER stop_ack BEFORE UPDATE ON output_cursor
                BEGIN SELECT RAISE(ABORT, 'cursor write failed'); END
                """);
        EmbeddedOutput.Status before;
        try (var owner = reopen(first.feedId())) {
            var feed = owner.output();
            before = feed.status();
            assertThatThrownBy(() -> feed.acknowledge(first.feedId(), 1))
                    .isInstanceOf(RuntimeUnavailableException.class);
            assertThatThrownBy(feed::peek).isInstanceOf(RuntimeUnavailableException.class);
            assertThatThrownBy(feed::status).isInstanceOf(RuntimeUnavailableException.class);
            assertThatThrownBy(() -> owner.publish(event("C", 1))).isInstanceOf(RuntimeUnavailableException.class);
        }
        execute("DROP TRIGGER stop_ack");
        try (var owner = reopen(first.feedId())) {
            assertThat(owner.output().status()).isEqualTo(before);
            assertThat(owner.output().peek()).contains(first);
            owner.output().acknowledge(first.feedId(), 1);
            assertThat(owner.output().peek().orElseThrow().offset()).isEqualTo(2);
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"DELETE FROM output_cursor", "UPDATE output_cursor SET acknowledged=0",
            "UPDATE output_cursor SET version=2", "UPDATE output_cursor SET digest=zeroblob(32)",
            "DELETE FROM output_records", "UPDATE output_records SET position=3",
            "UPDATE output_feed SET tail=3", "UPDATE output_feed SET bytes=0",
            "UPDATE output_records SET envelope=zeroblob(length(envelope))"})
    void rejectsDamageAfterPruning(String damage) throws Exception {
        var id = seed().feedId();
        try (var owner = reopen(id)) {
            owner.output().acknowledge(id, 1);
        }
        execute(damage);
        assertThatThrownBy(() -> reopen(id)).isInstanceOf(RuntimeUnavailableException.class);
    }

    @Test
    void upgradesOnlyANewlyVerifiedUnprunedRecordingStore() throws Exception {
        var first = seed();
        execute("DROP TABLE output_cursor", "PRAGMA user_version=8");
        try (var owner = reopen(first.feedId())) {
            var feed = owner.output();
            assertThat(feed.peek()).contains(first);
            feed.acknowledge(first.feedId(), 1);
        }
        try (var owner = reopen(first.feedId())) {
            assertThat(owner.output().status().acknowledged()).isOne();
        }
        // A missing cursor cannot turn a pruned store back into a new feed.
        execute("DROP TABLE output_cursor", "PRAGMA user_version=8");
        assertThatThrownBy(() -> reopen(first.feedId())).isInstanceOf(RuntimeUnavailableException.class);
        try (var db = SqliteConnection.openExisting(options().database().toString())) {
            assertThat(StoreTenant.schema(db)).isEqualTo(8);
        }
    }
}
