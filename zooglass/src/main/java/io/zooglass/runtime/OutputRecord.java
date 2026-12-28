package io.zooglass.runtime;

import static io.zooglass.runtime.StateRowJson.JSON;

import io.zooglass.api.ViewSnapshot;
import java.io.ByteArrayOutputStream;
import java.util.UUID;

/** Store the full public envelope once. Never reconstruct history from the current view. */
record OutputRecord(int format, UUID feedId, String consumer, long offset, ViewSnapshot snapshot) {
    static final int FORMAT = 1;

    static final class Refused extends RuntimeException {
        Refused(String reason) {
            super(reason);
        }
    }

    byte[] encode(int limit) {
        var buffer = new LimitedBuffer(limit);
        try {
            JSON.writeValue(buffer, this);
        } catch (tools.jackson.databind.DatabindException failure) {
            // Jackson adds a property path when the limit is hit inside a nested value.
            if (failure.getCause() instanceof Refused refusal) throw refusal;
            throw failure;
        }
        return buffer.toByteArray();
    }

    private static final class LimitedBuffer extends ByteArrayOutputStream {
        private final int limit;

        LimitedBuffer(int limit) {
            this.limit = limit;
        }

        @Override
        public void write(byte[] bytes, int start, int length) {
            check(length);
            super.write(bytes, start, length);
        }

        @Override
        public void write(int value) {
            check(1);
            super.write(value);
        }

        private void check(int length) {
            if (length > limit - count) throw new Refused("outputRecordTooLarge");
        }
    }
}
