package io.zooglass.rabbitmq;

import io.zooglass.client.PreparedPublication;
import io.zooglass.client.Receipt;
import io.zooglass.rabbitmq.journal.Journal;
import java.io.StringWriter;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HashSet;
import java.util.HexFormat;
import java.util.List;
import tools.jackson.core.*;
import tools.jackson.core.json.JsonFactory;

/** Maps an explicitly revisioned body; physical broker delivery metadata never participates. */
public final class InputMapping {
    public static final int BODY_BYTES = 32768;
    public static final int PUBLICATION_BYTES = 65536;
    private static final long MAX_REVISION = 9_007_199_254_740_991L;
    private static final JsonFactory JSON = JsonFactory.builder()
            .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
            .streamReadConstraints(StreamReadConstraints.builder().maxNestingDepth(64)
                    .maxStringLength(BODY_BYTES).maxNameLength(BODY_BYTES)
                    .maxNumberLength(BODY_BYTES).build()).build();

    public record RequiredField(String viewId, String field) {
        public RequiredField { identifier(viewId); identifier(field); }
    }

    public record Source(String sourceId, String epoch, String type, List<RequiredField> required) {
        public Source {
            identifier(sourceId); identifier(epoch); identifier(type);
            if (required == null || required.isEmpty() || required.size() > 128
                    || new HashSet<>(required).size() != required.size())
                throw new IllegalArgumentException("Declare distinct required fields");
            required = List.copyOf(required);
        }
    }

    record Envelope(PreparedPublication.Identity identity, String bodyDigest, String payload) {}

    public static Journal.Input translate(Source source, byte[] original) {
        return translate(source, inspect(source, original));
    }

    /** Retained identity lookup precedes translation so saved publication bytes remain authoritative. */
    static Envelope inspect(Source source, byte[] original) {
        if (original == null || original.length > BODY_BYTES)
            throw new IllegalArgumentException("RabbitMQ body exceeds 32768 bytes");
        try {
            String text = StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(original)).toString();
            String entity = null;
            String payload = null;
            long revision = 0;
            try (var parser = JSON.createParser(ObjectReadContext.empty(), text)) {
                require(parser.nextToken() == JsonToken.START_OBJECT, "Expected producer envelope");
                while (parser.nextToken() == JsonToken.PROPERTY_NAME) {
                    String name = parser.currentName();
                    JsonToken token = parser.nextToken();
                    switch (name) {
                        case "entityId" -> {
                            require(token == JsonToken.VALUE_STRING, "Expected entity string");
                            entity = parser.getString();
                            identifier(entity);
                        }
                        case "revision" -> {
                            require(token == JsonToken.VALUE_NUMBER_INT, "Expected integer revision");
                            revision = parser.getLongValue();
                            require(revision >= 1 && revision <= MAX_REVISION, "Revision outside supported range");
                        }
                        case "payload" -> {
                            require(token == JsonToken.START_OBJECT, "Expected payload object");
                            int start = Math.toIntExact(parser.currentTokenLocation().getCharOffset());
                            parser.skipChildren();
                            int end = Math.toIntExact(parser.currentLocation().getCharOffset());
                            payload = text.substring(start, end);
                        }
                        default -> throw new IllegalArgumentException("Unknown producer field: " + name);
                    }
                }
                require(parser.currentToken() == JsonToken.END_OBJECT && parser.nextToken() == null,
                        "Trailing or incomplete producer envelope");
            }
            require(entity != null && payload != null && revision != 0, "Missing producer field");
            return new Envelope(new PreparedPublication.Identity(source.sourceId(), source.epoch(), entity, revision),
                    HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(original)), payload);
        } catch (java.nio.charset.CharacterCodingException | JacksonException invalid) {
            throw new IllegalArgumentException("Invalid producer JSON or UTF-8", invalid);
        } catch (java.security.NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    static Journal.Input translate(Source source, Envelope envelope) {
        var id = envelope.identity();
        require(id.sourceId().equals(source.sourceId()) && id.epoch().equals(source.epoch()), "Mapping identity differs");
        String wire = "{\"sourceId\":" + quote(id.sourceId()) + ",\"epoch\":" + quote(id.epoch())
                + ",\"sourceEntityId\":" + quote(id.sourceEntityId()) + ",\"publicationSequence\":" + id.publicationSequence()
                + ",\"type\":" + quote(source.type()) + ",\"payload\":" + envelope.payload() + "}";
        var publication = PreparedPublication.prepare(wire, PUBLICATION_BYTES);
        var required = source.required().stream()
                .map(field -> new Receipt.RequiredTarget(field.viewId(), id.sourceEntityId(), field.field())).toList();
        return new Journal.Input(envelope.bodyDigest(), publication, required);
    }

    private static String quote(String value) {
        StringWriter result = new StringWriter();
        try (var writer = JSON.createGenerator(ObjectWriteContext.empty(), result)) { writer.writeString(value); }
        return result.toString();
    }

    private static void identifier(String value) {
        if (value == null || value.isBlank() || !StandardCharsets.UTF_8.newEncoder().canEncode(value)
                || value.getBytes(StandardCharsets.UTF_8).length > 128)
            throw new IllegalArgumentException("Identifier must be valid UTF-8 within 128 bytes");
    }

    private static void require(boolean condition, String message) {
        if (!condition) throw new IllegalArgumentException(message);
    }

    private InputMapping() {}
}
