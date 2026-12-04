package io.zooglass.kafka;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.ByteArraySerializer;

/** Full-inventory traffic and independent broker observations for the memory proof. */
public final class BacklogFixture {
    private static final int PARTITIONS = 4;
    private static final int RECORDS = 512;
    private static final int VALUE_BYTES = 32768;

    public static void main(String[] args) throws Exception {
        String bootstrap = args[0], command = args[1], prefix = args[2], group = args[3];
        var names = List.of(prefix + "-0", prefix + "-1", prefix + "-2");
        try (var admin = Admin.create(Map.of("bootstrap.servers", bootstrap,
                "default.api.timeout.ms", "10000", "request.timeout.ms", "5000"))) {
            if (command.equals("create")) {
                admin.createTopics(names.stream().map(name -> new NewTopic(name, PARTITIONS, (short) 1)
                        .configs(Map.of("cleanup.policy", "delete", "compression.type", "uncompressed",
                                "max.message.bytes", "65536", "max.decompressed.message.bytes", "65536"))).toList()).all().get(10, TimeUnit.SECONDS);
                var topics = admin.describeTopics(names).allTopicNames().get(10, TimeUnit.SECONDS);
                System.out.println(AdapterConfig.JSON.writeValueAsString(Map.of(
                        "cluster", admin.describeCluster().clusterId().get(10, TimeUnit.SECONDS),
                        "topics", names.stream().map(name -> Map.of("name", name,
                                "topicId", topics.get(name).topicId().toString())).toList())));
            } else if (command.equals("populate")) {
                var properties = new java.util.Properties();
                properties.putAll(Map.of("bootstrap.servers", bootstrap,
                        "key.serializer", ByteArraySerializer.class.getName(),
                        "value.serializer", ByteArraySerializer.class.getName(),
                        "compression.type", "none", "batch.size", "65536",
                        "buffer.memory", "4194304", "max.block.ms", "10000",
                        "delivery.timeout.ms", "10000", "request.timeout.ms", "5000"));
                byte[] value = ("{\"padding\":\"" + "x".repeat(VALUE_BYTES - 14) + "\"}")
                        .getBytes(StandardCharsets.UTF_8);
                if (value.length != VALUE_BYTES) throw new AssertionError("Fixture value size");
                try (var producer = new KafkaProducer<byte[], byte[]>(properties)) {
                    for (String name : names) for (int partition = 0; partition < PARTITIONS; partition++) {
                        var pending = new ArrayList<java.util.concurrent.Future<org.apache.kafka.clients.producer.RecordMetadata>>();
                        for (int i = 0; i < RECORDS; i++) {
                            pending.add(producer.send(new ProducerRecord<>(name, partition,
                                    ("entity-" + partition).getBytes(StandardCharsets.UTF_8), value)));
                            if (pending.size() == 32 || i == RECORDS - 1) {
                                for (var sent : pending) sent.get(10, TimeUnit.SECONDS);
                                pending.clear();
                            }
                        }
                    }
                }
                System.out.println(AdapterConfig.JSON.writeValueAsString(Map.of(
                        "records", 3 * PARTITIONS * RECORDS, "valueBytes", 3L * PARTITIONS * RECORDS * VALUE_BYTES)));
            } else if (command.equals("observe")) {
                var partitions = names.stream().flatMap(name -> java.util.stream.IntStream.range(0, PARTITIONS)
                        .mapToObj(p -> new TopicPartition(name, p))).toList();
                var offsets = admin.listConsumerGroupOffsets(group).partitionsToOffsetAndMetadata().get(10, TimeUnit.SECONDS);
                var ends = admin.listOffsets(partitions.stream().collect(java.util.stream.Collectors.toMap(
                        p -> p, p -> org.apache.kafka.clients.admin.OffsetSpec.latest()))).all().get(10, TimeUnit.SECONDS);
                System.out.println(AdapterConfig.JSON.writeValueAsString(partitions.stream().map(p -> Map.of(
                        "topic", p.topic(), "partition", p.partition(), "checkpoint", offsets.get(p).offset(),
                        "end", ends.get(p).offset())).toList()));
            } else throw new IllegalArgumentException("Unknown fixture command");
        }
    }
}
