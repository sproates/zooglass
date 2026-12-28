package io.zooglass.runtime;

import static io.zooglass.runtime.StateRowJson.JSON;

import io.zooglass.api.ViewSnapshot;
import io.zooglass.embedded.EmbeddedOutput;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.Optional;

/** One retained suffix. Only SqliteState commits or rolls back the enclosing transaction. */
final class SqliteOutput {
    private static final int RECORDING_SCHEMA = 8;
    static final int SCHEMA = 9;
    private final Connection connection;
    private final OutputProfile profile;
    private OutputCursor cursor = OutputCursor.INITIAL;
    private long fullRefusals;
    private long oversizedRefusals;
    private long tail;
    private long bytes;

    SqliteOutput(Connection connection, OutputProfile profile) {
        this.connection = connection;
        this.profile = profile;
    }

    static boolean supports(int schema) {
        return schema == RECORDING_SCHEMA || schema == SCHEMA;
    }

    static boolean present(Connection connection) throws SQLException {
        try (var query = connection.createStatement();
                var row = query.executeQuery("SELECT 1 FROM sqlite_schema WHERE name IN ('output_feed','output_records','output_cursor')")) {
            return row.next();
        }
    }

    StateImage restore(SqliteStateRows rows, RuntimeConfiguration configuration, boolean create) throws SQLException {
        if (StoreTenant.hasOwnershipTable(connection)) throw new SQLException("Protected output is unsupported");
        int schema = StoreTenant.schema(connection);
        if (create) {
            if (schema != 0 || StoreTenant.hasTables(connection)) throw new SQLException("Expected empty output file");
            var empty = rows.restore(configuration);
            initialise(configuration);
            return empty;
        }
        if (!supports(schema)) throw new SQLException("Expected output schema");
        try (var query = connection.createStatement();
                var row = query.executeQuery("SELECT profile, configuration, tail, bytes FROM output_feed WHERE id=1")) {
            if (!row.next() || !profile.equals(JSON.readValue(row.getString(1), OutputProfile.class))
                    || !JSON.readTree(row.getString(2)).equals(
                            JSON.readTree(JSON.writeValueAsString(configuration)))) {
                throw new SQLException("Output identity, limits or configuration mismatch");
            }
            tail = row.getLong(3);
            bytes = row.getLong(4);
        }
        var image = rows.restoreOutput(configuration);
        if (schema == SCHEMA) cursor = OutputCursor.read(connection, profile.feedId());
        OutputHistory.verify(connection, profile, image, configuration, cursor, tail, bytes);
        // A recording-only file must pass the original full-history checks before upgrade.
        if (schema == RECORDING_SCHEMA) OutputCursor.initialise(connection, profile.feedId());
        return image;
    }

    private void initialise(RuntimeConfiguration configuration) throws SQLException {
        try (var statement = connection.createStatement()) {
            statement.execute("""
                    CREATE TABLE output_feed (
                        id INTEGER PRIMARY KEY CHECK(id=1), profile TEXT NOT NULL, configuration TEXT NOT NULL,
                        tail INTEGER NOT NULL, bytes INTEGER NOT NULL) STRICT
                    """);
            statement.execute("""
                    CREATE TABLE output_records (
                        position INTEGER PRIMARY KEY, envelope BLOB NOT NULL, digest BLOB NOT NULL) STRICT
                    """);
        }
        try (var insert = connection.prepareStatement("INSERT INTO output_feed VALUES(1, ?, ?, 0, 0)")) {
            insert.setString(1, JSON.writeValueAsString(profile));
            insert.setString(2, JSON.writeValueAsString(configuration));
            insert.executeUpdate();
        }
        OutputCursor.initialise(connection, profile.feedId());
    }

    EmbeddedOutput.Status status() {
        var options = new EmbeddedOutput.Options(profile.consumer(), profile.maxRecords(),
                profile.maxBytes(), profile.maxRecordBytes());
        return new EmbeddedOutput.Status(profile.feedId(), options,
                tail == cursor.offset() ? null : cursor.offset() + 1,
                tail, cursor.offset(), tail - cursor.offset(), bytes, fullRefusals, oversizedRefusals);
    }

    Optional<EmbeddedOutput.Change> peek() throws SQLException {
        if (tail == cursor.offset()) return Optional.empty();
        var encoded = head();
        return Optional.of(new EmbeddedOutput.Change(profile.feedId(), cursor.offset() + 1,
                OutputRecord.text(encoded)));
    }

    private byte[] head() throws SQLException {
        try (var query = connection.prepareStatement(
                "SELECT length(envelope), envelope, digest FROM output_records WHERE position=?")) {
            query.setLong(1, Math.incrementExact(cursor.offset()));
            try (var row = query.executeQuery()) {
                if (!row.next() || row.getLong(1) > profile.maxRecordBytes()) {
                    throw new SQLException("Invalid output head");
                }
                var encoded = row.getBytes(2);
                if (!MessageDigest.isEqual(digest(encoded), row.getBytes(3))) {
                    throw new SQLException("Damaged output head");
                }
                return encoded;
            }
        }
    }

    // Caller owns the coordinator lock and has validated the feed and retry boundary.
    void acknowledge(long offset) throws SQLException {
        var encoded = head();
        var record = OutputRecord.decode(encoded);
        if (offset != cursor.offset() + 1 || record.offset() != offset || !profile.feedId().equals(record.feedId())) {
            throw new SQLException("Unexpected output head");
        }
        var next = new OutputCursor(offset, record.snapshot().version());
        long remaining = Math.subtractExact(bytes, encoded.length);
        try (var delete = connection.prepareStatement("DELETE FROM output_records WHERE position=?");
                var update = connection.prepareStatement("UPDATE output_feed SET bytes=? WHERE id=1")) {
            delete.setLong(1, offset);
            update.setLong(1, remaining);
            if (remaining < 0 || delete.executeUpdate() != 1 || update.executeUpdate() != 1) {
                throw new SQLException("Cannot prune output head");
            }
            next.write(connection, profile.feedId());
        }
        cursor = next;
        bytes = remaining;
    }

    byte[] prepare(ViewSnapshot snapshot) {
        var record = new OutputRecord(OutputRecord.FORMAT, profile.feedId(), profile.consumer(),
                Math.incrementExact(tail), snapshot);
        byte[] encoded;
        try {
            encoded = record.encode(profile.maxRecordBytes());
        } catch (OutputRecord.Refused oversized) {
            oversizedRefusals = Math.incrementExact(oversizedRefusals);
            throw oversized;
        }
        if (tail - cursor.offset() >= profile.maxRecords() || encoded.length > profile.maxBytes() - bytes) {
            fullRefusals = Math.incrementExact(fullRefusals);
            throw new OutputRecord.Refused("outputFull");
        }
        return encoded;
    }

    // A failure here or at commit permanently invalidates this owner.
    void append(byte[] encoded) throws SQLException {
        tail = Math.incrementExact(tail);
        bytes = Math.addExact(bytes, encoded.length);
        try (var insert = connection.prepareStatement("INSERT INTO output_records VALUES(?,?,?)");
                var update = connection.prepareStatement("UPDATE output_feed SET tail=?, bytes=? WHERE id=1")) {
            insert.setLong(1, tail);
            insert.setBytes(2, encoded);
            insert.setBytes(3, digest(encoded));
            update.setLong(1, tail);
            update.setLong(2, bytes);
            if (insert.executeUpdate() != 1 || update.executeUpdate() != 1) {
                throw new SQLException("Output append failed");
            }
        }
    }

    static byte[] digest(byte[] encoded) {
        try {
            return MessageDigest.getInstance("SHA-256").digest(encoded);
        } catch (NoSuchAlgorithmException failure) {
            throw new IllegalStateException(failure);
        }
    }
}
