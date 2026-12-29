package example;

import io.zooglass.embedded.EmbeddedOutput;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.SQLException;
import java.util.UUID;
import tools.jackson.databind.json.JsonMapper;

/** Application-owned transaction. The single feed is pinned before the first publication. */
final class Inbox {
    private static final JsonMapper JSON = new JsonMapper();

    static void initialise(Connection db, UUID id) throws SQLException {
        try (var sql = db.createStatement()) {
            sql.execute("CREATE TABLE source (id INTEGER PRIMARY KEY CHECK(id=1), feed TEXT NOT NULL UNIQUE) STRICT");
            sql.execute("""
                    CREATE TABLE inbox (
                        feed TEXT NOT NULL REFERENCES source(feed), position INTEGER PRIMARY KEY CHECK(position>0),
                        envelope TEXT NOT NULL) STRICT
                    """);
            sql.execute("""
                    CREATE TABLE orders (
                        entity TEXT PRIMARY KEY, revision INTEGER NOT NULL REFERENCES inbox(position),
                        eligible INTEGER NOT NULL CHECK(eligible IN (0,1))) STRICT
                    """);
            sql.execute("""
                    CREATE TABLE reviews (
                        revision INTEGER PRIMARY KEY REFERENCES inbox(position), entity TEXT NOT NULL,
                        action TEXT NOT NULL CHECK(action IN ('review','withdraw'))) STRICT
                    """);
        }
        try (var pin = db.prepareStatement("INSERT INTO source VALUES (1, ?)")) {
            pin.setString(1, id.toString());
            writeOne(pin);
        }
        db.commit();
    }

    private static void writeOne(PreparedStatement statement) throws SQLException {
        if (statement.executeUpdate() != 1) throw new SQLException("Expected one destination row");
    }

    static UUID feedId(Connection db) throws SQLException {
        try (var query = db.createStatement(); var row = query.executeQuery("SELECT feed FROM source WHERE id=1")) {
            if (!row.next()) throw new SQLException("Missing pinned feed");
            return UUID.fromString(row.getString(1));
        }
    }

    static String commitOnce(Connection db, EmbeddedOutput.Change change) throws SQLException {
        if (db.getAutoCommit()) throw new SQLException("Destination requires an explicit transaction");
        try {
            String action = stage(db, change);
            db.commit();
            return action;
        } catch (SQLException | RuntimeException failure) {
            try {
                db.rollback();
            } catch (SQLException rollback) {
                failure.addSuppressed(rollback);
            }
            throw failure;
        }
    }

    static long verifiedPosition(Connection db) throws SQLException {
        try (var query = db.createStatement();
                var row = query.executeQuery("SELECT count(*), coalesce(max(position),0) FROM inbox")) {
            row.next();
            long last = row.getLong(2);
            if (row.getLong(1) != last) throw new SQLException("Incomplete inbox");
            return last;
        }
    }

    private static String stage(Connection db, EmbeddedOutput.Change change) throws SQLException {
        if (!feedId(db).equals(change.feedId())) throw new SQLException("Unexpected feed");
        long last;
        try (var query = db.createStatement();
                var row = query.executeQuery("SELECT coalesce(max(position),0) FROM inbox")) {
            row.next();
            last = row.getLong(1);
        }
        if (change.offset() <= last) {
            verifyDuplicate(db, change);
            return "already applied";
        }
        if (change.offset() != Math.incrementExact(last)) throw new SQLException("Delivery gap");

        var envelope = JSON.readTree(change.json());
        var snapshot = envelope.path("snapshot");
        if (!envelope.path("format").isInt() || envelope.path("format").intValue() != 1
                || !change.feedId().toString().equals(envelope.path("feedId").stringValue())
                || !envelope.path("offset").isIntegralNumber() || !envelope.path("offset").canConvertToLong()
                || change.offset() != envelope.path("offset").longValue()
                || !Fulfilment.LIMITS.consumer().equals(envelope.path("consumer").stringValue())
                || !"dispatch".equals(snapshot.path("viewId").stringValue())) {
            throw new SQLException("Unexpected delivery envelope");
        }
        String entity = snapshot.path("entityId").stringValue();
        boolean eligible = "ready".equals(snapshot.at("/status/publication").stringValue())
                && "open".equals(snapshot.at("/data/order/state").stringValue())
                && "paid".equals(snapshot.at("/data/payment/state").stringValue())
                && "reserved".equals(snapshot.at("/data/stock/state").stringValue());

        try (var insert = db.prepareStatement("INSERT INTO inbox VALUES (?, ?, ?)")) {
            insert.setString(1, change.feedId().toString());
            insert.setLong(2, change.offset());
            insert.setString(3, change.json());
            writeOne(insert);
        }
        boolean previous = replaceOrder(db, entity, change.offset(), eligible);
        if (previous == eligible) return "snapshot only";

        String action = eligible ? "review" : "withdraw";
        try (var insert = db.prepareStatement("INSERT INTO reviews VALUES (?, ?, ?)")) {
            insert.setLong(1, change.offset());
            insert.setString(2, entity);
            insert.setString(3, action);
            writeOne(insert);
        }
        return action + " " + entity;
    }

    private static void verifyDuplicate(Connection db, EmbeddedOutput.Change change) throws SQLException {
        try (var query = db.prepareStatement("SELECT envelope FROM inbox WHERE position=?")) {
            query.setLong(1, change.offset());
            try (var row = query.executeQuery()) {
                if (!row.next() || !change.json().equals(row.getString(1))) {
                    throw new SQLException("Conflicting delivery");
                }
            }
        }
    }

    private static boolean replaceOrder(Connection db, String entity, long offset, boolean eligible) throws SQLException {
        boolean previous;
        try (var read = db.prepareStatement("SELECT eligible FROM orders WHERE entity=?")) {
            read.setString(1, entity);
            try (var row = read.executeQuery()) {
                previous = row.next() && row.getBoolean(1);
            }
        }
        try (var replace = db.prepareStatement("""
                INSERT INTO orders VALUES (?, ?, ?) ON CONFLICT(entity)
                DO UPDATE SET revision=excluded.revision, eligible=excluded.eligible
                """)) {
            replace.setString(1, entity);
            replace.setLong(2, offset);
            replace.setBoolean(3, eligible);
            writeOne(replace);
        }
        return previous;
    }
}
