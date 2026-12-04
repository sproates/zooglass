import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.ConsumerRecords;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.Uuid;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;
import org.apache.kafka.common.serialization.ByteArraySerializer;

/** Finite real-broker API probe, not a ZooGlass adapter or durability qualification. */
public final class ClientProbe {
    private static final Duration API_TIMEOUT = Duration.ofSeconds(5);
    private static final long MAX_SEQUENCE = 9_007_199_254_740_991L;
    private static final List<String> CHECKS = new ArrayList<>();

    public static void main(String[] args) throws Exception {
        if (args.length != 1) throw new IllegalArgumentException("Expected bootstrap host:port");
        String bootstrap = args[0];
        String prefix = "zg-probe-" + UUID.randomUUID();
        List<String> topics = List.of(prefix + "-input", prefix + "-identity", prefix + "-large");
        try (Admin admin = Admin.create(Map.of("bootstrap.servers", bootstrap,
                "default.api.timeout.ms", "5000", "request.timeout.ms", "3000"))) {
            String cluster = admin.describeCluster().clusterId().get(5, TimeUnit.SECONDS);
            require(cluster != null && !cluster.isBlank(), "cluster identity missing");
            admin.createTopics(topics.stream().map(name -> new NewTopic(name, 1, (short) 1)
                    .configs(Map.of("cleanup.policy", "delete", "max.decompressed.message.bytes", "131072"))).toList())
                    .all().get(5, TimeUnit.SECONDS);
            try {
                checkTopicIdentity(admin, topics.get(1));
                populateTransactions(bootstrap, topics.get(0), prefix);
                checkReplayAndPositions(bootstrap, topics.get(0), prefix);
                checkExactCheckpoint(bootstrap, topics.get(0), prefix);
                checkOversizedBatch(bootstrap, topics.get(2), prefix);
                checkUnavailableBroker();
                System.out.println("{\"status\":\"passed\",\"client\":\"4.2.2\",\"checks\":\""
                        + String.join(",", CHECKS) + "\"}");
            } finally {
                admin.deleteTopics(topics).all().get(5, TimeUnit.SECONDS);
            }
        }
    }

    private static void checkTopicIdentity(Admin admin, String topic) throws Exception {
        Uuid before = topicId(admin, topic);
        require(!Uuid.ZERO_UUID.equals(before), "zero topic identity");
        admin.deleteTopics(List.of(topic)).all().get(5, TimeUnit.SECONDS);
        // Wait for observed deletion, not a fixed sleep, before recreating the same name.
        long end = System.nanoTime() + Duration.ofSeconds(5).toNanos();
        while (admin.listTopics().names().get(5, TimeUnit.SECONDS).contains(topic)) {
            require(System.nanoTime() < end, "topic deletion not observed");
        }
        admin.createTopics(List.of(new NewTopic(topic, 1, (short) 1)))
                .all().get(5, TimeUnit.SECONDS);
        require(!before.equals(topicId(admin, topic)), "recreation reused topic identity");
        CHECKS.add("topic-incarnation");
    }

    private static Uuid topicId(Admin admin, String topic) throws Exception {
        return admin.describeTopics(List.of(topic)).allTopicNames()
                .get(5, TimeUnit.SECONDS).get(topic).topicId();
    }

    private static Properties producerProperties(String bootstrap) {
        Properties properties = new Properties();
        properties.put("bootstrap.servers", bootstrap);
        properties.put("key.serializer", ByteArraySerializer.class.getName());
        properties.put("value.serializer", ByteArraySerializer.class.getName());
        properties.put("acks", "all");
        properties.put("max.block.ms", "5000");
        properties.put("delivery.timeout.ms", "6000");
        properties.put("request.timeout.ms", "3000");
        properties.put("linger.ms", "0");
        properties.put("compression.type", "none");
        return properties;
    }

    private static void populateTransactions(String bootstrap, String topic, String prefix)
            throws Exception {
        Properties properties = producerProperties(bootstrap);
        properties.put("transactional.id", prefix + "-producer");
        try (KafkaProducer<byte[], byte[]> producer = new KafkaProducer<>(properties)) {
            producer.initTransactions();
            producer.beginTransaction();
            require(producer.send(record(topic, 11)).get(5, TimeUnit.SECONDS).offset() == 0,
                    "first fixture offset");
            producer.commitTransaction();
            producer.beginTransaction();
            require(producer.send(record(topic, 22)).get(5, TimeUnit.SECONDS).offset() == 2,
                    "aborted fixture offset");
            producer.abortTransaction();
            producer.beginTransaction();
            require(producer.send(record(topic, 33)).get(5, TimeUnit.SECONDS).offset() == 4,
                    "second committed fixture offset");
            producer.commitTransaction();
        }
    }

    private static ProducerRecord<byte[], byte[]> record(String topic, int value) {
        return new ProducerRecord<>(topic, 0, new byte[] {1}, new byte[] {(byte) value});
    }

    private static KafkaConsumer<byte[], byte[]> consumer(String bootstrap, String group) {
        Properties properties = new Properties();
        properties.put(ConsumerConfig.BOOTSTRAP_SERVERS_CONFIG, bootstrap);
        properties.put(ConsumerConfig.GROUP_ID_CONFIG, group);
        properties.put(ConsumerConfig.ENABLE_AUTO_COMMIT_CONFIG, "false");
        properties.put(ConsumerConfig.AUTO_OFFSET_RESET_CONFIG, "none");
        properties.put(ConsumerConfig.ISOLATION_LEVEL_CONFIG, "read_committed");
        properties.put(ConsumerConfig.MAX_POLL_RECORDS_CONFIG, "1");
        properties.put(ConsumerConfig.FETCH_MAX_BYTES_CONFIG, "4096");
        properties.put(ConsumerConfig.MAX_PARTITION_FETCH_BYTES_CONFIG, "4096");
        properties.put(ConsumerConfig.DEFAULT_API_TIMEOUT_MS_CONFIG, "2000");
        properties.put(ConsumerConfig.REQUEST_TIMEOUT_MS_CONFIG, "1000");
        return new KafkaConsumer<>(properties, new ByteArrayDeserializer(), new ByteArrayDeserializer());
    }

    private static ConsumerRecords<byte[], byte[]> pollOne(KafkaConsumer<byte[], byte[]> consumer) {
        long end = System.nanoTime() + Duration.ofSeconds(8).toNanos();
        while (System.nanoTime() < end) {
            ConsumerRecords<byte[], byte[]> records = consumer.poll(Duration.ofMillis(200));
            if (!records.isEmpty()) {
                require(records.count() == 1, "application poll record bound");
                return records;
            }
        }
        throw new AssertionError("No record before qualification deadline");
    }

    private static void checkReplayAndPositions(String bootstrap, String topic, String prefix) {
        TopicPartition partition = new TopicPartition(topic, 0);
        String group = prefix + "-recovery";
        try (KafkaConsumer<byte[], byte[]> consumer = consumer(bootstrap, group)) {
            consumer.assign(List.of(partition));
            consumer.seek(partition, 0);
            require(pollOne(consumer).iterator().next().offset() == 0, "initial record");
            require(consumer.committed(java.util.Set.of(partition)).get(partition) == null,
                    "fetch automatically committed");
        }
        try (KafkaConsumer<byte[], byte[]> consumer = consumer(bootstrap, group)) {
            consumer.assign(List.of(partition));
            consumer.seek(partition, 0);
            ConsumerRecords<byte[], byte[]> records = pollOne(consumer);
            require(records.iterator().next().value()[0] == 11, "uncommitted work not replayed");
            OffsetAndMetadata next = records.nextOffsets().get(partition);
            require(next != null && next.offset() > 0 && next.offset() <= 4,
                    "next position crossed unresolved visible record");
            require(next.leaderEpoch().isPresent(), "leader epoch missing");
            consumer.commitSync(Map.of(partition, next), API_TIMEOUT);
            OffsetAndMetadata committed = consumer.committed(java.util.Set.of(partition)).get(partition);
            require(committed.offset() == next.offset(), "commit readback differs");
            require(committed.leaderEpoch().equals(next.leaderEpoch()), "committed leader epoch differs");
        }
        try (KafkaConsumer<byte[], byte[]> consumer = consumer(bootstrap, group)) {
            consumer.assign(List.of(partition));
            consumer.pause(List.of(partition));
            require(consumer.poll(Duration.ofMillis(200)).isEmpty(), "pause returned pending work");
            consumer.resume(List.of(partition));
            ConsumerRecords<byte[], byte[]> records = pollOne(consumer);
            ConsumerRecord<byte[], byte[]> record = records.iterator().next();
            require(record.offset() == 4 && record.value()[0] == 33, "restart or aborted gap failed");
        }
        CHECKS.add("manual-assign-replay-next-position-aborted-gap-pause");
    }

    private static void checkExactCheckpoint(String bootstrap, String topic, String prefix) {
        TopicPartition partition = new TopicPartition(topic, 0);
        try (KafkaConsumer<byte[], byte[]> consumer = consumer(bootstrap, prefix + "-precision")) {
            consumer.assign(List.of(partition));
            for (long value : new long[] {2_147_483_649L, MAX_SEQUENCE}) {
                consumer.commitSync(Map.of(partition, new OffsetAndMetadata(value)), API_TIMEOUT);
                require(consumer.committed(java.util.Set.of(partition)).get(partition).offset() == value,
                        "large checkpoint lost precision");
            }
        }
        // These are checkpoint round trips, not claims of consuming a huge populated log.
        CHECKS.add("large-checkpoint-roundtrip");
    }

    private static void checkOversizedBatch(String bootstrap, String topic, String prefix)
            throws Exception {
        try (KafkaProducer<byte[], byte[]> producer = new KafkaProducer<>(producerProperties(bootstrap))) {
            producer.send(new ProducerRecord<>(topic, 0, new byte[] {1}, new byte[65_536]))
                    .get(5, TimeUnit.SECONDS);
        }
        TopicPartition partition = new TopicPartition(topic, 0);
        try (KafkaConsumer<byte[], byte[]> consumer = consumer(bootstrap, prefix + "-large")) {
            consumer.assign(List.of(partition));
            consumer.seek(partition, 0);
            ConsumerRecord<byte[], byte[]> record = pollOne(consumer).iterator().next();
            require(record.value().length == 65_536, "oversized first batch not observed");
            require(consumer.committed(java.util.Set.of(partition)).get(partition) == null,
                    "oversized record advanced checkpoint");
        }
        CHECKS.add("fetch-byte-limit-negative-control");
    }

    private static void checkUnavailableBroker() {
        long start = System.nanoTime();
        try (KafkaConsumer<byte[], byte[]> consumer = consumer("127.0.0.1:1", "unavailable-probe")) {
            try {
                consumer.partitionsFor("absent", Duration.ofSeconds(2));
                throw new AssertionError("Unavailable broker succeeded");
            } catch (org.apache.kafka.common.errors.TimeoutException expected) {
                require(Duration.ofNanos(System.nanoTime() - start).toSeconds() < 8,
                        "unavailable operation exceeded deadline");
            }
        }
        CHECKS.add("bounded-unavailable-operation");
    }

    private static void require(boolean value, String message) {
        if (!value) throw new AssertionError(message);
    }
}
