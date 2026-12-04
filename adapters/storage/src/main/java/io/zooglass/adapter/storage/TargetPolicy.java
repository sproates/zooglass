package io.zooglass.adapter.storage;

import io.zooglass.client.Receipt;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

/** Length-delimited UTF-8 preserves exact identifiers, including separator characters. */
public final class TargetPolicy {
    public static byte[] encode(List<Receipt.RequiredTarget> required, long limit) {
        var bytes = new ByteArrayOutputStream();
        var out = new DataOutputStream(bytes);
        try {
            out.writeInt(required.size());
            for (var target : required) {
                for (String id : List.of(target.viewId(), target.entityId(), target.field())) {
                    if (id.length() + 4L > limit - bytes.size() || !StandardCharsets.UTF_8.newEncoder().canEncode(id))
                        throw new IllegalArgumentException("Invalid or oversized required-target identifier");
                    byte[] utf8 = id.getBytes(StandardCharsets.UTF_8);
                    if (utf8.length + 4L > limit - bytes.size()) throw new IllegalArgumentException("Policy exceeds journal limit");
                    out.writeInt(utf8.length);
                    out.write(utf8);
                }
            }
            return bytes.toByteArray();
        } catch (IOException impossible) { throw new UncheckedIOException(impossible); }
    }

    public static List<Receipt.RequiredTarget> decode(byte[] bytes) {
        var in = new DataInputStream(new ByteArrayInputStream(bytes));
        try {
            int count = in.readInt();
            if (count <= 0 || count > in.available() / 15) throw new IOException("Invalid policy size");
            var targets = new ArrayList<Receipt.RequiredTarget>(count);
            for (int i = 0; i < count; i++) targets.add(new Receipt.RequiredTarget(string(in), string(in), string(in)));
            if (in.available() != 0) throw new IOException("Trailing policy data");
            return List.copyOf(targets);
        } catch (IOException invalid) { throw new IllegalStateException("Invalid stored required-target policy", invalid); }
    }

    private static String string(DataInputStream in) throws IOException {
        int length = in.readInt();
        if (length <= 0 || length > in.available()) throw new IOException("Invalid policy identifier length");
        return StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(in.readNBytes(length))).toString();
    }

    private TargetPolicy() {}
}
