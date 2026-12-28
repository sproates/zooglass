package io.zooglass.runtime;

import java.security.MessageDigest;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.HashMap;

/** Validate the retained suffix against its cursor and the independently recovered public views. */
final class OutputHistory {
    private OutputHistory() {}

    static void verify(Connection connection, OutputProfile profile, StateImage image,
            RuntimeConfiguration configuration, OutputCursor cursor, long tail, long bytes) throws SQLException {
        if (tail < cursor.offset() || tail > image.version() || cursor.version() > image.version()
                || tail - cursor.offset() > profile.maxRecords()) {
            throw new SQLException("Invalid output positions");
        }
        var views = new ViewTransitions(configuration);
        String view = configuration.views().getFirst().id();
        long count = 0;
        long size = 0;
        long version = cursor.version();
        var latest = new HashMap<StateImage.ViewEntity, Long>();
        try (var query = connection.createStatement();
                var rows = query.executeQuery("""
                        SELECT position, length(envelope), envelope, digest FROM output_records ORDER BY position
                        """)) {
            while (rows.next()) {
                if (++count > tail - cursor.offset() || rows.getLong(1) != cursor.offset() + count
                        || rows.getLong(2) > profile.maxRecordBytes()) {
                    throw new SQLException("Invalid output position or length");
                }
                byte[] encoded = rows.getBytes(3);
                if (!MessageDigest.isEqual(SqliteOutput.digest(encoded), rows.getBytes(4))) {
                    throw new SQLException("Damaged output record");
                }
                var record = OutputRecord.decode(encoded);
                var snapshot = record.snapshot();
                if (record.format() != OutputRecord.FORMAT || record.offset() != cursor.offset() + count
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
        // Older entity revisions may have been pruned. Every entity updated after the
        // cursor must still have its final public revision in the retained suffix.
        if (count != tail - cursor.offset() || size != bytes || size > profile.maxBytes()
                || image.views().entrySet().stream().anyMatch(entry ->
                        entry.getValue().version() > cursor.version()
                                && !Long.valueOf(entry.getValue().version()).equals(latest.get(entry.getKey())))) {
            throw new SQLException("Output does not match committed state");
        }
    }
}
