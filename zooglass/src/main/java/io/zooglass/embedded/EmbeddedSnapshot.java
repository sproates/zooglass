package io.zooglass.embedded;

import java.util.Objects;

/**
 * Detached public snapshot envelope; JSON text preserves arbitrary payloads and exact numbers.
 * Values remain valid after later publications or runtime closure. A snapshot is current state,
 * not a durable replay record. JSON object field order is not part of the contract.
 *
 * @param viewId non-null configured view identifier
 * @param entityId non-null canonical view entity identifier
 * @param version public version of this view state
 * @param json non-null full public JSON envelope, including data and status
 */
public record EmbeddedSnapshot(String viewId, String entityId, long version, String json) {
    public EmbeddedSnapshot {
        Objects.requireNonNull(viewId, "viewId");
        Objects.requireNonNull(entityId, "entityId");
        Objects.requireNonNull(json, "json");
    }
}
