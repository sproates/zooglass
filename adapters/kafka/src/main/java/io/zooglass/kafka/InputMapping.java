package io.zooglass.kafka;

import io.zooglass.client.PreparedPublication;
import io.zooglass.client.Receipt;
import io.zooglass.kafka.journal.Journal;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HashSet;
import java.util.HexFormat;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;

/** One admitted Kafka record maps to one unchanged JSON payload and one log-position identity. */
final class InputMapping {
    static Journal.Input translate(AdapterConfig config, ConsumerRecord<byte[], byte[]> record, OffsetAndMetadata next) throws Exception {
        var topic = config.topic(record.topic());
        if (record.partition() < 0 || record.partition() >= topic.starts().size()
                || record.offset() < 0 || record.offset() > AdapterConfig.MAX_OFFSET) fail("Unsupported record position");
        if (next == null || next.offset() <= record.offset() || next.offset() > AdapterConfig.MAX_OFFSET + 1) fail("Invalid next-position evidence");
        if (next.leaderEpoch().isPresent() && next.leaderEpoch().get() < 0) fail("Invalid next-position epoch");
        if (record.key() == null || record.key().length > 128) fail("Missing or oversized entity key");
        if (record.value() == null || record.value().length > 32768) fail("Tombstone or oversized value");
        String entity = decode(record.key());
        if (entity.isBlank()) fail("Blank entity key");
        String payload = decode(record.value());
        var digest = MessageDigest.getInstance("SHA-256");
        add(digest, record.key()); add(digest, record.value());
        var headers = new HashSet<String>();
        int headerBytes = 0;
        for (var header : record.headers()) {
            String key = header.key();
            // Kafka exposes decoded names and replaces malformed wire UTF-8 with U+FFFD.
            // Only admit names whose original bytes can be recovered unambiguously.
            if (key == null || key.indexOf('\uFFFD') >= 0 || !StandardCharsets.UTF_8.newEncoder().canEncode(key))
                fail("Invalid or ambiguous header name");
            if (headers.size() == 16 || !headers.add(key)) fail("Too many or duplicate headers");
            byte[] name = key.getBytes(StandardCharsets.UTF_8);
            if (header.value() == null) fail("Null header values are outside this profile");
            headerBytes = Math.addExact(headerBytes, Math.addExact(name.length, header.value().length));
            if (headerBytes > 4096) fail("Header byte limit exceeded");
            add(digest, name); add(digest, header.value());
        }
        String wire = "{\"sourceId\":" + quote(topic.sourceId()) + ",\"epoch\":" + quote(topic.epoch())
                + ",\"sourceEntityId\":" + quote(entity) + ",\"publicationSequence\":" + (record.offset() + 1)
                + ",\"type\":" + quote(topic.type()) + ",\"payload\":" + payload + "}";
        var publication = PreparedPublication.prepare(wire);
        var required = topic.required().stream().map(field -> new Receipt.RequiredTarget(field.viewId(), entity, field.field())).toList();
        return new Journal.Input(new Journal.Partition(record.topic(), record.partition()), record.offset(),
                new Journal.Position(next.offset(), next.leaderEpoch().orElse(null)), HexFormat.of().formatHex(digest.digest()), publication, required);
    }
    private static String quote(String text) { return AdapterConfig.JSON.writeValueAsString(text); }
    private static String decode(byte[] bytes) throws java.nio.charset.CharacterCodingException {
        return StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString();
    }
    private static void add(MessageDigest digest, byte[] bytes) {
        digest.update(ByteBuffer.allocate(4).putInt(bytes.length).array()); digest.update(bytes);
    }
    private static void fail(String reason) { throw new IllegalArgumentException(reason); }
}
