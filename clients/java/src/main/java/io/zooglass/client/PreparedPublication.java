package io.zooglass.client;

import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.StandardCharsets;
import java.util.Set;

/** Original, strictly validated UTF-8 publication. Retry and persistence use its unchanged bytes. */
public final class PreparedPublication {
    public record Identity(String sourceId, String epoch, String sourceEntityId, long publicationSequence) {}

    private final String text;
    private final int requiredBytes;
    private final Identity identity;

    private PreparedPublication(String text, int limit) {
        var document = JsonSupport.read(text, limit, true);
        var value = document.root();
        JsonSupport.keys(value, Set.of("sourceId", "epoch", "sourceEntityId", "publicationSequence", "type", "payload"));
        JsonSupport.identifier(value.get("type"));
        JsonSupport.object(value.get("payload"));
        identity = new Identity(JsonSupport.identifier(value.get("sourceId")), JsonSupport.identifier(value.get("epoch")),
                JsonSupport.identifier(value.get("sourceEntityId")),
                JsonSupport.integer(value.get("publicationSequence"), 1, JsonSupport.MAX_SEQUENCE));
        this.text = text;
        requiredBytes = document.requiredBytes();
    }

    public static PreparedPublication prepare(String text) {
        return prepare(text, 64 * 1024);
    }

    public static PreparedPublication prepare(String text, int byteLimit) {
        return new PreparedPublication(text, byteLimit);
    }

    public static PreparedPublication prepare(byte[] bytes, int byteLimit) {
        JsonSupport.checkLimit(byteLimit);
        if (bytes == null || bytes.length > byteLimit) throw new IllegalArgumentException("Publication byte limit exceeded");
        try {
            return prepare(StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString(), byteLimit);
        } catch (CharacterCodingException invalid) {
            throw new IllegalArgumentException("Publication must be valid UTF-8");
        }
    }

    public String text() { return text; }
    public byte[] bytes() { return text.getBytes(StandardCharsets.UTF_8); }
    public Identity identity() { return identity; }

    public void requireByteLimit(int byteLimit) {
        JsonSupport.checkLimit(byteLimit);
        if (requiredBytes > byteLimit) throw new IllegalArgumentException("Publication exceeds producer byte limit");
    }
}
