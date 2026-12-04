package io.zooglass.kafka.journal;

import io.zooglass.adapter.storage.JournalDatabase;
import io.zooglass.client.PreparedPublication;
import io.zooglass.client.Receipt;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.TimeUnit;
import static io.zooglass.kafka.journal.Journal.*;

/** Uses real SQLite files and a second JVM. All expected source positions are independent literals. */
public final class JournalContractTest {
    private static final String CONFIG = "b".repeat(64);
    private static final String DIGEST = "c".repeat(64);
    private static final Partition A = new Partition("orders", 0);
    private static final Partition B = new Partition("orders", 1);
    private static final Position START = new Position(10, null);
    private static final Map<Partition, Position> STARTS = Map.of(A, START, B, START);
    private static final Limits LIMITS = new Limits(10, 64 * 1024, 2048, 3);
    private static final int STOPPED_AFTER_TRANSACTION = 17;

    public static void main(String[] args) throws Exception {
        if (args.length != 0) { child(args[0], Path.of(args[1])); return; }
        Path fixtures = Files.createTempDirectory("kafka-journal-contract-");
        try {
            lifetime(fixtures.resolve("history"));
            quotas(fixtures);
            rollback(fixtures.resolve("rollback"));
            AdmissionCrashTest.verify(fixtures.resolve("admission-crash"));
            sqliteFull(fixtures.resolve("page-limit"));
            highPosition(fixtures.resolve("high-position"));
            for (String stage : List.of("pending", "resolved")) killed(fixtures.resolve(stage), stage);
            System.out.println("Kafka journal contract passed");
        } finally {
            try (var paths = Files.walk(fixtures)) {
                for (Path path : paths.sorted(Comparator.reverseOrder()).toList()) Files.delete(path);
            }
        }
    }

    private static Input input(Partition p, long offset, String entity) {
        String raw = """
                {"sourceId":"feed","epoch":"run","sourceEntityId":"%s","publicationSequence":%d,
                 "type":"reading","payload":{"amount":9007199254740993}}
                """.formatted(entity, offset + 1);
        return new Input(p, offset, new Position(offset + 3, 4), DIGEST, PreparedPublication.prepare(raw),
                List.of(new Receipt.RequiredTarget("view", entity, "value")));
    }

    private static Receipt receipt(Input input, String status, String reason, String field) {
        var id = input.publication().identity();
        String raw = """
                {"status":"%s","reason":"%s","stream":{"sourceId":"feed","epoch":"run","sourceEntityId":"%s"},
                 "publicationSequence":%d,"version":9223372036854775807,"changedViews":[],
                 "targets":[{"viewId":"view","entityId":"%s","status":"accepted","reason":null,
                 "changedFields":[],"fields":[{"field":"%s","status":"accepted","reason":null,"changed":false}]}]}
                """.formatted(status, reason, id.sourceEntityId(), id.publicationSequence(), id.sourceEntityId(), field);
        return Receipt.parse(raw, id, 65536);
    }

    private static Receipt accepted(Input input) { return receipt(input, "committed", "sqlite", "value"); }

    private static void observeInitial(Journal journal) throws SQLException {
        for (Partition part : STARTS.keySet()) journal.observe(part, START);
    }

    private static Journal create(Path root, Limits limits) throws Exception {
        return Journal.create(root, CONFIG, STARTS, limits);
    }

    private static Journal open(Path root, Limits limits) throws Exception {
        return Journal.open(root, CONFIG, STARTS, limits);
    }

    private static void lifetime(Path path) throws Exception {
        var record = input(A, 12, "item");
        var proof = accepted(record);
        var memory = receipt(record, "applied", "memory", "value");
        rejects(IOException.class, () -> open(path, LIMITS));
        try (var journal = create(path, LIMITS)) {
            rejects(IOException.class, () -> open(path, LIMITS));
            // Other adapters acquire this same storage primitive directly. Reject before opening
            // a second descriptor, whose close could release the first process's POSIX lock.
            rejects(IOException.class, () -> JournalDatabase.acquire(path, false));
            runChild("contender", path, 0);
            journal.observe(A, START);
            rejects(IllegalStateException.class, () -> journal.admit(record));
            journal.observe(B, START);
            equal("pending", journal.admit(record).state());
            equal(record.publication().text(), journal.pending().orElseThrow().input().publication().text());
            equal("pending", journal.admit(record).state());
            rejects(IllegalStateException.class, () -> journal.admit(input(B, 13, "other")));
            rejects(IllegalStateException.class, () -> journal.admit(new Input(A, 12, record.next(), CONFIG,
                    record.publication(), record.required())));
            rejects(IllegalStateException.class, () -> journal.admit(new Input(A, 12, record.next(), DIGEST,
                    PreparedPublication.prepare(" " + record.publication().text()), record.required())));
            rejects(IllegalStateException.class, () -> journal.admit(new Input(A, 12, record.next(), DIGEST,
                    record.publication(), List.of(new Receipt.RequiredTarget("view", "item", "other")))));
            rejects(IllegalArgumentException.class, () -> journal.resolve(record, accepted(input(B, 13, "other"))));
            rejects(IllegalArgumentException.class, () -> journal.resolve(record, memory));
            rejects(IllegalArgumentException.class, () -> journal.resolve(record, receipt(record, "committed", "sqlite", "unrelated")));
            rejects(IllegalStateException.class, () -> journal.observe(A, record.next()));
            journal.hold(record, "NON_DURABLE", memory);
        }
        rejects(IllegalStateException.class, () -> Journal.open(path, DIGEST, STARTS, LIMITS));
        rejects(IllegalStateException.class, () -> Journal.open(path, CONFIG, Map.of(A, START), LIMITS));
        rejects(IllegalStateException.class, () -> open(path, new Limits(9, 64 * 1024, 2048, 3)));
        try (var journal = open(path, LIMITS)) {
            var held = journal.pending().orElseThrow();
            equal("held", held.state());
            equal("NON_DURABLE", held.holdReason());
            equal(memory.raw(), held.receipt());
            equal(List.of(new Receipt.RequiredTarget("view", "item", "value")), held.input().required());
            rejects(IllegalStateException.class, () -> journal.resolve(record, proof));
            var replay = journal.retryHeld();
            equal(record.publication().text(), replay.input().publication().text());
            journal.resolve(replay.input(), receipt(record, "duplicate", "alreadyCommitted", "value"));
            equal(true, journal.pending().isEmpty());
            equal(new Position(15, 4), journal.reconcile(A, START));
            rejects(IllegalStateException.class, () -> journal.reconcile(A, null));
            rejects(IllegalStateException.class, () -> journal.reconcile(A, new Position(11, null)));
            rejects(IllegalStateException.class, () -> journal.reconcile(A, new Position(16, null)));
            rejects(IllegalStateException.class, () -> journal.reconcile(A, new Position(15, 7)));
            rejects(IllegalStateException.class, () -> journal.admit(input(B, 15, "second")));
            journal.observe(A, new Position(15, null));
            rejects(IllegalStateException.class, () -> journal.reconcile(A, START));
            rejects(IllegalStateException.class, () -> journal.reconcile(A, new Position(15, 8)));
            rejects(IllegalStateException.class, () -> journal.admit(input(B, 15, "item")));
            var stored = journal.admit(record);
            equal("resolved", stored.state());
            equal(receipt(record, "duplicate", "alreadyCommitted", "value").raw(), stored.receipt());
            equal("pending", journal.admit(input(B, 15, "second")).state());
        }
        rejects(IOException.class, () -> create(path, LIMITS));
        // A lost lock file is a broken ownership boundary. Neither command may silently replace it.
        Files.delete(path.resolve("owner.lock"));
        rejects(IOException.class, () -> open(path, LIMITS));
        rejects(IOException.class, () -> create(path, LIMITS));
        equal(false, Files.exists(path.resolve("owner.lock")));
    }

    private static void quotas(Path root) throws Exception {
        var first = input(A, 12, "item");
        var second = input(A, 16, "other");
        for (var limits : List.of(new Limits(1, 65536, 2048, 3), new Limits(10, 65536, 2048, 1),
                new Limits(10, 3000, 2048, 3))) {
            try (var journal = create(root.resolve("capacity-" + limits.maxStreams() + "-" + limits.maxBytes()), limits)) {
                observeInitial(journal);
                journal.admit(first);
                journal.resolve(first, accepted(first));
                journal.observe(A, first.next());
                rejects(IllegalStateException.class, () -> journal.admit(second));
                equal(true, journal.pending().isEmpty());
            }
        }
        var smallReceipt = new Limits(1, 4096, 64, 1);
        try (var journal = create(root.resolve("receipt-budget"), smallReceipt)) {
            observeInitial(journal);
            journal.admit(first);
            rejects(IllegalArgumentException.class, () -> journal.resolve(first, accepted(first)));
            equal("pending", journal.pending().orElseThrow().state());
        }
    }

    private static void rollback(Path path) throws Exception {
        var record = input(A, 12, "item");
        try (var journal = create(path, LIMITS)) { observeInitial(journal); }
        // Abort after binding and entry insertion, before the quota counter can commit.
        sql(path, "CREATE TRIGGER quota_fault BEFORE UPDATE OF used_bytes ON identity BEGIN SELECT RAISE(ABORT,'fixture'); END");
        try (var journal = open(path, LIMITS)) {
            rejects(SQLException.class, () -> journal.admit(record));
            equal(true, journal.pending().isEmpty());
        }
        sql(path, "DROP TRIGGER quota_fault");
        try (var journal = open(path, LIMITS)) {
            // The failed record bound its entity to A. Success on B proves that binding rolled back as well.
            equal("pending", journal.admit(input(B, 12, "item")).state());
        }
    }

    private static void sql(Path path, String sql) throws Exception {
        try (var db = DriverManager.getConnection("jdbc:sqlite:" + path.resolve("journal.sqlite"));
             var statement = db.createStatement()) { statement.execute(sql); }
    }

    private static void sqliteFull(Path path) throws Exception {
        try (var journal = create(path, LIMITS)) { observeInitial(journal); }
        var normal = input(A, 12, "item");
        var large = new Input(A, 12, normal.next(), DIGEST, PreparedPublication.prepare(
                normal.publication().text().replace("9007199254740993", "\"" + "x".repeat(32768) + "\"")), normal.required());
        // SQLite's page cap is connection-local. Use the normal owned connection and real admit transaction.
        try (var db = JournalDatabase.acquire(path, false); var journal = new Journal(db, LIMITS)) {
            db.transaction(() -> {
                long pages = db.count("PRAGMA page_count");
                equal(pages, db.count("PRAGMA max_page_count=" + pages));
                return null;
            });
            try {
                journal.admit(large);
                throw new AssertionError("Expected SQLITE_FULL before journal admission");
            } catch (SQLException full) {
                equal(13, full.getErrorCode()); // SQLite primary result code SQLITE_FULL.
            }
        }
        try (var journal = open(path, LIMITS)) {
            equal(true, journal.pending().isEmpty());
            equal(START, journal.reconcile(A, START));
            equal("pending", journal.admit(input(B, 12, "item")).state());
        }
    }

    private static void highPosition(Path path) throws Exception {
        var top = new Position(9_007_199_254_740_991L, 6);
        var start = new Position(9_007_199_254_740_990L, 6);
        var inventory = Map.of(A, start);
        var ordinary = input(A, 12, "item");
        var last = new Input(A, start.offset(), top, DIGEST, PreparedPublication.prepare(
                ordinary.publication().text().replace("\"publicationSequence\":13", "\"publicationSequence\":9007199254740991")),
                ordinary.required());
        try (var journal = Journal.create(path, CONFIG, inventory, LIMITS)) {
            journal.observe(A, start);
            journal.admit(last);
            journal.resolve(last, accepted(last));
        }
        try (var journal = Journal.open(path, CONFIG, inventory, LIMITS)) {
            equal(top, journal.reconcile(A, start));
            journal.observe(A, top);
            equal(top, journal.admit(last).input().next());
            rejects(IllegalArgumentException.class, () -> new Position(9_007_199_254_740_992L, 6));
        }
    }

    private static void killed(Path path, String stage) throws Exception {
        runChild(stage, path, STOPPED_AFTER_TRANSACTION);
        var record = input(A, 12, "item");
        try (var journal = open(path, LIMITS)) {
            if (stage.equals("pending")) {
                equal("pending", journal.pending().orElseThrow().state());
                equal(record.publication().text(), journal.pending().orElseThrow().input().publication().text());
                equal(START, journal.reconcile(A, START));
            } else {
                equal(true, journal.pending().isEmpty());
                equal(new Position(15, 4), journal.reconcile(A, START));
                equal(accepted(record).raw(), journal.admit(record).receipt());
            }
        }
    }

    private static void child(String command, Path path) throws Exception {
        if (command.equals("contender")) {
            rejects(IOException.class, () -> open(path, LIMITS));
            return;
        }
        Journal journal = create(path, LIMITS);
        observeInitial(journal);
        var record = input(A, 12, "item");
        journal.admit(record);
        if (command.equals("resolved")) journal.resolve(record, accepted(record));
        Runtime.getRuntime().halt(STOPPED_AFTER_TRANSACTION);
    }

    private static void runChild(String mode, Path path, int expected) throws Exception {
        var child = new ProcessBuilder(Path.of(System.getProperty("java.home"), "bin", "java").toString(),
                "--enable-native-access=ALL-UNNAMED", "-cp", System.getProperty("java.class.path"),
                JournalContractTest.class.getName(), mode, path.toString())
                .inheritIO().start();
        try {
            if (!child.waitFor(15, TimeUnit.SECONDS)) throw new AssertionError("Journal child timed out");
            equal(expected, child.exitValue());
        } finally { if (child.isAlive()) child.destroyForcibly().waitFor(); }
    }

    private interface Operation { void run() throws Exception; }
    private static void rejects(Class<? extends Exception> type, Operation operation) throws Exception {
        try { operation.run(); }
        catch (Exception expected) {
            if (type.isInstance(expected)) return;
            throw expected;
        }
        throw new AssertionError("Expected " + type.getSimpleName());
    }
    private static void equal(Object expected, Object actual) {
        if (!Objects.equals(expected, actual)) throw new AssertionError("Expected " + expected + ", got " + actual);
    }
}
