package example;

import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.FactRetirementReceipt;
import io.zooglass.embedded.PublicationReceipt;
import io.zooglass.embedded.PublicationReceipt.Field;
import io.zooglass.embedded.PublicationReceipt.Target;
import tools.jackson.core.StreamReadFeature;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/** Literal walkthrough expectations, separate from the fixed input files. */
final class FactChecks {
    static final JsonMapper JSON = JsonMapper.builder()
            .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
            .enable(DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS).build();
    static final List<String> FIELDS = List.of("goals", "score");
    static final List<String> VIEWS = List.of("original", "corrected");

    private FactChecks() {}

    static String configuration(Path path, String storage) throws Exception {
        var value = (ObjectNode) JSON.readTree(Files.readString(path));
        value.put("storage", storage);
        return JSON.writeValueAsString(value);
    }

    static List<String> inputs(Path path, int count) throws Exception {
        var values = JSON.readTree(Files.readString(path));
        check(values.isArray() && values.size() == count, "Unexpected inputs in " + path);
        var result = new ArrayList<String>();
        for (var value : values) result.add(JSON.writeValueAsString(value));
        return List.copyOf(result);
    }

    static PublicationReceipt publication(String storage, long sequence, long version, boolean correction) {
        return new PublicationReceipt(storage.equals("sqlite") ? "committed" : "applied", storage,
                new PublicationReceipt.Stream("match", "v1", "game"), sequence, version,
                correction ? List.of("corrected") : VIEWS,
                List.of(target("original", correction), target("corrected", false)));
    }

    private static Target target(String view, boolean immutable) {
        String status = immutable ? "rejected" : "accepted";
        String reason = immutable ? "factImmutable" : null;
        return new Target(view, "game", status, reason, immutable ? List.of() : FIELDS,
                List.of(new Field("goals", status, reason, !immutable),
                        new Field("score", status, reason, !immutable)));
    }

    static FactRetirementReceipt retirement(String status, String reason, String view,
            long floor, long version, boolean rejected, boolean changed) {
        return new FactRetirementReceipt("factRetirement", status, reason,
                new FactRetirementReceipt.Control(view, "game", FIELDS, floor), version,
                rejected ? Map.of() : Map.of("goals", floor, "score", floor),
                changed ? List.of(view) : List.of());
    }

    static JsonNode snapshot(EmbeddedRuntime runtime, String view) {
        return JSON.readTree(runtime.snapshot(view, "game").orElseThrow().json());
    }

    static void state(EmbeddedRuntime runtime, String view, String goals, String total,
            long retained, long active, long floor) {
        var snapshot = snapshot(runtime, view);
        equal(snapshot.at("/data/goals"), JSON.readTree(goals), view + " active goals");
        check(snapshot.at("/data/score").decimalValue().compareTo(new BigDecimal(total)) == 0,
                view + " exact total differs from " + total);
        for (String field : FIELDS) {
            var facts = snapshot.at("/status/fields/" + field + "/facts");
            check(facts.path("retainedCount").longValue() == retained
                    && facts.path("activeCount").longValue() == active
                    && facts.path("minimumBirthSequence").longValue() == floor,
                    view + "/" + field + " retained counts/floor");
        }
        check(snapshot.at("/status/publication").asText().equals("ready"), "Facts remain present after removal");
    }

    static void equal(Object actual, Object expected, String context) {
        check(expected.equals(actual), context + ": " + actual);
    }

    static void check(boolean condition, String message) {
        if (!condition) throw new IllegalStateException(message);
    }
}
