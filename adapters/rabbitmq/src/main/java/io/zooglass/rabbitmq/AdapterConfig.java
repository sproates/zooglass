package io.zooglass.rabbitmq;

import io.zooglass.client.ProducerSettings;
import io.zooglass.rabbitmq.journal.Journal;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HashSet;
import java.util.HexFormat;
import java.util.List;
import java.util.Objects;
import tools.jackson.core.StreamReadConstraints;
import tools.jackson.core.StreamReadFeature;
import tools.jackson.core.json.JsonFactory;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.MapperFeature;
import tools.jackson.databind.cfg.CoercionAction;
import tools.jackson.databind.cfg.CoercionInputShape;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.type.LogicalType;

/** The journal binds these declarations, including the source and target continuity references. */
public record AdapterConfig(String host, int amqpPort, int managementPort, String clusterName,
                           String virtualHost, String exchange, String queue, List<String> routingKeys,
                           QueueLimits queueLimits, InputMapping.Source source, String origin,
                           String queueContinuity, String targetContinuity, Journal.Limits limits,
                           BrokerSecurity security) {
    static final int JSON_BYTES = 65536;
    static final JsonMapper JSON = JsonMapper.builder(JsonFactory.builder()
                    .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
                    .streamReadConstraints(StreamReadConstraints.builder().maxNestingDepth(32)
                            .maxNameLength(256).maxStringLength(JSON_BYTES).maxNumberLength(32).build()).build())
            .disable(DeserializationFeature.ACCEPT_FLOAT_AS_INT)
            .disable(MapperFeature.ALLOW_COERCION_OF_SCALARS)
            .withCoercionConfig(LogicalType.Textual, rules -> {
                for (var from : List.of(CoercionInputShape.Integer, CoercionInputShape.Float, CoercionInputShape.Boolean))
                    rules.setCoercion(from, CoercionAction.Fail);
            })
            .enable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
            .enable(DeserializationFeature.FAIL_ON_NULL_FOR_PRIMITIVES)
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS).build();

    public record QueueLimits(int messages, long bytes, int consumerTimeoutMs) {
        public QueueLimits {
            if (messages <= 0 || bytes <= 0 || bytes > 9_007_199_254_740_991L || consumerTimeoutMs <= 0)
                throw new IllegalArgumentException("Declare positive finite queue limits");
        }
    }

    public AdapterConfig {
        if (host == null || host.length() > 253)
            throw new IllegalArgumentException("Configure one DNS hostname or IPv4 address");
        for (String label : host.split("\\.", -1))
            if (!label.matches("[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"))
                throw new IllegalArgumentException("Configure one DNS hostname or IPv4 address");
        if (amqpPort < 1 || amqpPort > 65535 || managementPort < 1 || managementPort > 65535 || amqpPort == managementPort)
            throw new IllegalArgumentException("Configure distinct explicit listener ports");
        if (!Objects.requireNonNull(security).tls() && !host.equals("127.0.0.1"))
            throw new IllegalArgumentException("Plaintext is restricted to explicit IPv4 loopback");
        identifier(clusterName);
        identifier(virtualHost);
        identifier(exchange);
        identifier(queue);
        identifier(queueContinuity);
        identifier(targetContinuity);
        if (routingKeys == null || routingKeys.isEmpty() || routingKeys.size() > 32
                || new HashSet<>(routingKeys).size() != routingKeys.size())
            throw new IllegalArgumentException("Declare one to 32 distinct routing keys");
        routingKeys.forEach(AdapterConfig::identifier);
        routingKeys = routingKeys.stream().sorted().toList();
        Objects.requireNonNull(source);
        Objects.requireNonNull(queueLimits);
        Objects.requireNonNull(limits);
        new ProducerSettings(origin, "configuration-validation-placeholder-token");
    }

    private static void identifier(String value) {
        if (value == null || value.isBlank() || value.equals(".") || value.equals("..")
                || value.codePoints().anyMatch(Character::isISOControl)
                || !StandardCharsets.UTF_8.newEncoder().canEncode(value)
                || value.getBytes(StandardCharsets.UTF_8).length > 255)
            throw new IllegalArgumentException("Invalid configuration identifier");
    }

    public static AdapterConfig read(Path path) throws java.io.IOException {
        try (var file = Files.newInputStream(path)) {
            byte[] bytes = file.readNBytes(JSON_BYTES + 1);
            if (bytes.length > JSON_BYTES) throw new IllegalArgumentException("Configuration exceeds 64 KiB");
            String json = StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString();
            return Objects.requireNonNull(JSON.readValue(json, AdapterConfig.class), "Missing configuration");
        }
    }

    public String digest() {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(JSON.writeValueAsBytes(this)));
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }
}
