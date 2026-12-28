package io.zooglass.runtime;

import java.nio.ByteBuffer;
import java.security.MessageDigest;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.UUID;

/** The last pruned record separates acknowledged history from the retained suffix. */
record OutputCursor(long offset, long version) {
    static final OutputCursor INITIAL = new OutputCursor(0, 0);

    static void initialise(Connection connection, UUID feedId) throws SQLException {
        try (var statement = connection.createStatement()) {
            statement.execute("""
                    CREATE TABLE output_cursor (
                        id INTEGER PRIMARY KEY CHECK(id=1), acknowledged INTEGER NOT NULL,
                        version INTEGER NOT NULL, digest BLOB NOT NULL) STRICT
                    """);
        }
        try (var insert = connection.prepareStatement("INSERT INTO output_cursor VALUES(1,0,0,?)")) {
            insert.setBytes(1, INITIAL.digest(feedId));
            if (insert.executeUpdate() != 1) throw new SQLException("Cannot create output cursor");
        }
        StoreTenant.setSchema(connection, SqliteOutput.SCHEMA);
    }

    static OutputCursor read(Connection connection, UUID feedId) throws SQLException {
        try (var query = connection.createStatement();
                var row = query.executeQuery("SELECT acknowledged, version, digest FROM output_cursor WHERE id=1")) {
            if (!row.next()) throw new SQLException("Missing output cursor");
            var cursor = new OutputCursor(row.getLong(1), row.getLong(2));
            if (cursor.offset < 0 || cursor.version < cursor.offset || (cursor.offset == 0 && cursor.version != 0)
                    || !MessageDigest.isEqual(cursor.digest(feedId), row.getBytes(3))) {
                throw new SQLException("Invalid output cursor");
            }
            return cursor;
        }
    }

    void write(Connection connection, UUID feedId) throws SQLException {
        try (var update = connection.prepareStatement(
                "UPDATE output_cursor SET acknowledged=?, version=?, digest=? WHERE id=1")) {
            update.setLong(1, offset);
            update.setLong(2, version);
            update.setBytes(3, digest(feedId));
            if (update.executeUpdate() != 1) throw new SQLException("Missing output cursor");
        }
    }

    private byte[] digest(UUID feedId) {
        return SqliteOutput.digest(ByteBuffer.allocate(32)
                .putLong(feedId.getMostSignificantBits()).putLong(feedId.getLeastSignificantBits())
                .putLong(offset).putLong(version).array());
    }
}
