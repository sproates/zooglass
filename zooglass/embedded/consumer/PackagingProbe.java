package example;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import java.nio.file.Path;

/** Ordinary application consumer: no package-private access or internal runtime imports. */
public final class PackagingProbe {
    public static void main(String[] args) {
        if (args.length == 0) {
            exercise("memory", EmbeddedOptions.memory(8), "applied");
        } else {
            exercise("sqlite", EmbeddedOptions.sqlite(Path.of(args[0]), 8), args[1]);
        }
        System.out.println("Isolated Java consumer passed");
    }

    private static void exercise(String storage, EmbeddedOptions options, String expected) {
        String configuration = """
                {"contractVersion":2,"storage":"%s","maxStreams":10,
                 "identityWindow":10,"maxHistoryEntries":10,
                 "sources":[{"id":"orders","epoch":"run"}],
                 "views":[{"id":"summary","fields":{"order":{
                   "sourceId":"orders","type":"created","mode":"latestBySequence"}}}]}
                """.formatted(storage);
        try (var runtime = EmbeddedRuntime.open(configuration, options)) {
            var receipt = runtime.publish("""
                    {"sourceId":"orders","epoch":"run","sourceEntityId":"order-1",
                     "publicationSequence":1,"type":"created","payload":{"amount":42}}
                    """);
            if (!expected.equals(receipt.status())) throw new AssertionError(receipt);
            var snapshot = runtime.snapshot("summary", "order-1").orElseThrow();
            if (snapshot.version() != 1 || !snapshot.json().contains("\"amount\":42")) {
                throw new AssertionError("Unexpected projected snapshot: " + snapshot.json());
            }
            if (!runtime.snapshot("unknown", "order-1").isEmpty()) {
                throw new AssertionError("Unknown view must have no snapshot");
            }
        }
    }
}
