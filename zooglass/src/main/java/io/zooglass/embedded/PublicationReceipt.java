package io.zooglass.embedded;

import java.util.List;
import java.util.Objects;

/** Processing evidence, not subscriber acknowledgement or an application transaction commit. */
public record PublicationReceipt(
        String status, String reason, Stream stream, Long publicationSequence, Long version,
        List<String> changedViews, List<Target> targets) {
    public PublicationReceipt {
        Objects.requireNonNull(status, "status");
        changedViews = List.copyOf(changedViews);
        targets = targets == null ? null : List.copyOf(targets);
    }

    public record Stream(String sourceId, String epoch, String sourceEntityId) {}

    /** Null entity or fields retain the existing unknown/historical receipt meaning. */
    public record Target(String viewId, String entityId, String status, String reason,
                         List<String> changedFields, List<Field> fields) {
        public Target {
            changedFields = List.copyOf(changedFields);
            fields = fields == null ? null : List.copyOf(fields);
        }
    }

    public record Field(String field, String status, String reason, boolean changed) {}
}
