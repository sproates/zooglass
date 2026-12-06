package io.zooglass.embedded;

import java.util.Objects;

/** Detached public snapshot envelope; JSON text preserves arbitrary payloads and exact numbers. */
public record EmbeddedSnapshot(String viewId, String entityId, long version, String json) {
    public EmbeddedSnapshot {
        Objects.requireNonNull(viewId, "viewId");
        Objects.requireNonNull(entityId, "entityId");
        Objects.requireNonNull(json, "json");
    }
}
