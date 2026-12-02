package io.zooglass.kafka;

import io.zooglass.kafka.journal.Journal;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Comparator;
import java.util.HashSet;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.apache.kafka.common.Uuid;
import tools.jackson.core.StreamReadFeature;
import tools.jackson.core.json.JsonFactory;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.json.JsonMapper;

/** Explicit immutable ownership and mapping declarations; credentials remain outside this document. */
public record AdapterConfig(String bootstrap, String clusterId, String groupId, String origin,
                            String mappingVersion, String continuityDeclaration, boolean dedicatedTopicsSinceCreation,
                            int maxRecords, long maxBytes, int receiptBytes, int maxStreams, List<Topic> topics,
                            @com.fasterxml.jackson.annotation.JsonInclude(com.fasterxml.jackson.annotation.JsonInclude.Include.NON_NULL)
                            BrokerSecurity brokerSecurity) {
    static final JsonMapper JSON = JsonMapper.builder(JsonFactory.builder()
                    .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION).build())
            .disable(DeserializationFeature.ACCEPT_FLOAT_AS_INT)
            .disable(tools.jackson.databind.MapperFeature.ALLOW_COERCION_OF_SCALARS)
            .enable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
            .withCoercionConfig(tools.jackson.databind.type.LogicalType.Textual, coercion -> {
                for (var shape : List.of(tools.jackson.databind.cfg.CoercionInputShape.Integer,
                        tools.jackson.databind.cfg.CoercionInputShape.Float, tools.jackson.databind.cfg.CoercionInputShape.Boolean))
                    coercion.setCoercion(shape, tools.jackson.databind.cfg.CoercionAction.Fail);
            })
            .enable(DeserializationFeature.FAIL_ON_NULL_FOR_PRIMITIVES)
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS).build();
    public static final long MAX_OFFSET = 9_007_199_254_740_990L;

    public record RequiredField(String viewId, String field) {
        public RequiredField { identifier(viewId); identifier(field); }
    }
    public record Start(int partition, long offset) {
        public Start { if (partition < 0 || partition > 11 || offset < 0 || offset > MAX_OFFSET + 1) fail("Invalid starting position"); }
    }
    public record Topic(String name, String topicId, String sourceId, String epoch,
                        String type, List<Start> starts, List<RequiredField> required) {
        public Topic {
            if (name == null || !name.matches("[A-Za-z0-9._-]{1,249}") || name.equals(".") || name.equals("..")) fail("Invalid topic name");
            if (topicId == null || Uuid.fromString(topicId).equals(Uuid.ZERO_UUID)) fail("Declare the topic UUID");
            identifier(sourceId); identifier(epoch); identifier(type);
            if (starts == null || starts.isEmpty() || starts.size() > 12) fail("Declare all topic partitions");
            starts = starts.stream().sorted(Comparator.comparingInt(Start::partition)).toList();
            for (int i = 0; i < starts.size(); i++) if (starts.get(i).partition() != i) fail("Partition inventory must be complete");
            if (required == null || required.isEmpty() || required.size() > 128 || new HashSet<>(required).size() != required.size()) fail("Declare distinct required fields");
            required = List.copyOf(required);
        }
    }

    /** Preserve the initial local profile's source API and serialized journal identity. */
    public AdapterConfig(String bootstrap, String clusterId, String groupId, String origin,
                         String mappingVersion, String continuityDeclaration, boolean dedicatedTopicsSinceCreation,
                         int maxRecords, long maxBytes, int receiptBytes, int maxStreams, List<Topic> topics) {
        this(bootstrap, clusterId, groupId, origin, mappingVersion, continuityDeclaration,
                dedicatedTopicsSinceCreation, maxRecords, maxBytes, receiptBytes, maxStreams, topics, null);
    }

    public AdapterConfig {
        if (!BrokerSecurity.validBootstrap(bootstrap)) fail("Configure one explicit Kafka DNS name or IPv4 address and port");
        if (brokerSecurity == null && !bootstrap.startsWith("127.0.0.1:"))
            fail("Plaintext broker profile requires loopback; configure brokerSecurity for a remote broker");
        identifier(clusterId); identifier(groupId); identifier(mappingVersion); identifier(continuityDeclaration);
        new io.zooglass.client.ProducerSettings(origin, "configuration-validation-placeholder-token");
        if (!dedicatedTopicsSinceCreation) fail("Declare known topic policy history before intake");
        if (maxRecords < 1 || maxRecords > 10000 || maxBytes < 1 || maxBytes > 64L * 1024 * 1024
                || receiptBytes < 1 || receiptBytes > 1024 * 1024 || maxStreams < 1 || maxStreams > 10000) fail("Invalid journal bound");
        if (topics == null || topics.isEmpty() || topics.size() > 3) fail("Declare one to three topics");
        topics = topics.stream().sorted(Comparator.comparing(Topic::name)).toList();
        var names = new HashSet<String>();
        var sources = new HashSet<String>();
        int partitions = 0;
        for (var topic : topics) {
            if (!names.add(topic.name()) || !sources.add(topic.sourceId())) fail("Each topic requires a distinct name and source");
            partitions += topic.starts().size();
        }
        if (partitions > 12) fail("At most twelve partitions are admitted");
    }

    public static AdapterConfig read(Path file) throws Exception {
        try (var input = Files.newInputStream(file)) {
            byte[] bytes = input.readNBytes(65537);
            if (bytes.length > 65536) fail("Configuration exceeds 64 KiB");
            String text = StandardCharsets.UTF_8.newDecoder().decode(java.nio.ByteBuffer.wrap(bytes)).toString();
            return JSON.readValue(text, AdapterConfig.class);
        }
    }

    public String digest() {
        try { return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(JSON.writeValueAsBytes(this))); }
        catch (java.security.NoSuchAlgorithmException impossible) { throw new IllegalStateException(impossible); }
    }

    public Journal.Limits limits() { return new Journal.Limits(maxRecords, maxBytes, receiptBytes, maxStreams); }
    public Map<Journal.Partition, Journal.Position> starts() {
        var positions = new LinkedHashMap<Journal.Partition, Journal.Position>();
        for (var topic : topics) for (var start : topic.starts())
            positions.put(new Journal.Partition(topic.name(), start.partition()), new Journal.Position(start.offset(), null));
        return Map.copyOf(positions);
    }
    public Topic topic(String name) {
        return topics.stream().filter(t -> t.name().equals(name)).findFirst().orElseThrow(() -> new IllegalArgumentException("Unconfigured topic"));
    }
    private static void identifier(String value) {
        if (value == null || value.isBlank() || value.length() > 256) fail("Invalid configuration identifier");
    }
    private static void fail(String message) { throw new IllegalArgumentException(message); }
}
