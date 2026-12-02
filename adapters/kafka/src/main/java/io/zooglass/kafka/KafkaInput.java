package io.zooglass.kafka;

import io.zooglass.client.DeliveryResult;
import io.zooglass.client.Producer;
import io.zooglass.client.ProducerSettings;
import io.zooglass.kafka.journal.Journal;
import java.nio.file.Path;
import java.time.Duration;

/** A finite intake run. All checkpoint authority comes from the owned durable journal. */
public final class KafkaInput {
    public static void main(String[] args) {
        try {
            if (args.length != 4 || !java.util.Set.of("init", "run", "retry").contains(args[0]))
                throw new IllegalArgumentException("Usage: init|run|retry CONFIG JOURNAL MAX_RECORDS");
            var config = AdapterConfig.read(Path.of(args[1]));
            int count = Integer.parseInt(args[3]);
            if (count < 1 || count > 1000) throw new IllegalArgumentException("MAX_RECORDS must be 1..1000");
            String bearer = System.getenv("ZOOGLASS_OPERATOR_TOKEN");
            var settings = new ProducerSettings(config.origin(), bearer, 65536, config.receiptBytes(), 3, 5000, 30000);
            if (args[0].equals("init")) initialise(config, Path.of(args[2]));
            else run(config, Path.of(args[2]), settings, count, args[0].equals("retry"));
        } catch (Exception stopped) {
            // Third-party exceptions can include client configuration. Do not print credentials or payloads.
            System.err.println("Adapter stopped without skipping input. Inspect the journal and reconcile before retrying. Failure: " + stopped.getClass().getSimpleName());
            System.exit(1);
        }
    }

    static void initialise(AdapterConfig config, Path directory) throws Exception {
        try (var broker = new Broker(config)) {
            for (var start : config.starts().entrySet()) {
                broker.requireRetained(start.getKey(), start.getValue());
                if (broker.observed(start.getKey()) != null) throw new IllegalStateException("Group already has a checkpoint; reconcile instead of initialising");
            }
            try (var journal = Journal.create(directory, config.digest(), config.starts(), config.limits())) {
                for (var start : config.starts().entrySet()) {
                    broker.commit(start.getKey(), start.getValue());
                    confirm(journal, broker, start.getKey(), start.getValue());
                }
            }
        }
        System.out.println("Initialised declared starting positions. Earlier history is excluded.");
    }

    static void run(AdapterConfig config, Path directory, ProducerSettings settings, int maximum, boolean retry) throws Exception {
        try (var journal = Journal.open(directory, config.digest(), config.starts(), config.limits());
             var broker = new Broker(config); var producer = new Producer(settings)) {
            // Every source is reconciled before pending delivery or any new intake.
            for (var partition : config.starts().keySet()) reconcile(journal, broker, partition);
            if (retry) journal.retryHeld();
            var pending = journal.pending();
            if (pending.isPresent()) {
                if (!pending.get().state().equals("pending")) throw new IllegalStateException("Held publication requires explicit retry");
                deliver(journal, broker, producer, pending.get().input());
            }
            int completed = 0;
            long idleDeadline = System.nanoTime() + Duration.ofSeconds(5).toNanos();
            long deadline = System.nanoTime() + Duration.ofSeconds(60).toNanos();
            while (completed < maximum && System.nanoTime() - deadline < 0) {
                broker.verifyMetadata();
                var records = broker.consumer.poll(Duration.ofMillis(500));
                if (records.isEmpty()) {
                    if (System.nanoTime() - idleDeadline >= 0) break;
                    continue;
                }
                if (records.count() != 1) throw new IllegalStateException("Unexpected intake batch");
                var record = records.iterator().next();
                broker.consumer.pause(broker.consumer.assignment());
                var input = InputMapping.translate(config, record, records.nextOffsets().get(
                        new org.apache.kafka.common.TopicPartition(record.topic(), record.partition())));
                if (!journal.admit(input).state().equals("pending"))
                    throw new IllegalStateException("Unexpected retained record during fresh intake");
                deliver(journal, broker, producer, input);
                broker.consumer.resume(broker.consumer.assignment());
                completed++;
                idleDeadline = System.nanoTime() + Duration.ofSeconds(5).toNanos();
            }
            System.out.println("Completed " + completed + " new records; no empty-poll checkpoint was committed.");
        }
    }

    private static void reconcile(Journal journal, Broker broker, Journal.Partition partition) throws Exception {
        var observed = Broker.position(broker.observed(partition));
        broker.requireRetained(partition, observed);
        var resolved = journal.reconcile(partition, observed);
        broker.requireRetained(partition, resolved);
        if (resolved.offset() != observed.offset()) {
            broker.verifyMetadata();
            broker.commit(partition, resolved);
        }
        confirm(journal, broker, partition, resolved);
        seek(broker, partition, resolved);
    }

    private static void seek(Broker broker, Journal.Partition partition, Journal.Position position) {
        broker.consumer.seek(Broker.partition(partition), new org.apache.kafka.clients.consumer.OffsetAndMetadata(
                position.offset(), java.util.Optional.ofNullable(position.leaderEpoch()), ""));
    }

    private static void confirm(Journal journal, Broker broker, Journal.Partition partition, Journal.Position intended) throws Exception {
        var observed = Broker.position(broker.observed(partition));
        if (observed.offset() != intended.offset()
                || (intended.leaderEpoch() != null && !intended.leaderEpoch().equals(observed.leaderEpoch())))
            throw new IllegalStateException("Kafka checkpoint does not match resolved intent");
        journal.observe(partition, observed);
    }

    private static void deliver(Journal journal, Broker broker, Producer producer, Journal.Input input) throws Exception {
        var outcome = producer.deliver(input.publication());
        if (!(outcome instanceof DeliveryResult.Received delivered)) {
            var unresolved = (DeliveryResult.Unresolved) outcome;
            journal.hold(input, unresolved.reason().name(), unresolved.lastProcessingFailure());
            throw new IllegalStateException("Publication outcome is unresolved");
        }
        if (!delivered.receipt().durable() || !delivered.receipt().assess(input.required()).status().equals("passed")) {
            journal.hold(input, "REQUIRED_TARGET_EVIDENCE", delivered.receipt());
            throw new IllegalStateException("Required target outcome is not accepted");
        }
        journal.resolve(input, delivered.receipt());
        broker.verifyMetadata();
        broker.commit(input.partition(), input.next());
        confirm(journal, broker, input.partition(), input.next());
        seek(broker, input.partition(), input.next());
    }
}
