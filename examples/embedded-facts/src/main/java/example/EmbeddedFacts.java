package example;

import static example.FactChecks.*;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.PublicationReceipt;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;

/** One ordinary application; memory demonstration or separate SQLite creation/recovery processes. */
public final class EmbeddedFacts {
    private static final String ORIGINAL = """
            [{"birthSequence":1,"revision":1,"payload":{"points":0.1}},
             {"birthSequence":2,"revision":1,"payload":{"points":0.2}}]
            """;
    private static final String SECOND = "[{\"birthSequence\":2,\"revision\":1,\"payload\":{\"points\":0.2}}]";

    public static void main(String[] args) throws Exception {
        if (args.length != 5 || !List.of("memory", "create", "reopen").contains(args[4])) {
            throw new IllegalArgumentException(
                    "Expected configuration.json publications.json controls.json DATABASE memory|create|reopen");
        }
        String mode = args[4];
        String storage = mode.equals("memory") ? "memory" : "sqlite";
        Path configPath = Path.of(args[0]);
        String document = configuration(configPath, storage);
        var publications = inputs(Path.of(args[1]), 5);
        var controls = inputs(Path.of(args[2]), 2);
        Path database = Path.of(args[3]);
        Path capacityDatabase = Path.of(args[3] + ".capacity");
        if (mode.equals("create")) {
            Files.createFile(database);
            try {
                Files.createFile(capacityDatabase);
            } catch (java.io.IOException | RuntimeException failure) {
                // Only the main path was created by this invocation. Preserve the conflicting file.
                try { Files.delete(database); }
                catch (java.io.IOException cleanup) { failure.addSuppressed(cleanup); }
                throw failure;
            }
        } else if (mode.equals("reopen")) {
            database = database.toRealPath();
            capacityDatabase = capacityDatabase.toRealPath();
            check(Files.isRegularFile(database) && Files.isRegularFile(capacityDatabase),
                    "Expected existing SQLite files");
        }
        var options = storage.equals("sqlite") ? EmbeddedOptions.sqlite(database, 2) : EmbeddedOptions.memory(2);
        try (var runtime = EmbeddedRuntime.open(document, options)) {
            if (mode.equals("reopen")) reopen(runtime, publications, controls);
            else create(runtime, storage, publications, controls);
        }
        FactCapacityWalkthrough.run(configPath.toAbsolutePath().getParent(), capacityDatabase, mode);
        System.out.println("Embedded facts " + mode + " passed");
    }

    private static void create(EmbeddedRuntime runtime, String storage,
            List<String> publications, List<String> controls) {
        equal(runtime.publish(publications.get(0)), publication(storage, 1, 1, false), "First create");
        equal(runtime.publish(publications.get(1)), publication(storage, 2, 2, false), "Second create");
        state(runtime, "original", ORIGINAL, "0.3", 2, 2, 1);
        state(runtime, "corrected", ORIGINAL, "0.3", 2, 2, 1);
        equal(runtime.publish(publications.get(2)), publication(storage, 3, 3, true), "Correction targets");
        state(runtime, "corrected", """
                [{"birthSequence":1,"revision":2,"payload":{"points":0.125}},
                 {"birthSequence":2,"revision":1,"payload":{"points":0.2}}]
                """, "0.325", 2, 2, 1);
        state(runtime, "original", ORIGINAL, "0.3", 2, 2, 1);
        System.out.println("Correction: latest-revision total 0.325; first-fact total remains 0.3");

        equal(runtime.publish(publications.get(3)), publication(storage, 4, 4, true), "Withdrawal targets");
        state(runtime, "corrected", SECOND, "0.2", 2, 1, 1);
        equal(runtime.publish(publications.get(4)), publication(storage, 5, 5, true), "Restore targets");
        state(runtime, "corrected", """
                [{"birthSequence":1,"revision":4,"payload":{"points":0.3}},
                 {"birthSequence":2,"revision":1,"payload":{"points":0.2}}]
                """, "0.5", 2, 2, 1);
        System.out.println("Withdrawal retained a tombstone; revision 4 restored the fact and total 0.5");

        equal(runtime.retireFacts(controls.get(0)), retirement(storage.equals("sqlite") ? "committed" : "applied",
                null, "corrected", 2, 6, false, true), "Retirement across goals and score");
        verifyRecovered(runtime);
        retries(runtime, storage, publications, controls);
        System.out.println("Retired birth 1 from corrected goals and score together; original view keeps its own facts");
    }

    private static void reopen(EmbeddedRuntime runtime, List<String> publications, List<String> controls)
            throws InterruptedException {
        verifyRecovered(runtime); // Must precede every retry that could recreate state.
        var corrected = snapshot(runtime, "corrected");
        var original = snapshot(runtime, "original");
        try (var subscription = runtime.subscribe("corrected", "game")) {
            equal(JSON.readTree(subscription.next(Duration.ZERO).orElseThrow().json()), corrected,
                    "Recovered baseline");
            retries(runtime, "sqlite", publications, controls);
            check(subscription.next(Duration.ZERO).isEmpty(), "Retries changed the recovered subscription");
            equal(snapshot(runtime, "corrected"), corrected, "Retry resurrected retired facts");
            equal(snapshot(runtime, "original"), original, "Retry changed first-fact state");
        }
        System.out.println("Recovered state before retries: corrected total 0.2, original total 0.3");
    }

    private static void retries(EmbeddedRuntime runtime, String storage,
            List<String> publications, List<String> controls) {
        var original = publication(storage, 1, 1, false);
        equal(runtime.publish(publications.get(0)), new PublicationReceipt("duplicate",
                storage.equals("sqlite") ? "alreadyCommitted" : "alreadyApplied", original.stream(),
                1L, 1L, List.of(), original.targets()), "Retained original receipt after retirement");
        equal(runtime.retireFacts(controls.get(0)), retirement("unchanged", null, "corrected", 2, 6,
                false, false), "Equal floor uses current version, not historical receipt");
        equal(runtime.retireFacts(controls.get(1)), retirement("rejected", "backwardsFactFloor", "corrected",
                1, 6, true, false), "Backwards floor");
        verifyRecovered(runtime);
    }

    private static void verifyRecovered(EmbeddedRuntime runtime) {
        state(runtime, "corrected", SECOND, "0.2", 1, 1, 2);
        state(runtime, "original", ORIGINAL, "0.3", 2, 2, 1);
        check(snapshot(runtime, "corrected").path("version").longValue() == 6, "Corrected version");
        check(snapshot(runtime, "original").path("version").longValue() == 2, "First-fact version");
    }
}
