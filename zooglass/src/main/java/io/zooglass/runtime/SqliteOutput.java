package io.zooglass.runtime;

import static io.zooglass.runtime.StateRowJson.JSON;

import io.zooglass.api.ViewSnapshot;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.HashMap;

/** One retained prefix. Only SqliteState commits or rolls back the enclosing transaction. */
final class SqliteOutput {
    static final int SCHEMA = 8;
    private final Connection connection;
    private final OutputProfile profile;
    private long tail;
    private long bytes;

    SqliteOutput(Connection connection, OutputProfile profile) {
        this.connection = connection;
        this.profile = profile;
    }

    static boolean present(Connection connection) throws SQLException {
        try (var query = connection.createStatement();
                var row = query.executeQuery("SELECT 1 FROM sqlite_schema WHERE name IN ('output_feed','output_records')")) {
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
        if (schema != SCHEMA) throw new SQLException("Expected output schema");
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
        verifyRecords(image, configuration);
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
        StoreTenant.setSchema(connection, SCHEMA);
    }

    private void verifyRecords(StateImage image, RuntimeConfiguration configuration) throws SQLException {
        var views = new ViewTransitions(configuration);
        String view = configuration.views().getFirst().id();
        long count = 0;
        long size = 0;
        long version = 0;
        var latest = new HashMap<StateImage.ViewEntity, Long>();
        try (var query = connection.createStatement();
                var rows = query.executeQuery("""
                        SELECT position, length(envelope), envelope, digest FROM output_records ORDER BY position
                        """)) {
            while (rows.next()) {
                if (++count > profile.maxRecords() || rows.getLong(1) != count
                        || rows.getLong(2) > profile.maxRecordBytes()) {
                    throw new SQLException("Invalid output position or length");
                }
                byte[] encoded = rows.getBytes(3);
                if (!MessageDigest.isEqual(digest(encoded), rows.getBytes(4))) {
                    throw new SQLException("Damaged output record");
                }
                var record = JSON.readValue(encoded, OutputRecord.class);
                var snapshot = record.snapshot();
                if (record.format() != OutputRecord.FORMAT || record.offset() != count
                        || !profile.feedId().equals(record.feedId()) || !profile.consumer().equals(record.consumer())
                        || !view.equals(snapshot.viewId()) || snapshot.version() <= version
                        || snapshot.version() > image.version()) {
                    throw new SQLException("Invalid output envelope");
                }
                var key = new StateImage.ViewEntity(view, snapshot.entityId());
                var current = image.views().get(key);
                if (current == null || snapshot.version() > current.version()) {
                    throw new SQLException("Output ahead of recovered view");
                }
                if (snapshot.version() == current.version()
                        && !snapshot.equals(ViewCoordinator.project(views, image, view, key.entityId()).orElseThrow())) {
                    throw new SQLException("Output snapshot differs from recovered view");
                }
                latest.put(key, snapshot.version());
                version = snapshot.version();
                size = Math.addExact(size, encoded.length);
            }
        }
        if (count != tail || size != bytes || size > profile.maxBytes()
                || latest.size() != image.views().size()
                || image.views().entrySet().stream().anyMatch(entry ->
                        !Long.valueOf(entry.getValue().version()).equals(latest.get(entry.getKey())))) {
            throw new SQLException("Output does not match committed state");
        }
    }

    byte[] prepare(ViewSnapshot snapshot) {
        var record = new OutputRecord(OutputRecord.FORMAT, profile.feedId(), profile.consumer(),
                Math.incrementExact(tail), snapshot);
        var encoded = record.encode(profile.maxRecordBytes());
        if (tail >= profile.maxRecords() || encoded.length > profile.maxBytes() - bytes) {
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

    private static byte[] digest(byte[] encoded) {
        try {
            return MessageDigest.getInstance("SHA-256").digest(encoded);
        } catch (NoSuchAlgorithmException failure) {
            throw new IllegalStateException(failure);
        }
    }
}
