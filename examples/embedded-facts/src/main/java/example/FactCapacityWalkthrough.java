package example;

import static example.FactChecks.*;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.PublicationReceipt;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;

/** A separate one-fact profile keeps capacity evidence distinct from the revision walkthrough. */
final class FactCapacityWalkthrough {
    private static final String FINAL_GOAL = "[{\"birthSequence\":3,\"revision\":1,\"payload\":{\"points\":2}}]";

    private FactCapacityWalkthrough() {}

    static void run(Path directory, Path database, String mode) throws Exception {
        String storage = mode.equals("memory") ? "memory" : "sqlite";
        var publications = inputs(directory.resolve("capacity-publications.json"), 3);
        var controls = inputs(directory.resolve("capacity-controls.json"), 2);
        var options = storage.equals("sqlite") ? EmbeddedOptions.sqlite(database, 1) : EmbeddedOptions.memory(1);
        try (var runtime = EmbeddedRuntime.open(configuration(directory.resolve("capacity-configuration.json"), storage), options)) {
            if (mode.equals("reopen")) {
                recovered(runtime); // Inspect before retry, including the independently retained floors.
                try (var subscription = runtime.subscribe("corrected", "game")) {
                    subscription.next(Duration.ZERO).orElseThrow();
                    var accepted = publication(storage, 3, 5, false);
                    equal(runtime.publish(publications.get(2)), new PublicationReceipt("duplicate", "alreadyCommitted",
                            accepted.stream(), 3L, 5L, List.of(), accepted.targets()), "Capacity retry");
                    equal(runtime.retireFacts(controls.get(0)), retirement("unchanged", null, "corrected",
                            3, 5, false, false), "Capacity retirement retry");
                    check(subscription.next(Duration.ZERO).isEmpty(), "Capacity retry changed state");
                    recovered(runtime);
                }
                return;
            }
            equal(runtime.publish(publications.get(0)), publication(storage, 1, 1, false), "Capacity create");
            equal(runtime.publish(publications.get(1)), publication(storage, 2, 2, true), "Capacity withdrawal");
            state(runtime, "corrected", "[]", "0", 1, 0, 1);
            rejectAtCapacity(runtime, publications.get(2), 2);
            String committed = storage.equals("sqlite") ? "committed" : "applied";
            equal(runtime.retireFacts(controls.get(0)), retirement(committed, null, "corrected", 3, 3, false, true),
                    "Retire corrected tombstone");
            state(runtime, "corrected", "[]", "0", 0, 0, 3);
            rejectAtCapacity(runtime, publications.get(2), 3); // Original still owns its retained birth.
            equal(runtime.retireFacts(controls.get(1)), retirement(committed, null, "original", 3, 4, false, true),
                    "Retire original fact");
            equal(runtime.publish(publications.get(2)), publication(storage, 3, 5, false),
                    "Rejected create can be retried unchanged after capacity is reclaimed");
            recovered(runtime);
            System.out.println("Capacity: withdrawal kept its slot; retiring both views allowed the same rejected create");
        }
    }

    private static void rejectAtCapacity(EmbeddedRuntime runtime, String publication, long version) {
        var original = snapshot(runtime, "original");
        var corrected = snapshot(runtime, "corrected");
        var rejected = runtime.publish(publication);
        check(rejected.status().equals("rejected") && rejected.reason().equals("factLimit")
                && rejected.version() == version && rejected.changedViews().isEmpty(), "Expected atomic factLimit rejection");
        equal(snapshot(runtime, "original"), original, "Capacity failure changed original state");
        equal(snapshot(runtime, "corrected"), corrected, "Capacity failure changed corrected state");
    }

    private static void recovered(EmbeddedRuntime runtime) {
        for (String view : VIEWS) {
            state(runtime, view, FINAL_GOAL, "2", 1, 1, 3);
            check(snapshot(runtime, view).path("version").longValue() == 5, "Capacity view version");
        }
    }
}
