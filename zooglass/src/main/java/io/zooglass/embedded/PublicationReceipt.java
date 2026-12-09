package io.zooglass.embedded;

import java.util.List;
import java.util.Objects;

/**
 * Processing evidence, not subscriber acknowledgement or an application transaction commit.
 * Collections are immutable copies. Duplicate receipts retain original version/target outcomes
 * and have no changed views; an overall success can include rejected targets.
 * <p>See the
 * <a href="https://github.com/sproates/zooglass/blob/main/zooglass/embedded/integration-guide.md#decide-whether-to-acknowledge">receipt decision guide</a>
 * before acknowledging an upstream event. Repository guidance follows main.</p>
 *
 * @param status overall applied, committed, duplicate or rejected outcome
 * @param reason outcome reason; may be null where no reason applies
 * @param stream original source identity, or null for malformed input
 * @param publicationSequence source sequence, or null when unavailable
 * @param version current or retained original receipt version, or null for malformed input
 * @param changedViews views changed by this application, never null
 * @param targets per-view outcomes, or null when malformed or absent from historical storage
 */
public record PublicationReceipt(
        String status, String reason, Stream stream, Long publicationSequence, Long version,
        List<String> changedViews, List<Target> targets) {
    public PublicationReceipt {
        Objects.requireNonNull(status, "status");
        changedViews = List.copyOf(changedViews);
        targets = targets == null ? null : List.copyOf(targets);
    }

    /**
     * Original source stream identity, before view-specific mapping.
     * @param sourceId configured source
     * @param epoch source epoch
     * @param sourceEntityId original source entity
     */
    public record Stream(String sourceId, String epoch, String sourceEntityId) {}

    /**
     * Per-view processing outcome; an unmapped target can have a null canonical entity.
     * @param viewId target view identifier
     * @param entityId canonical entity, nullable when unresolved
     * @param status target outcome
     * @param reason rejection or selection reason, nullable
     * @param changedFields immutable changed-field names, never null
     * @param fields immutable per-field outcomes, nullable for historical receipts
     */
    public record Target(String viewId, String entityId, String status, String reason,
                         List<String> changedFields, List<Field> fields) {
        public Target {
            changedFields = List.copyOf(changedFields);
            fields = fields == null ? null : List.copyOf(fields);
        }
    }

    /**
     * A field outcome within one target.
     * @param field configured field name
     * @param status field outcome
     * @param reason rejection or selection reason, nullable
     * @param changed whether this application changed the field
     */
    public record Field(String field, String status, String reason, boolean changed) {}
}
