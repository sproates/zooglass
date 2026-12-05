package io.zooglass.rabbitmq.journal;

import io.zooglass.adapter.storage.JournalDatabase;
import java.sql.SQLException;

/** RabbitMQ has durable identity evidence, not an acknowledged-offset checkpoint. */
final class JournalSchema {
    static void create(JournalDatabase db, String digest, Journal.Limits limits) throws SQLException {
        db.update("""
                CREATE TABLE identity(id INTEGER PRIMARY KEY CHECK(id=1), format INTEGER NOT NULL,
                config TEXT NOT NULL, max_records INTEGER NOT NULL, max_bytes INTEGER NOT NULL,
                receipt_bytes INTEGER NOT NULL, max_streams INTEGER NOT NULL,
                used_bytes INTEGER NOT NULL CHECK(used_bytes BETWEEN 0 AND max_bytes),
                stop_reason TEXT, stop_digest TEXT, CHECK(stop_reason IS NOT NULL OR stop_digest IS NULL)) STRICT
                """);
        db.update("""
                CREATE TABLE streams(source TEXT NOT NULL, epoch TEXT NOT NULL, entity TEXT NOT NULL,
                PRIMARY KEY(source,epoch,entity)) STRICT
                """);
        db.update("""
                CREATE TABLE entries(source TEXT NOT NULL, epoch TEXT NOT NULL, entity TEXT NOT NULL,
                revision INTEGER NOT NULL CHECK(revision BETWEEN 1 AND 9007199254740991),
                digest TEXT NOT NULL, publication BLOB NOT NULL, policy BLOB NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('pending','held','resolved')), receipt TEXT, reason TEXT,
                CHECK((state='held')=(reason IS NOT NULL)), CHECK(state!='resolved' OR receipt IS NOT NULL),
                CHECK(state!='pending' OR receipt IS NULL),
                PRIMARY KEY(source,epoch,entity,revision),
                FOREIGN KEY(source,epoch,entity) REFERENCES streams(source,epoch,entity)) STRICT
                """);
        db.update("CREATE UNIQUE INDEX single_unresolved ON entries((1)) WHERE state!='resolved'");
        // Includes permanent space reservation for an intake stop even when normal admission is full.
        if (limits.maxBytes() < 512) throw new IllegalArgumentException("Journal cannot reserve stop metadata");
        db.update("INSERT INTO identity VALUES(1,1,?,?,?,?,?,512,NULL,NULL)", digest,
                limits.maxRecords(), limits.maxBytes(), limits.receiptBytes(), limits.maxStreams());
    }

    static void verify(JournalDatabase db, String digest, Journal.Limits limits) throws SQLException {
        if (db.count("""
                SELECT count(*) FROM identity WHERE id=1 AND format=1 AND config=? AND max_records=?
                AND max_bytes=? AND receipt_bytes=? AND max_streams=?
                """, digest, limits.maxRecords(), limits.maxBytes(), limits.receiptBytes(), limits.maxStreams()) != 1)
            throw new IllegalStateException("Journal configuration differs");
        db.count("SELECT count(*) FROM entries");
        db.count("SELECT count(*) FROM streams");
    }

    private JournalSchema() {}
}
