package io.zooglass.delivery;

import io.zooglass.runtime.Publication;
import io.zooglass.runtime.PublicationOutcome;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.json.JsonMapper;
import io.zooglass.runtime.RuntimeConfiguration;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/** Authored expectations, independent of the coordinator's returned values. */
final class ProjectionFixture {
    static final ObjectMapper JSON = JsonMapper.builder().build();
    static final int MEASURED = 512;
    static final long BUFFER_LIMIT = 128L * 1024 * 1024;
    final String shape;
    final int active;
    final long seedVersion;

    ProjectionFixture(String shape) {
        if (!List.of("balanced-history", "hot-history", "balanced-latest").contains(shape))
            throw new IllegalArgumentException("Unknown fixed fixture");
        this.shape = shape;
        active = shape.equals("hot-history") ? 1 : 16;
        seedVersion = active * 32L + 84;
    }

    RuntimeConfiguration configuration() {
        var field = new RuntimeConfiguration.Field("multicore", "value",
                shape.equals("balanced-latest") ? "latestBySequence" : "historyBySequence");
        return new RuntimeConfiguration(2, "memory", 1000, 64, 1000,
                List.of(new RuntimeConfiguration.Source("multicore", "run")),
                List.of(new RuntimeConfiguration.View("state", Map.of("value", field))),
                new RuntimeConfiguration.Delivery(
                        FreshSnapshot.INSTANCE, DisconnectOnOverflow.INSTANCE, 128, 1_048_576L));
    }

    String entity(int index) {
        return "entity-" + index;
    }

    Map<String, String> source(int index) {
        return Map.of("sourceId", "multicore", "epoch", "run", "sourceEntityId", entity(index));
    }

    JsonNode payload(int index, int sequence) {
        var node =
                JSON.createObjectNode().put("marker", entity(index) + ":" + sequence).put("padding", "");
        int remaining = 256 - JSON.writeValueAsBytes(node).length;
        node.put("padding", "x".repeat(remaining));
        return node;
    }

    Publication event(int index, int sequence) {
        return new Publication(
                "multicore", "run", entity(index), sequence, "value", payload(index, sequence));
    }

    JsonNode expectedReceipt(int index, int sequence, long version) {
        return JSON.valueToTree(Map.of("status", "applied", "reason", "memory", "stream", source(index),
                "publicationSequence", sequence, "version", version, "changedViews", List.of("state"),
                "targets", List.of(target(index))));
    }

    private Map<String, Object> target(int index) {
        var target = new LinkedHashMap<String, Object>();
        target.put("viewId", "state");
        target.put("entityId", entity(index));
        target.put("status", "accepted");
        target.put("reason", null);
        target.put("changedFields", List.of("value"));
        var field = new LinkedHashMap<String, Object>();
        field.put("field", "value");
        field.put("status", "accepted");
        field.put("reason", null);
        field.put("changed", true);
        target.put("fields", List.of(field));
        return target;
    }

    JsonNode expectedUpdate(int index, int sequence, long version) {
        var values = JSON.createArrayNode();
        var sequences = JSON.createArrayNode();
        for (int n = shape.equals("balanced-latest") ? sequence : 1; n <= sequence; n++) {
            values.add(payload(index, n));
            sequences.add(n);
        }
        var fieldStatus = JSON.createObjectNode().put("freshness", "unspecified");
        fieldStatus.putNull("receivedAtMillis");
        fieldStatus.putArray("inputs").add("multicore");
        var input = JSON.createObjectNode()
                            .put("state", "observed")
                            .put("mode", "untracked")
                            .put("epoch", "run")
                            .put("sourceEntityId", entity(index));
        for (String key :
                List.of("startSequence", "observedThrough", "watermarkThrough", "completeThrough"))
            input.putNull(key);
        input.put("completeness", "unknown")
                .put("admissionFloor", Math.max(1, sequence - 63))
                .put("sourceContractViolated", false);
        input.putArray("missingRanges");
        var status = JSON.createObjectNode().put("publication", "ready");
        status.putArray("missingFields");
        status.putArray("missingRequiredFields");
        status.putObject("fields").set("value", fieldStatus);
        status.putObject("inputs").set("multicore", input);
        var update = JSON.createObjectNode()
                             .put("type", "view-update")
                             .put("viewId", "state")
                             .put("entityId", entity(index))
                             .put("version", version);
        update.putObject("data").set("value", shape.equals("balanced-latest") ? values.get(0) : values);
        update.putObject("provenance").set("value", JSON.valueToTree(source(index)));
        update.putObject("publicationSequences").set("value", sequences);
        update.set("status", status);
        return update;
    }

    void verifyReceipt(PublicationOutcome receipt, int index, int sequence, long version) {
        require(equivalent(JSON.valueToTree(receipt), expectedReceipt(index, sequence, version)),
                "Receipt mismatch");
    }

    static void require(boolean condition, String message) {
        if (!condition)
            throw new IllegalStateException(message);
    }

    static boolean equivalent(JsonNode actual, JsonNode expected) {
        return canonical(actual).equals(canonical(expected));
    }

    static JsonNode canonical(JsonNode node) {
        if (node.isIntegralNumber())
            return JSON.getNodeFactory().numberNode(node.bigIntegerValue());
        if (node.isObject()) {
            var sorted = new TreeMap<String, JsonNode>();
            node.properties().forEach(entry -> sorted.put(entry.getKey(), canonical(entry.getValue())));
            var result = JSON.createObjectNode();
            sorted.forEach(result::set);
            return result;
        }
        if (node.isArray()) {
            var result = JSON.createArrayNode();
            node.forEach(value -> result.add(canonical(value)));
            return result;
        }
        return node;
    }

    static MessageDigest sha256() {
        try {
            return MessageDigest.getInstance("SHA-256");
        } catch (Exception impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    static String digest(MessageDigest digest) {
        return HexFormat.of().formatHex(digest.digest());
    }
}
