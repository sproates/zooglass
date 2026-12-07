package io.zooglass.embedded;

import java.util.List;
import java.util.Map;
import java.util.Objects;

/** Current retirement outcome, not a retained historical receipt or application transaction. */
public record FactRetirementReceipt(
        String kind, String status, String reason, Control control, Long version,
        Map<String, Long> floors, List<String> changedViews) {
    public FactRetirementReceipt {
        Objects.requireNonNull(kind, "kind");
        Objects.requireNonNull(status, "status");
        floors = Map.copyOf(floors);
        changedViews = List.copyOf(changedViews);
    }

    /** Detached canonical control; fields in returned receipts are sorted by the shared parser. */
    public record Control(String viewId, String entityId, List<String> fields, long minimumBirthSequence) {
        public Control { fields = List.copyOf(fields); }
    }
}
