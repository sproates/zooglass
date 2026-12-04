package io.zooglass.kafka;

import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.concurrent.TimeUnit;
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.admin.AlterConfigOp;
import org.apache.kafka.clients.admin.ConfigEntry;
import org.apache.kafka.common.config.ConfigResource;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;
import org.apache.kafka.common.serialization.ByteArraySerializer;

/** Test-only broker control. No adapter logic supplies its expected offsets. */
public final class BrokerFixture {
    public static void main(String[] args) throws Exception {
        String bootstrap = args[0], command = args[1], topic = args[2], group = args[3];
        try (Admin admin = Admin.create(Map.of("bootstrap.servers", bootstrap, "default.api.timeout.ms", "5000", "request.timeout.ms", "3000"))) {
            switch (command) {
                case "create", "create-one", "recreate" -> {
                    if (command.equals("recreate")) {
                        admin.deleteTopics(List.of(topic)).all().get(5, TimeUnit.SECONDS);
                        long deadline = System.nanoTime() + Duration.ofSeconds(5).toNanos();
                        while (admin.listTopics().names().get(5, TimeUnit.SECONDS).contains(topic)) {
                            if (System.nanoTime() >= deadline) throw new AssertionError("Topic deletion did not finish");
                            Thread.sleep(50);
                        }
                    }
                    admin.createTopics(List.of(new NewTopic(topic, command.equals("create-one") ? 1 : 2, (short) 1).configs(Map.of(
                            "cleanup.policy", "delete", "compression.type", "uncompressed", "max.message.bytes", "65536", "max.decompressed.message.bytes", "65536"))))
                            .all().get(5, TimeUnit.SECONDS);
                    var cluster = admin.describeCluster().clusterId().get(5, TimeUnit.SECONDS);
                    var id = admin.describeTopics(List.of(topic)).allTopicNames().get(5, TimeUnit.SECONDS).get(topic).topicId();
                    System.out.println(AdapterConfig.JSON.writeValueAsString(Map.of("cluster", cluster, "topicId", id.toString())));
                }
                case "populate", "populate-one" -> {
                    var properties = new Properties();
                    properties.putAll(Map.of("bootstrap.servers", bootstrap, "key.serializer", ByteArraySerializer.class.getName(),
                            "value.serializer", ByteArraySerializer.class.getName(), "transactional.id", topic + "-producer",
                            "max.block.ms", "5000", "delivery.timeout.ms", "6000", "request.timeout.ms", "3000", "linger.ms", "0"));
                    try (var producer = new KafkaProducer<byte[], byte[]>(properties)) {
                        producer.initTransactions();
                        for (int i = 0; i < (command.equals("populate-one") ? 1 : 3); i++) {
                            producer.beginTransaction();
                            var metadata = producer.send(new ProducerRecord<>(topic, 0, "item".getBytes(java.nio.charset.StandardCharsets.UTF_8),
                                    ("{\"amount\":" + (i == 2 ? "9007199254740993" : i + 1) + "}").getBytes(java.nio.charset.StandardCharsets.UTF_8)))
                                    .get(5, TimeUnit.SECONDS);
                            if (metadata.offset() != i * 2) throw new AssertionError("Independent transaction offsets differ");
                            if (i == 1) producer.abortTransaction(); else producer.commitTransaction();
                        }
                    }
                    System.out.println("populated");
                }
                case "emit" -> {
                    var properties = new Properties();
                    properties.putAll(Map.of("bootstrap.servers", bootstrap, "key.serializer", ByteArraySerializer.class.getName(),
                            "value.serializer", ByteArraySerializer.class.getName(), "max.block.ms", "5000",
                            "delivery.timeout.ms", "6000", "request.timeout.ms", "3000", "linger.ms", "0"));
                    try (var producer = new KafkaProducer<byte[], byte[]>(properties)) {
                        var result = producer.send(new ProducerRecord<>(topic, 0,
                                args[4].getBytes(java.nio.charset.StandardCharsets.UTF_8),
                                args[5].getBytes(java.nio.charset.StandardCharsets.UTF_8))).get(5, TimeUnit.SECONDS);
                        System.out.println(result.offset());
                    }
                }
                case "checkpoint-one" -> {
                    var offsets = admin.listConsumerGroupOffsets(group).partitionsToOffsetAndMetadata().get(5, TimeUnit.SECONDS);
                    System.out.println(offsets.get(new TopicPartition(topic, 0)).offset());
                }
                case "move-entity" -> {
                    var properties = new Properties();
                    properties.putAll(Map.of("bootstrap.servers", bootstrap, "key.serializer", ByteArraySerializer.class.getName(),
                            "value.serializer", ByteArraySerializer.class.getName(), "max.block.ms", "5000",
                            "delivery.timeout.ms", "6000", "request.timeout.ms", "3000", "linger.ms", "0"));
                    try (var producer = new KafkaProducer<byte[], byte[]>(properties)) {
                        var result = producer.send(new ProducerRecord<>(topic, 1,
                                "item".getBytes(java.nio.charset.StandardCharsets.UTF_8),
                                "{\"amount\":2}".getBytes(java.nio.charset.StandardCharsets.UTF_8))).get(5, TimeUnit.SECONDS);
                        if (result.partition() != 1 || result.offset() != 0) throw new AssertionError("Unexpected move position");
                        System.out.println("{\"partition\":1,\"offset\":0}");
                    }
                }
                case "bounds" -> {
                    var partition = new TopicPartition(topic, 0);
                    long beginning = admin.listOffsets(Map.of(partition, org.apache.kafka.clients.admin.OffsetSpec.earliest()))
                            .partitionResult(partition).get(5, TimeUnit.SECONDS).offset();
                    long end = admin.listOffsets(Map.of(partition, org.apache.kafka.clients.admin.OffsetSpec.latest()))
                            .partitionResult(partition).get(5, TimeUnit.SECONDS).offset();
                    System.out.println(AdapterConfig.JSON.writeValueAsString(Map.of("beginning", beginning, "end", end)));
                }
                case "reset-vector" -> {
                    var positions = new java.util.LinkedHashMap<TopicPartition, OffsetAndMetadata>();
                    for (var saved : AdapterConfig.JSON.readTree(args[4])) {
                        var epoch = saved.get("leaderEpoch");
                        positions.put(new TopicPartition(topic, saved.get("partition").intValue()),
                                new OffsetAndMetadata(saved.get("offset").longValue(),
                                        epoch.isNull() ? java.util.Optional.empty() : java.util.Optional.of(epoch.intValue()), ""));
                    }
                    admin.alterConsumerGroupOffsets(group, positions).all().get(5, TimeUnit.SECONDS);
                    System.out.println("reset vector");
                }
                case "checkpoint" -> {
                    var offsets = admin.listConsumerGroupOffsets(group).partitionsToOffsetAndMetadata().get(5, TimeUnit.SECONDS);
                    System.out.println(AdapterConfig.JSON.writeValueAsString(Map.of("p0", offsets.get(new TopicPartition(topic, 0)).offset(),
                            "p1", offsets.get(new TopicPartition(topic, 1)).offset())));
                }
                case "checkpoint-detail" -> {
                    var offsets = admin.listConsumerGroupOffsets(group).partitionsToOffsetAndMetadata().get(5, TimeUnit.SECONDS);
                    var result = new java.util.ArrayList<Map<String, Object>>();
                    for (int partition = 0; partition < 2; partition++) {
                        var offset = offsets.get(new TopicPartition(topic, partition));
                        var item = new java.util.LinkedHashMap<String, Object>();
                        item.put("partition", partition);
                        item.put("offset", offset.offset());
                        item.put("leaderEpoch", offset.leaderEpoch().orElse(null));
                        result.add(item);
                    }
                    System.out.println(AdapterConfig.JSON.writeValueAsString(result));
                }
                case "truncate" -> {
                    long retainedFrom = admin.deleteRecords(Map.of(new TopicPartition(topic, 0),
                            org.apache.kafka.clients.admin.RecordsToDelete.beforeOffset(Long.parseLong(args[4]))))
                            .lowWatermarks().get(new TopicPartition(topic, 0)).get(5, TimeUnit.SECONDS).lowWatermark();
                    System.out.println(retainedFrom);
                }
                case "reset" -> {
                    admin.alterConsumerGroupOffsets(group, Map.of(new TopicPartition(topic, 0), new OffsetAndMetadata(Long.parseLong(args[4]),
                            args.length == 6 ? java.util.Optional.of(Integer.parseInt(args[5])) : java.util.Optional.empty(), "")))
                            .all().get(5, TimeUnit.SECONDS);
                    System.out.println("reset");
                }
                case "policy" -> {
                    admin.incrementalAlterConfigs(Map.of(new ConfigResource(ConfigResource.Type.TOPIC, topic), List.of(
                            new AlterConfigOp(new ConfigEntry("cleanup.policy", "compact"), AlterConfigOp.OpType.SET))))
                            .all().get(5, TimeUnit.SECONDS);
                    System.out.println("policy changed");
                }
                default -> throw new IllegalArgumentException("Unknown fixture command");
            }
        }
    }
}
