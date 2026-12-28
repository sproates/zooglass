package example;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedOutput;
import io.zooglass.embedded.EmbeddedRuntime;
import java.nio.file.Path;
import java.time.Duration;

/** Ordinary application consumer: no package-private access or internal runtime imports. */
public final class PackagingProbe {
    public static void main(String[] args) throws InterruptedException {
        if (args.length == 0) {
            exercise("memory", EmbeddedOptions.memory(8), "applied");
        } else {
            exercise("sqlite", EmbeddedOptions.sqlite(Path.of(args[0]), 8), args[1]);
            if (args[1].equals("committed")) exerciseOutput(Path.of(args[0]).resolveSibling("output.sqlite"));
        }
        System.out.println("Isolated Java consumer passed");
    }

    private static String configuration(String storage) {
        return """
                {"contractVersion":2,"storage":"%s","maxStreams":10,
                 "identityWindow":10,"maxHistoryEntries":10,
                 "sources":[{"id":"orders","epoch":"run"}],
                 "views":[{"id":"summary","fields":{"order":{
                   "sourceId":"orders","type":"created","mode":"latestBySequence"}}}]}
                """.formatted(storage);
    }

    private static void exerciseOutput(Path database) {
        var options = EmbeddedOptions.sqlite(database, 1);
        var output = new EmbeddedOutput.Options("worker", 1, 4096, 4096);
        EmbeddedOutput.Change first;
        try (var runtime = EmbeddedRuntime.createWithOutput(configuration("sqlite"), options, output)) {
            runtime.publish("""
                    {"sourceId":"orders","epoch":"run","sourceEntityId":"order-1",
                     "publicationSequence":1,"type":"created","payload":{"amount":42}}
                    """);
            first = runtime.output().peek().orElseThrow();
        }
        try (var runtime = EmbeddedRuntime.reopenWithOutput(configuration("sqlite"), options, output, first.feedId())) {
            var feed = runtime.output();
            if (!first.equals(feed.peek().orElseThrow())) throw new AssertionError("Output changed on recovery");
            feed.acknowledge(first.feedId(), first.offset());
            if (feed.status().acknowledged() != 1 || feed.peek().isPresent()) {
                throw new AssertionError("Output was not acknowledged");
            }
        }
    }

    private static void exercise(String storage, EmbeddedOptions options, String expected) throws InterruptedException {
        try (var runtime = EmbeddedRuntime.open(configuration(storage), options);
             var subscription = runtime.subscribe("summary", "order-1")) {
            var baseline = subscription.next(Duration.ZERO).orElseThrow();
            long expectedBaseline = expected.equals("duplicate") ? 1 : 0;
            if (baseline.version() != expectedBaseline) throw new AssertionError("Unexpected baseline");
            var receipt = runtime.publish("""
                    {"sourceId":"orders","epoch":"run","sourceEntityId":"order-1",
                     "publicationSequence":1,"type":"created","payload":{"amount":42}}
                    """);
            if (!expected.equals(receipt.status())) throw new AssertionError(receipt);
            var snapshot = runtime.snapshot("summary", "order-1").orElseThrow();
            if (snapshot.version() != 1 || !snapshot.json().contains("\"amount\":42")) {
                throw new AssertionError("Unexpected projected snapshot: " + snapshot.json());
            }
            var update = subscription.next(Duration.ZERO);
            if (expected.equals("duplicate")) {
                if (update.isPresent()) throw new AssertionError("Duplicate produced an update");
            } else if (!update.orElseThrow().equals(snapshot)) {
                throw new AssertionError("Subscription differs from public read");
            }
            if (!runtime.snapshot("unknown", "order-1").isEmpty()) {
                throw new AssertionError("Unknown view must have no snapshot");
            }
        }
    }
}
