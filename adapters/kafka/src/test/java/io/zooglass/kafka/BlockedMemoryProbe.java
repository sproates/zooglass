package io.zooglass.kafka;

import io.zooglass.client.ProducerSettings;
import io.zooglass.kafka.journal.Journal;
import java.lang.management.ManagementFactory;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.Map;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;

/** Test-only process: runs the real driver, or deliberately retains the same broker backlog. */
public final class BlockedMemoryProbe {
    public static void main(String[] args) throws Exception {
        var config = AdapterConfig.read(Path.of(args[1]));
        var directory = Path.of(args[2]);
        if (args[0].equals("retain-backlog")) {
            // Negative control: bypass receipt gating and keep every decoded value alive.
            // ExitOnOutOfMemoryError makes the expected heap failure externally observable.
            try (var broker = new Broker(config)) {
                for (var entry : config.starts().entrySet())
                    broker.consumer.seek(Broker.partition(entry.getKey()), entry.getValue().offset());
                var retained = new ArrayList<byte[]>();
                long deadline = System.nanoTime() + Duration.ofSeconds(30).toNanos();
                while (System.nanoTime() < deadline) {
                    for (var record : broker.consumer.poll(Duration.ofMillis(500))) {
                        retained.add(record.value());
                        if (retained.size() == 256) System.out.println("Retained 256 records / 8388608 value bytes");
                    }
                    if (retained.size() >= 6144) throw new AssertionError("Backlog unexpectedly fits in heap");
                }
                throw new AssertionError("Negative control did not exhaust the heap: " + retained.size());
            }
        }
        if (!args[0].equals("blocked")) throw new IllegalArgumentException("Unknown probe mode");
        var memory = ManagementFactory.getMemoryMXBean();
        var peak = new AtomicLong();
        long started = System.nanoTime();
        try (var sampler = Executors.newSingleThreadScheduledExecutor()) {
            sampler.scheduleAtFixedRate(() -> peak.accumulateAndGet(memory.getHeapMemoryUsage().getUsed(), Math::max),
                    0, 20, TimeUnit.MILLISECONDS);
            var settings = new ProducerSettings(config.origin(), System.getenv("ZOOGLASS_OPERATOR_TOKEN"),
                    65536, config.receiptBytes(), 3, 5000, 30000);
            try {
                KafkaInput.run(config, directory, settings, 1000, false);
                throw new AssertionError("Missing receipt unexpectedly succeeded");
            } catch (IllegalStateException expected) {
                if (!"Publication outcome is unresolved".equals(expected.getMessage())) throw expected;
            } finally {
                sampler.shutdown();
            }
        }
        // Reopening after run returns proves its journal ownership and resources were released.
        try (var journal = Journal.open(directory, config.digest(), config.starts(), config.limits())) {
            if (!journal.pending().orElseThrow().state().equals("held")) throw new AssertionError("Missing durable hold");
        }
        System.out.println(AdapterConfig.JSON.writeValueAsString(Map.of("sampledPeakHeapBytes", peak.get(),
                "maximumHeapBytes", memory.getHeapMemoryUsage().getMax(),
                "elapsedMs", TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started))));
    }
}
