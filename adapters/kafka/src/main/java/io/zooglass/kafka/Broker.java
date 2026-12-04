package io.zooglass.kafka;

import io.zooglass.kafka.journal.Journal;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.concurrent.TimeUnit;
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.Uuid;
import org.apache.kafka.common.config.ConfigResource;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;

/** Fixed assignment and observed metadata, not a fence against disruptive administration. */
final class Broker implements AutoCloseable {
    static final Duration TIMEOUT = Duration.ofSeconds(5);
    final KafkaConsumer<byte[], byte[]> consumer;
    private final Admin admin;
    private final AdapterConfig config;

    Broker(AdapterConfig config) throws Exception {
        this.config = config;
        var properties = new Properties();
        properties.put("bootstrap.servers", config.bootstrap());
        properties.put("group.id", config.groupId());
        properties.put("key.deserializer", ByteArrayDeserializer.class.getName());
        properties.put("value.deserializer", ByteArrayDeserializer.class.getName());
        properties.put("enable.auto.commit", "false");
        properties.put("auto.offset.reset", "none");
        properties.put("isolation.level", "read_committed");
        properties.put("max.poll.records", "1");
        properties.put("max.partition.fetch.bytes", "65536");
        properties.put("fetch.max.bytes", "1048576");
        properties.put("receive.buffer.bytes", "65536");
        properties.put("default.api.timeout.ms", "5000");
        properties.put("request.timeout.ms", "3000");
        properties.put("allow.auto.create.topics", "false");
        Map<String, Object> security = config.brokerSecurity() == null ? Map.of() : config.brokerSecurity().properties();
        properties.putAll(security);
        var adminProperties = new java.util.HashMap<String, Object>(security);
        adminProperties.putAll(Map.of("bootstrap.servers", config.bootstrap(), "default.api.timeout.ms", "5000", "request.timeout.ms", "3000"));
        admin = Admin.create(adminProperties);
        KafkaConsumer<byte[], byte[]> opened = null;
        try {
            verifyMetadata();
            opened = new KafkaConsumer<>(properties);
            opened.assign(config.starts().keySet().stream().map(Broker::partition).toList());
            consumer = opened;
        } catch (Exception error) {
            if (opened != null) opened.close(TIMEOUT);
            admin.close(TIMEOUT);
            throw error;
        }
    }

    void verifyMetadata() throws Exception {
        if (!config.clusterId().equals(admin.describeCluster().clusterId().get(5, TimeUnit.SECONDS))) fail("Kafka cluster identity changed");
        var names = config.topics().stream().map(AdapterConfig.Topic::name).toList();
        var topics = admin.describeTopics(names).allTopicNames().get(5, TimeUnit.SECONDS);
        var resources = names.stream().map(name -> new ConfigResource(ConfigResource.Type.TOPIC, name)).toList();
        var policies = admin.describeConfigs(resources).all().get(5, TimeUnit.SECONDS);
        for (var expected : config.topics()) {
            var observed = topics.get(expected.name());
            if (!observed.topicId().equals(Uuid.fromString(expected.topicId())) || observed.partitions().size() != expected.starts().size()) fail("Topic identity or topology changed");
            var policy = policies.get(new ConfigResource(ConfigResource.Type.TOPIC, expected.name()));
            checkPolicy(policy);
        }
    }

    static void checkPolicy(org.apache.kafka.clients.admin.Config policy) {
        for (var setting : Map.of("cleanup.policy", "delete", "compression.type", "uncompressed",
                "max.message.bytes", "65536", "max.decompressed.message.bytes", "65536").entrySet()) {
            if (policy.get(setting.getKey()) == null || !setting.getValue().equals(policy.get(setting.getKey()).value())) fail("Unsupported topic policy: " + setting.getKey());
        }
    }

    OffsetAndMetadata observed(Journal.Partition source) {
        return consumer.committed(java.util.Set.of(partition(source)), TIMEOUT).get(partition(source));
    }

    void requireRetained(Journal.Partition source, Journal.Position position) {
        var topic = partition(source);
        long beginning = consumer.beginningOffsets(List.of(topic), TIMEOUT).get(topic);
        long end = consumer.endOffsets(List.of(topic), TIMEOUT).get(topic);
        checkRetained(position, beginning, end);
    }

    static void checkRetained(Journal.Position position, long beginning, long end) {
        if (beginning < 0 || end < beginning || end > AdapterConfig.MAX_OFFSET + 1)
            fail("Unsupported retained Kafka position range");
        if (position.offset() < beginning || position.offset() > end) fail("Required input position is no longer retained");
    }

    void commit(Journal.Partition partition, Journal.Position position) {
        consumer.commitSync(Map.of(partition(partition), new OffsetAndMetadata(position.offset(),
                java.util.Optional.ofNullable(position.leaderEpoch()), "")), TIMEOUT);
    }
    static TopicPartition partition(Journal.Partition source) { return new TopicPartition(source.topic(), source.partition()); }
    static Journal.Position position(OffsetAndMetadata value) {
        if (value == null) fail("Missing broker checkpoint requires reconciliation");
        return new Journal.Position(value.offset(), value.leaderEpoch().orElse(null));
    }
    private static void fail(String reason) { throw new IllegalStateException(reason); }
    @Override public void close() {
        try { consumer.close(TIMEOUT); } finally { admin.close(TIMEOUT); }
    }
}
