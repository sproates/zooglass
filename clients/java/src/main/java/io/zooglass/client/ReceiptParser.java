package io.zooglass.client;

import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.Function;

final class ReceiptParser {
    record Validated(String raw, String status, String reason, PreparedPublication.Identity identity,
                     String version, List<String> changedViews, List<Receipt.TargetOutcome> targets) implements Receipt {}

    private static final Map<String, Set<String>> REASONS = Map.of(
            "applied", Set.of("memory"),
            "committed", Set.of("sqlite"),
            "duplicate", Set.of("alreadyApplied", "alreadyCommitted"),
            "failed", Set.of("processingFailure"),
            "rejected", Set.of("unknownSource", "unknownEpoch", "streamLimit", "outsideRetention",
                    "identityConflict", "beforeProgressStart", "progressLimit", "pendingViewLimit", "historyLimit"));

    static Receipt parse(String raw, PreparedPublication.Identity expected, int limit) {
        var value = JsonSupport.read(raw, limit, false).root();
        JsonSupport.keys(value, Set.of("status", "reason", "stream", "publicationSequence", "version", "changedViews"), "targets");
        String status = JsonSupport.identifier(value.get("status"));
        String reason = JsonSupport.identifier(value.get("reason"));
        require(REASONS.getOrDefault(status, Set.of()).contains(reason), "Unknown publication outcome");
        var stream = JsonSupport.object(value.get("stream"));
        JsonSupport.keys(stream, Set.of("sourceId", "epoch", "sourceEntityId"));
        var identity = new PreparedPublication.Identity(
                JsonSupport.identifier(stream.get("sourceId")), JsonSupport.identifier(stream.get("epoch")),
                JsonSupport.identifier(stream.get("sourceEntityId")),
                JsonSupport.integer(value.get("publicationSequence"), 1, JsonSupport.MAX_SEQUENCE));
        require(identity.equals(expected), "Receipt identity mismatch");

        boolean rejected = status.equals("rejected");
        boolean failed = status.equals("failed");
        boolean duplicate = status.equals("duplicate");
        Object token = value.get("version");
        require((token == null) == failed, "Invalid receipt version");
        String version = failed ? null : Long.toString(JsonSupport.integer(token, rejected ? 0 : 1, Long.MAX_VALUE));
        var changedViews = identifiers(value.get("changedViews"));
        require(!(duplicate || failed || rejected) || changedViews.isEmpty(), "Unexpected changed views");
        List<Receipt.TargetOutcome> targets = null;
        if (value.get("targets") == null) {
            require(duplicate, "Missing target evidence");
        } else {
            targets = JsonSupport.array(value.get("targets")).stream().map(t -> target(t, duplicate)).toList();
            requireUnique(targets, Receipt.TargetOutcome::viewId);
            require(!(failed || rejected) || targets.isEmpty(), "Unexpected rejection targets");
        }
        return new Validated(raw, status, reason, identity, version, changedViews, targets);
    }

    private static Receipt.TargetOutcome target(Object item, boolean legacy) {
        var value = JsonSupport.object(item);
        JsonSupport.keys(value, Set.of("viewId", "entityId", "status", "reason", "changedFields"), "fields");
        String view = JsonSupport.identifier(value.get("viewId"));
        String entity = value.get("entityId") == null ? null : JsonSupport.identifier(value.get("entityId"));
        String status = JsonSupport.identifier(value.get("status"));
        var changed = identifiers(value.get("changedFields"));
        String reason;
        if (entity == null) {
            require(status.equals("rejected") && "unknownEntityMapping".equals(value.get("reason")) && changed.isEmpty(),
                    "Invalid unmapped target");
            reason = "unknownEntityMapping";
        } else {
            reason = outcomeReason(status, value.get("reason"));
        }

        List<Receipt.FieldOutcome> fields = null;
        if (value.get("fields") == null) {
            require(legacy && (entity == null || status.equals("accepted")), "Missing field evidence");
        } else {
            fields = JsonSupport.array(value.get("fields")).stream().map(ReceiptParser::field).toList();
            requireUnique(fields, Receipt.FieldOutcome::field);
            require((entity == null) == fields.isEmpty(), "Invalid target fields");
            if (entity != null) validateFields(status, reason, changed, fields);
        }
        return new Receipt.TargetOutcome(view, entity, status, reason, changed, fields);
    }

    private static void validateFields(String status, String reason, List<String> changed,
                                       List<Receipt.FieldOutcome> fields) {
        var changedNames = Set.copyOf(changed);
        boolean accepted = false;
        boolean acceptedChange = false;
        for (var field : fields) {
            require(changedNames.contains(field.field()) == field.changed(), "Inconsistent changed field");
            if (field.status().equals("accepted")) {
                accepted = true;
                acceptedChange |= field.changed();
            }
        }
        require(changed.isEmpty() || acceptedChange, "Invalid changed target");
        require(accepted == status.equals("accepted"), "Inconsistent target status");
        require(accepted || fields.getFirst().reason().equals(reason), "Inconsistent rejection reason");
    }

    private static Receipt.FieldOutcome field(Object item) {
        var value = JsonSupport.object(item);
        JsonSupport.keys(value, Set.of("field", "status", "reason", "changed"));
        String status = JsonSupport.identifier(value.get("status"));
        if (!(value.get("changed") instanceof Boolean changed)) throw new IllegalArgumentException("Invalid field change");
        return new Receipt.FieldOutcome(JsonSupport.identifier(value.get("field")), status,
                outcomeReason(status, value.get("reason")), changed);
    }

    private static String outcomeReason(String status, Object reason) {
        if (status.equals("accepted") && reason == null) return null;
        if (status.equals("rejected") && ("behindWatermark".equals(reason) || "factMetadataRequired".equals(reason)))
            return (String) reason;
        throw new IllegalArgumentException("Unknown target or field outcome");
    }

    private static List<String> identifiers(Object value) {
        var names = JsonSupport.array(value).stream().map(JsonSupport::identifier).toList();
        requireUnique(names, Function.identity());
        return names;
    }

    private static <T> void requireUnique(List<T> values, Function<T, String> name) {
        var seen = new HashSet<String>();
        for (T value : values) require(seen.add(name.apply(value)), "Duplicate receipt entry");
    }

    private static void require(boolean condition, String message) {
        if (!condition) throw new IllegalArgumentException(message);
    }
}
