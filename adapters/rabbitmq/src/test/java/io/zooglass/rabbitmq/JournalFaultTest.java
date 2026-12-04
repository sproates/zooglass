package io.zooglass.rabbitmq;

import io.zooglass.adapter.storage.JournalDatabase;
import io.zooglass.client.PreparedPublication;
import io.zooglass.client.Receipt;
import io.zooglass.rabbitmq.journal.Journal;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.sql.*;
import java.util.*;
import java.util.concurrent.*;
import static io.zooglass.rabbitmq.FoundationTest.*;
import static io.zooglass.rabbitmq.journal.Journal.*;

final class JournalFaultTest {
    interface Checked { void run() throws Exception; }
    private static void require(boolean value, String message) {
        if (!value) throw new AssertionError(message);
    }
    private static void rejects(Checked work) throws Exception {
        try { work.run(); } catch (IllegalArgumentException | IllegalStateException expected) { return; }
        throw new AssertionError("Expected refusal");
    }

    static void verify(Path root) throws Exception {
        literalMapping();
        quotaStop(root.resolve("stream-full"));
        exactByteCapacity(root);
        retainedBytes(root.resolve("retained-bytes"));
        rollback(root.resolve("rollback"));
        diskFull(root.resolve("disk-full"));
        concurrentConflict(root.resolve("concurrent"));
        conflictBehindUnresolved(root);
        System.out.println("Literal mapping, atomic stops, rollback, disk failure and concurrent identity passed");
    }

    private static void literalMapping() throws Exception {
        String raw = """
                {"entityId":"é🚲","revision":7,"payload":{"decimal":1.00000000000000000001,"amount":9007199254740993}}
                """;
        var mapped = InputMapping.translate(SOURCE, raw.getBytes(StandardCharsets.UTF_8));
        String expected = """
                {"sourceId":"payments","epoch":"epoch","sourceEntityId":"é🚲","publicationSequence":7,"type":"payment","payload":{"decimal":1.00000000000000000001,"amount":9007199254740993}}
                """.strip();
        require(mapped.publication().text().equals(expected), "Literal output differs");
        require(mapped.bodyDigest().equals("54f16ee6808b62efcd2901213da6c0ce81e40c5ab690e0501eb5e91fb896d106"),
                "Independent SHA-256 differs");
        require(mapped.required().equals(List.of(new Receipt.RequiredTarget("orders", "é🚲", "payment"))),
                "Wrong literal target");
        String reordered = "{\"payload\":{},\"revision\":1,\"entityId\":\"é\"}";
        require(InputMapping.translate(SOURCE, reordered.getBytes(StandardCharsets.UTF_8)).publication().text()
                .endsWith("\"payload\":{}}"), "Payload-first mapping failed");
        rejects(() -> InputMapping.translate(SOURCE,
                "{\"entityId\":\"A\",\"revision\":1,\"payload\":{\"n\":1e1000000}}".getBytes(StandardCharsets.UTF_8)));
        input("é".repeat(64), 1);
        rejects(() -> input("é".repeat(64) + "x", 1));
        rejects(() -> InputMapping.translate(SOURCE,
                "{\"entityId\":\"\\uD800\",\"revision\":1,\"payload\":{}}".getBytes(StandardCharsets.UTF_8)));
    }

    private static void quotaStop(Path path) throws Exception {
        var limits = new Limits(5, 65536, 2048, 1);
        Input a = input("A", 1);
        try (var journal = Journal.create(path, CONFIG, limits)) {
            journal.admit(a); journal.resolve(a, accepted(a));
            rejects(() -> journal.admit(input("B", 1)));
            require(journal.status().stop() != null && journal.status().stop().reason().equals("stream-capacity"),
                    "Stream stop not committed");
        }
        try (var journal = Journal.open(path, CONFIG, limits)) {
            rejects(() -> journal.admit(input("A", 2)));
            rejects(journal::pending);
            journal.resumeIntake();
            require(journal.admit(a).state().equals("resolved"), "Known duplicate lost");
            journal.stopIntake("body-limit", null); // No callback body exists for client-side rejection.
        }
        try (var journal = Journal.open(path, CONFIG, limits)) {
            require(journal.status().stop().reason().equals("body-limit")
                    && journal.status().stop().bodyDigest() == null, "No-body stop lost");
        }
    }

    private static void exactByteCapacity(Path root) throws Exception {
        Input a = input("A", 1);
        // Independent charge: 512 fixed + 256 row + 2048 receipt + 172 publication
        // + 30 policy + 14 identity + (32 + 14) new stream = 3078 bytes.
        Limits exact = new Limits(2, 3078, 2048, 2);
        Path path = root.resolve("exact-bytes");
        try (var journal = Journal.create(path, CONFIG, exact)) {
            journal.admit(a);
            require(journal.status().reservedBytes() == 3078, "Exact byte charge differs");
        }
        for (Limits changed : List.of(new Limits(3, 3078, 2048, 2),
                new Limits(2, 3079, 2048, 2), new Limits(2, 3078, 2049, 2),
                new Limits(2, 3078, 2048, 3))) {
            rejects(() -> Journal.open(path, CONFIG, changed));
        }
        Path shortPath = root.resolve("one-byte-short");
        Limits shortLimit = new Limits(2, 3077, 2048, 2);
        try (var journal = Journal.create(shortPath, CONFIG, shortLimit)) {
            rejects(() -> journal.admit(a));
            require(journal.status().records() == 0 && journal.status().streams() == 0
                    && journal.status().reservedBytes() == 512
                    && journal.status().stop().reason().equals("byte-capacity"), "Policy bytes were not reserved");
        }
        try (var journal = Journal.open(shortPath, CONFIG, shortLimit)) {
            rejects(journal::pending);
            require(journal.status().stop() != null, "One-byte-short stop did not persist");
        }
    }

    private static void retainedBytes(Path path) throws Exception {
        Input a = input("A", 1);
        try (var journal = Journal.create(path, CONFIG, LIMITS)) {
            journal.admit(a);
            var changed = new Input(a.bodyDigest(), PreparedPublication.prepare(a.publication().text()
                    .replace("9007199254740993", "3")), List.of(new Receipt.RequiredTarget("other", "A", "value")));
            require(journal.admit(changed).input().publication().text().equals(a.publication().text()),
                    "Retry replaced original translated bytes");
            require(journal.retained(a.publication().identity(), a.bodyDigest()).orElseThrow().input()
                    .required().equals(a.required()), "Retry changed target policy");
            rejects(() -> journal.resolve(changed, accepted(a)));
            journal.resolve(a, receipt(a, "duplicate", "alreadyCommitted", "payment"));
            Input b = input("B", 1); journal.admit(b);
            rejects(() -> journal.retained(a.publication().identity(), a.bodyDigest()));
            rejects(() -> journal.admit(a));
            journal.hold(b, "unknown", null);
            rejects(() -> journal.admit(a));
        }
        try (var journal = Journal.create(path.resolveSibling("receipt-size"), CONFIG,
                new Limits(2, 65536, 16, 2))) {
            journal.admit(a);
            rejects(() -> journal.resolve(a, accepted(a)));
            require(journal.pending().orElseThrow().state().equals("pending"), "Oversized receipt changed state");
        }
    }

    private static void rollback(Path path) throws Exception {
        try (var journal = Journal.create(path, CONFIG, LIMITS)) {
            try (var external = DriverManager.getConnection("jdbc:sqlite:" + path.resolve("journal.sqlite"));
                 var statement = external.createStatement()) {
                statement.execute("CREATE TRIGGER refuse_charge BEFORE UPDATE OF used_bytes ON identity "
                        + "BEGIN SELECT RAISE(ABORT,'injected charge failure'); END");
                boolean failed = false;
                try { journal.admit(input("A", 1)); }
                catch (SQLException expected) {
                    failed = expected.getMessage().contains("injected charge failure");
                }
                require(failed, "Fault did not interrupt the final admission charge");
                require(journal.status().records() == 0 && journal.status().streams() == 0
                        && journal.status().reservedBytes() == 512, "Partial admission escaped rollback");
                statement.execute("DROP TRIGGER refuse_charge");
            }
            journal.admit(input("A", 1));
        }
    }

    private static void diskFull(Path path) throws Exception {
        try (var journal = Journal.create(path, CONFIG, LIMITS)) {
            var ownerField = Journal.class.getDeclaredField("db"); ownerField.setAccessible(true);
            var connectionField = JournalDatabase.class.getDeclaredField("connection");
            connectionField.setAccessible(true);
            Connection connection = (Connection) connectionField.get(ownerField.get(journal));
            try (var statement = connection.createStatement()) {
                int pages;
                try (var rows = statement.executeQuery("PRAGMA page_count")) { rows.next(); pages = rows.getInt(1); }
                statement.execute("PRAGMA max_page_count=" + pages);
            }
            connection.commit();
            String body = "{\"entityId\":\"large\",\"revision\":1,\"payload\":{\"data\":\"" + "x".repeat(20000) + "\"}}";
            boolean full = false;
            try { journal.admit(InputMapping.translate(SOURCE, body.getBytes(StandardCharsets.UTF_8))); }
            catch (SQLException expected) { full = expected.getErrorCode() == 13; }
            require(full, "Did not observe SQLITE_FULL");
            rejects(journal::status); // SQLite auto-rollback makes this connection uncertain.
        }
        try (var recovered = Journal.open(path, CONFIG, LIMITS)) {
            require(recovered.status().records() == 0 && recovered.status().streams() == 0,
                    "Disk failure left admission evidence");
        }
    }

    private static void conflictBehindUnresolved(Path root) throws Exception {
        for (boolean held : List.of(false, true)) {
            Path path = root.resolve("conflict-behind-" + held);
            Input a = input("A", 1);
            Input b = input("B", 1);
            try (var journal = Journal.create(path, CONFIG, LIMITS)) {
                journal.admit(a); journal.resolve(a, accepted(a));
                journal.admit(b);
                if (held) journal.hold(b, "unknown", null);
                // Known duplicates remain blocked; conflicting content must also leave durable evidence.
                rejects(() -> journal.admit(a));
                rejects(() -> journal.retained(a.publication().identity(), "e".repeat(64)));
                require(journal.status().stop() != null
                        && journal.status().stop().reason().equals("conflicting-identity"),
                        "Conflict behind unresolved input was not persisted");
            }
            try (var journal = Journal.open(path, CONFIG, LIMITS)) {
                require(journal.status().stop() != null, "Conflict stop lost on reopen");
                rejects(journal::pending);
                journal.resumeIntake();
                require(journal.pending().orElseThrow().state().equals(held ? "held" : "pending"),
                        "Conflict changed the other unresolved entry");
            }
        }
    }

    private static void concurrentConflict(Path path) throws Exception {
        try (var journal = Journal.create(path, CONFIG, LIMITS);
             var workers = Executors.newFixedThreadPool(2)) {
            Input a = input("A", 1);
            Input conflict = new Input("f".repeat(64), a.publication(), a.required());
            CyclicBarrier start = new CyclicBarrier(2);
            var first = workers.submit(() -> race(journal, a, start));
            var second = workers.submit(() -> race(journal, conflict, start));
            require(first.get(5, TimeUnit.SECONDS) != second.get(5, TimeUnit.SECONDS),
                    "Expected one admission and one conflict");
            require(journal.status().records() == 1
                    && journal.status().stop().reason().equals("conflicting-identity"),
                    "Concurrent conflict lost durable stop");
        }
    }
    private static boolean race(Journal journal, Input input, CyclicBarrier start) throws Exception {
        start.await(3, TimeUnit.SECONDS);
        try { journal.admit(input); return true; }
        catch (IllegalStateException expected) { return false; }
    }
    private JournalFaultTest() {}
}
