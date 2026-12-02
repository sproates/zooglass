package io.zooglass.client;

import java.util.ArrayList;
import java.util.List;

/** Correlated service evidence. Admission durability and required-field acceptance are independent decisions. */
public sealed interface Receipt permits ReceiptParser.Validated {
    record FieldOutcome(String field, String status, String reason, boolean changed) {}

    record TargetOutcome(String viewId, String entityId, String status, String reason,
                         List<String> changedFields, List<FieldOutcome> fields) {
        public TargetOutcome {
            changedFields = List.copyOf(changedFields);
            fields = fields == null ? null : List.copyOf(fields);
        }
    }

    record RequiredTarget(String viewId, String entityId, String field) {
        public RequiredTarget {
            JsonSupport.identifier(viewId);
            JsonSupport.identifier(entityId);
            JsonSupport.identifier(field);
        }
    }

    record RequiredOutcome(RequiredTarget required, String status, String reason) {}
    record Assessment(String status, List<RequiredOutcome> outcomes) {
        public Assessment {
            outcomes = List.copyOf(outcomes);
        }
    }

    static Receipt parse(String raw, PreparedPublication.Identity identity, int byteLimit) {
        return ReceiptParser.parse(raw, identity, byteLimit);
    }

    String raw();
    String status();
    String reason();
    PreparedPublication.Identity identity();
    /** Exact signed-long-range decimal spelling, or null for processing failure. */
    String version();
    List<String> changedViews();
    /** Legacy duplicate receipts may lack target evidence. */
    List<TargetOutcome> targets();

    default boolean durable() {
        return status().equals("committed") || status().equals("duplicate") && reason().equals("alreadyCommitted");
    }

    default Assessment assess(List<RequiredTarget> required) {
        if (required == null || required.isEmpty()) throw new IllegalArgumentException("Specify a required target field");
        List<RequiredOutcome> outcomes = new ArrayList<>();
        String status = "passed";
        for (RequiredTarget wanted : required) {
            var outcome = assessOne(wanted);
            outcomes.add(outcome);
            if (outcome.status().equals("failed") || status.equals("passed")) status = outcome.status();
        }
        return new Assessment(status, outcomes);
    }

    private RequiredOutcome assessOne(RequiredTarget wanted) {
        if (wanted == null) throw new IllegalArgumentException("Missing required target");
        if (targets() != null) {
            for (var target : targets()) {
                if (!target.viewId().equals(wanted.viewId())) continue;
                if (target.entityId() != null && !target.entityId().equals(wanted.entityId())) continue;
                if (target.fields() != null) {
                    for (var field : target.fields()) {
                        if (field.field().equals(wanted.field())) {
                            boolean accepted = target.status().equals("accepted") && field.status().equals("accepted");
                            return new RequiredOutcome(wanted, accepted ? "passed" : "failed", field.reason());
                        }
                    }
                }
                if (target.status().equals("rejected")) return new RequiredOutcome(wanted, "failed", target.reason());
            }
        }
        return new RequiredOutcome(wanted, "unknown", null);
    }
}
