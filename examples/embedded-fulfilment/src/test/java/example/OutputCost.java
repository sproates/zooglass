package example;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.UUID;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Manual paired observation. No timing thresholds or concurrent writers. */
public final class OutputCost {
    private static final JsonMapper JSON = new JsonMapper();

    public static void main(String[] args) throws Exception {
        var config = Files.readString(Path.of(args[0]));
        var root = Files.createDirectory(Path.of(args[1]));
        var events = new ArrayList<String>();
        events.add(Fulfilment.publication("orders", 1, "open"));
        events.add(Fulfilment.publication("payments", 1, "paid"));
        for (int i = 1; i <= 498; i++) {
            events.add(Fulfilment.publication("inventory", i, i % 2 == 0 ? "reserved" : "held"));
        }
        System.out.println("pair,recording,meanPublishUs,fileBytes,pendingBytes,reopenMs");
        for (int pair = 0; pair <= 5; pair++) {
            boolean first = pair % 2 == 0;
            var a = run(root, config, events, pair, first);
            var b = run(root, config, events, pair, !first);
            if (!a.equals(b)) throw new AssertionError("Different public snapshots");
        }
    }

    private static JsonNode run(Path root, String config, List<String> events, int pair, boolean recording)
            throws Exception {
        var file = root.resolve(pair + "-" + recording + ".sqlite");
        var storage = EmbeddedOptions.sqlite(file, 1);
        UUID feed = null;
        long writeTime;
        long bytes = 0;
        try (var runtime = recording ? EmbeddedRuntime.createWithOutput(config, storage, Fulfilment.LIMITS)
                : EmbeddedRuntime.open(config, storage)) {
            long start = System.nanoTime();
            for (var event : events) {
                var receipt = runtime.publish(event);
                if (!"committed".equals(receipt.status()) || receipt.targets().size() != 1
                        || !"accepted".equals(receipt.targets().getFirst().status())) {
                    throw new AssertionError(receipt);
                }
            }
            writeTime = System.nanoTime() - start;
            if (recording) {
                var status = runtime.output().status();
                feed = status.feedId();
                bytes = status.pendingBytes();
                if (bytes <= 0 || status.pendingRecords() != events.size()) throw new AssertionError(status);
            }
        }
        long size = Files.size(file);
        long start = System.nanoTime();
        try (var runtime = recording ? EmbeddedRuntime.reopenWithOutput(config, storage, Fulfilment.LIMITS, feed)
                : EmbeddedRuntime.open(config, storage)) {
            long recovery = System.nanoTime() - start;
            if (recording) {
                var status = runtime.output().status();
                if (status.pendingBytes() != bytes || status.acknowledged() != 0 || status.tail() != events.size()) {
                    throw new AssertionError(status);
                }
            }
            var snapshot = runtime.snapshot("dispatch", "order-42").orElseThrow();
            if (snapshot.version() != events.size()) throw new AssertionError(snapshot);
            System.out.printf(Locale.ROOT, "%d,%b,%.2f,%d,%d,%.2f%n", pair, recording,
                    writeTime / 1000.0 / events.size(), size, bytes, recovery / 1e6);
            return JSON.readTree(snapshot.json());
        }
    }
}
