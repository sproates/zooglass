package io.zooglass.delivery;

import io.zooglass.runtime.RuntimeConfiguration.OutputExecution;
import tools.jackson.databind.ObjectMapper;

import java.io.OutputStream;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;

/** A bounded Jackson UTF-8 sink. No stream growth or intermediate String can exceed the frame cap. */
final class PreparedOutputCodec {
    static final class TooLarge extends RuntimeException {}

    private final ObjectMapper json;
    private final OutputExecution settings;

    PreparedOutputCodec(ObjectMapper json, OutputExecution settings) {
        this.json = json;
        this.settings = settings;
    }

    OutboundQueue.Frame encode(Object message) {
        OutputCapture.check(message, settings);
        var sink = new CappedBytes(settings.maxPreparedBytes());
        try {
            // Match the inline String serializer's escaping rules, including supplementary characters.
            json.writeValue(new OutputStreamWriter(sink, StandardCharsets.UTF_8), message);
        } catch (RuntimeException failure) {
            if (sink.exceeded) throw new TooLarge();
            throw failure;
        }
        String text = new String(sink.bytes, 0, sink.used, StandardCharsets.UTF_8);
        return new OutboundQueue.Frame(new org.springframework.web.socket.TextMessage(text), sink.used, null);
    }

    private static final class CappedBytes extends OutputStream {
        final int limit;
        byte[] bytes;
        int used;
        boolean exceeded;

        CappedBytes(int limit) {
            this.limit = limit;
            bytes = new byte[Math.min(1024, limit)];
        }

        private void reserve(int added) {
            if (added > limit - used) {
                exceeded = true;
                throw new TooLarge();
            }
            if (used + added > bytes.length)
                bytes = Arrays.copyOf(bytes, Math.min(limit, Math.max(used + added, 2 * bytes.length)));
        }

        @Override public void write(int value) {
            reserve(1);
            bytes[used++] = (byte) value;
        }

        @Override public void write(byte[] source, int offset, int length) {
            reserve(length);
            System.arraycopy(source, offset, bytes, used, length);
            used += length;
        }
    }
}
