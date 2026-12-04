package io.zooglass.kafka.journal;

import io.zooglass.adapter.storage.JournalDatabase;
import java.nio.charset.StandardCharsets;
import java.sql.SQLException;
import java.util.Map;

import static io.zooglass.kafka.journal.Journal.*;

final class JournalSchema {
    static void create(JournalDatabase db, String digest, Map<Partition, Position> starts, Limits limits)
            throws SQLException {
        db.update("""
                CREATE TABLE identity (
                    id INTEGER PRIMARY KEY CHECK(id=1), format INTEGER NOT NULL, config TEXT NOT NULL,
                    max_records INTEGER NOT NULL, max_bytes INTEGER NOT NULL, receipt_bytes INTEGER NOT NULL,
                    max_streams INTEGER NOT NULL, used_bytes INTEGER NOT NULL CHECK(used_bytes BETWEEN 0 AND max_bytes)
                ) STRICT
                """);
        db.update("""
                CREATE TABLE partitions (
                    topic TEXT NOT NULL, shard INTEGER NOT NULL, start_offset INTEGER NOT NULL, start_epoch INTEGER,
                    observed_offset INTEGER, observed_epoch INTEGER, PRIMARY KEY(topic, shard)
                ) STRICT
                """);
        db.update("""
                CREATE TABLE bindings (
                    source TEXT NOT NULL, epoch TEXT NOT NULL, entity TEXT NOT NULL, topic TEXT NOT NULL, shard INTEGER NOT NULL,
                    PRIMARY KEY(source, epoch, entity), FOREIGN KEY(topic, shard) REFERENCES partitions(topic, shard)
                ) STRICT
                """);
        db.update("""
                CREATE TABLE entries (
                    topic TEXT NOT NULL, shard INTEGER NOT NULL, record_offset INTEGER NOT NULL,
                    next_offset INTEGER NOT NULL CHECK(next_offset>record_offset), next_epoch INTEGER,
                    digest TEXT NOT NULL, publication BLOB NOT NULL, policy BLOB NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('pending','held','resolved')), receipt TEXT, reason TEXT,
                    CHECK((state='held') = (reason IS NOT NULL)),
                    CHECK(state!='resolved' OR receipt IS NOT NULL), CHECK(state!='pending' OR receipt IS NULL),
                    PRIMARY KEY(topic,shard,record_offset), UNIQUE(topic,shard,next_offset),
                    FOREIGN KEY(topic,shard) REFERENCES partitions(topic,shard)
                ) STRICT
                """);
        db.update("CREATE UNIQUE INDEX single_unresolved ON entries((1)) WHERE state!='resolved'");
        long baseBytes = 128; // Fixed configuration digest, quota metadata and counters.
        for (var entry : starts.entrySet()) {
            var p = entry.getKey();
            var start = entry.getValue();
            baseBytes += 32 + p.topic().getBytes(StandardCharsets.UTF_8).length;
            db.update("INSERT INTO partitions(topic,shard,start_offset,start_epoch) VALUES(?,?,?,?)",
                    p.topic(), p.partition(), start.offset(), start.leaderEpoch());
        }
        if (baseBytes > limits.maxBytes()) throw new IllegalArgumentException("Configuration exceeds journal byte limit");
        db.update("INSERT INTO identity VALUES(1,1,?,?,?,?,?,?)", digest, limits.maxRecords(), limits.maxBytes(),
                limits.receiptBytes(), limits.maxStreams(), baseBytes);
    }

    static void verify(JournalDatabase db, String digest, Map<Partition, Position> starts, Limits limits)
            throws SQLException {
        if (db.count("""
                SELECT count(*) FROM identity WHERE id=1 AND format=1 AND config=? AND max_records=?
                  AND max_bytes=? AND receipt_bytes=? AND max_streams=?
                """, digest, limits.maxRecords(), limits.maxBytes(), limits.receiptBytes(), limits.maxStreams()) != 1
                || db.count("SELECT count(*) FROM partitions") != starts.size())
            throw new IllegalStateException("Journal configuration differs");
        for (var entry : starts.entrySet()) {
            Partition p = entry.getKey();
            Position start = entry.getValue();
            if (db.count("""
                    SELECT count(*) FROM partitions WHERE topic=? AND shard=? AND start_offset=? AND start_epoch IS ?
                    """, p.topic(), p.partition(), start.offset(), start.leaderEpoch()) != 1)
                throw new IllegalStateException("Journal inventory or initial position differs");
        }
    }

    private JournalSchema() {}
}
