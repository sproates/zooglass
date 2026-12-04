package io.zooglass.kafka.journal;

import io.zooglass.adapter.storage.JournalDatabase;
import io.zooglass.client.PreparedPublication;
import io.zooglass.client.Receipt;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.TimeUnit;
import org.sqlite.Function;

import static io.zooglass.kafka.journal.Journal.*;

/** Kills a separate JVM while the real admission transaction has uncommitted effects. */
public final class AdmissionCrashTest {
    private static final String CONFIG = "d".repeat(64);
    private static final Partition PARTITION = new Partition("orders", 0);
    private static final Position START = new Position(0, null);
    private static final Map<Partition, Position> STARTS = Map.of(PARTITION, START);
    private static final Limits LIMITS = new Limits(1, 65536, 2048, 1);
    // Schema metadata (128) plus one six-byte topic and its partition metadata (32).
    private static final long BASE_BYTES = 166;
    private static final String WITNESS = "uncommitted: entries=1 bindings=1 charged=true";

    static void verify(Path directory) throws Exception {
        try (var journal = Journal.create(directory, CONFIG, STARTS, LIMITS)) {
            journal.observe(PARTITION, START);
        }
        Path witness = directory.resolve("admission-witness.txt");
        Path output = directory.resolve("child-output.txt");
        var child = new ProcessBuilder(Path.of(System.getProperty("java.home"), "bin", "java").toString(),
                "--enable-native-access=ALL-UNNAMED", "-cp", System.getProperty("java.class.path"),
                AdmissionCrashTest.class.getName(), directory.toString(), witness.toString())
                .redirectErrorStream(true).redirectOutput(output.toFile()).start();
        try {
            awaitWitness(child, witness, output);
            // A separate connection still sees the committed pre-admission snapshot.
            // The callback witness sees the in-flight writes; neither substitutes for the other.
            requireEmptyCommittedState(directory);
            if (!child.isAlive()) throw new AssertionError("Child left the transaction before process death");
            child.destroyForcibly();
            if (!child.waitFor(10, TimeUnit.SECONDS)) throw new AssertionError("Admission child did not stop");
            if (child.exitValue() == 0) throw new AssertionError("Admission child unexpectedly exited successfully");
        } finally {
            if (child.isAlive()) {
                child.destroyForcibly();
                if (!child.waitFor(10, TimeUnit.SECONDS)) throw new AssertionError("Admission child cleanup timed out");
            }
        }
        requireEmptyCommittedState(directory);
        var original = input();
        try (var journal = Journal.open(directory, CONFIG, STARTS, LIMITS)) {
            equal(true, journal.pending().isEmpty());
            equal(START, journal.reconcile(PARTITION, START));
            equal("pending", journal.admit(original).state());
            equal(original.publication().text(), journal.pending().orElseThrow().input().publication().text());
        }
        // The exact same admission now commits normally; the connection-local trigger did not survive.
        try (var journal = Journal.open(directory, CONFIG, STARTS, LIMITS)) {
            equal("pending", journal.admit(original).state());
            equal(original.publication().text(), journal.pending().orElseThrow().input().publication().text());
        }
        System.out.println("Kafka admission process-death boundary passed");
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 2) throw new IllegalArgumentException("Expected journal and witness paths");
        Path directory = Path.of(args[0]), witness = Path.of(args[1]);
        try (var db = JournalDatabase.acquire(directory, false); var journal = new Journal(db, LIMITS)) {
            Connection connection = ownedConnection(db);
            Function.create(connection, "admission_boundary", new Function() {
                @Override protected void xFunc() throws SQLException {
                    if (connection.getAutoCommit() || args() != 3 || value_long(0) != 1
                            || value_long(1) != 1 || value_long(2) <= BASE_BYTES)
                        throw new SQLException("Admission witness did not observe all uncommitted effects");
                    try {
                        Files.writeString(witness, WITNESS, StandardOpenOption.CREATE_NEW);
                        // Keep this SQLite statement and its enclosing admission transaction unfinished.
                        // Only the parent process may end this interval, by killing the JVM.
                        System.in.read();
                    } catch (java.io.IOException failure) {
                        throw new SQLException("Admission witness failed", failure);
                    }
                    throw new SQLException("Parent released the transaction instead of killing the process");
                }
            }, 3);
            db.transaction(() -> {
                db.update("""
                        CREATE TEMP TRIGGER stop_before_admission_commit
                        AFTER UPDATE OF used_bytes ON identity
                        BEGIN
                            SELECT admission_boundary((SELECT count(*) FROM entries),
                                (SELECT count(*) FROM bindings), NEW.used_bytes);
                        END
                        """);
                return null;
            });
            journal.admit(input());
            throw new AssertionError("Admission returned without reaching the pre-commit witness");
        }
    }

    private static Connection ownedConnection(JournalDatabase database) throws Exception {
        // Test-only access registers a connection-local SQL fault without adding a production hook.
        var field = JournalDatabase.class.getDeclaredField("connection");
        field.setAccessible(true);
        return (Connection) field.get(database);
    }

    private static void awaitWitness(Process child, Path witness, Path output) throws Exception {
        long deadline = System.nanoTime() + Duration.ofSeconds(10).toNanos();
        while (System.nanoTime() < deadline) {
            if (Files.exists(witness) && Files.readString(witness).equals(WITNESS)) return;
            if (!child.isAlive()) throw new AssertionError("Admission child exited before witness: " + Files.readString(output));
            Thread.sleep(10);
        }
        throw new AssertionError("Admission boundary was not observed before deadline");
    }

    private static void requireEmptyCommittedState(Path directory) throws Exception {
        String uri = directory.resolve("journal.sqlite").toUri().toASCIIString();
        try (var connection = DriverManager.getConnection("jdbc:sqlite:" + uri + "?mode=ro");
             var statement = connection.createStatement();
             var row = statement.executeQuery("""
                     SELECT (SELECT count(*) FROM entries), (SELECT count(*) FROM bindings),
                         (SELECT used_bytes FROM identity), (SELECT observed_offset FROM partitions)
                     """)) {
            if (!row.next()) throw new AssertionError("Missing committed-state observation");
            equal(0L, row.getLong(1));
            equal(0L, row.getLong(2));
            equal(BASE_BYTES, row.getLong(3));
            equal(0L, row.getLong(4));
        }
    }

    private static Input input() {
        var publication = PreparedPublication.prepare("""
                {"sourceId":"feed","epoch":"run","sourceEntityId":"item","publicationSequence":1,
                 "type":"reading","payload":{"amount":7}}
                """);
        return new Input(PARTITION, 0, new Position(1, 0), "e".repeat(64), publication,
                List.of(new Receipt.RequiredTarget("view", "item", "value")));
    }

    private static void equal(Object expected, Object actual) {
        if (!Objects.equals(expected, actual)) throw new AssertionError("Expected " + expected + ", got " + actual);
    }
}
