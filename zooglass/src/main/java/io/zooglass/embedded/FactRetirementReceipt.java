package io.zooglass.embedded;

import java.util.List;
import java.util.Map;
import java.util.Objects;

/**
 * Current retirement outcome, not a retained historical receipt or application transaction.
 * Equal floors report unchanged at the current version. Rejected controls have empty floors
 * and changed views. Returned collections are immutable copies; map order is not a contract.
 *
 * @param kind always {@code factRetirement} for returned outcomes
 * @param status applied, committed, unchanged or rejected
 * @param reason rejection reason, or null for success/unchanged
 * @param control canonical parsed control, or null for malformed input
 * @param version current version, or null for malformed input
 * @param floors resulting requested-field floors on success/unchanged, otherwise empty
 * @param changedViews views changed by this control, never null
 */
public record FactRetirementReceipt(
        String kind, String status, String reason, Control control, Long version,
        Map<String, Long> floors, List<String> changedViews) {
    public FactRetirementReceipt {
        Objects.requireNonNull(kind, "kind");
        Objects.requireNonNull(status, "status");
        floors = Map.copyOf(floors);
        changedViews = List.copyOf(changedViews);
    }

    /**
     * Detached canonical control; returned fields are sorted by the shared parser.
     * @param viewId configured view
     * @param entityId canonical view entity, not the original source key
     * @param fields immutable requested field names
     * @param minimumBirthSequence keep births at or above this positive inclusive floor
     */
    public record Control(String viewId, String entityId, List<String> fields, long minimumBirthSequence) {
        public Control { fields = List.copyOf(fields); }
    }
}
