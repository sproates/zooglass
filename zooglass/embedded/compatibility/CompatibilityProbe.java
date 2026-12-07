package example;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.FactRetirementReceipt;
import io.zooglass.embedded.ProgressReceipt;
import io.zooglass.embedded.PublicationReceipt;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Frozen application source and input fixtures, with literal expected outcomes rather than saved outputs. */
public final class CompatibilityProbe {
    private static final JsonMapper JSON = new JsonMapper();
    private static final String CONFIGURATION = """
            {"contractVersion":2,"storage":"sqlite","maxStreams":8,"identityWindow":32,"maxHistoryEntries":8,
             "sources":[{"id":"feed","epoch":"v1","progress":{"mode":"contiguousSequence",
              "startSequence":1,"maxReceivedRanges":8,"maxMissingRanges":8}}],
             "delivery":{"slowClient":"disconnectOnOverflow","maxQueuedMessages":16,"maxQueuedBytes":65536},
             "views":[{"id":"ledger","entities":{"feed":{"mode":"lookupEntity","keys":{"source-item":"item"}}},
              "fields":{"goals":{"sourceId":"feed","type":"goal","mode":"activeFacts",
               "facts":{"revision":"latestFactRevision","maxRetainedFacts":3,"minimumBirthSequence":1}},
               "total":{"sourceId":"feed","type":"goal","mode":"sumActiveFacts","property":"amount",
                "facts":{"revision":"latestFactRevision","maxRetainedFacts":3,"minimumBirthSequence":1}},
               "note":{"sourceId":"feed","type":"note","mode":"latestBySequence"}}}]}
            """;
    private static final PublicationReceipt.Stream STREAM = new PublicationReceipt.Stream("feed", "v1", "source-item");
    private static final List<PublicationReceipt.Field> ACCEPTED_FIELDS = List.of(
            new PublicationReceipt.Field("goals", "accepted", null, true),
            new PublicationReceipt.Field("total", "accepted", null, true));

    public static void main(String[] arguments) throws Exception {
        if (arguments.length != 2 || !List.of("create", "reopen").contains(arguments[1])) {
            throw new IllegalArgumentException("Expected DATABASE create|reopen");
        }
        Path database = Path.of(arguments[0]);
        String mode = arguments[1];
        if (mode.equals("create")) Files.createFile(database);
        else if (!Files.isRegularFile(database)) throw new IllegalArgumentException("Missing frozen SQLite store");
        var options = EmbeddedOptions.sqlite(database, 1);
        // Source compatibility includes exhaustive switches over supported enums.
        String storage = switch (options.storage()) {
            case MEMORY -> "memory";
            case SQLITE -> "sqlite";
        };
        require(storage.equals("sqlite"), "Wrong storage selection");
        try (var runtime = EmbeddedRuntime.open(CONFIGURATION, options)) {
            if (mode.equals("create")) create(runtime);
            else reopen(runtime);
        }
        System.out.println(JSON.writeValueAsString(Map.of("mode", mode, "assertionsPassed", true,
                "baselineVersion", 7, "finalVersion", mode.equals("create") ? 7 : 13)));
    }

    private static void create(EmbeddedRuntime runtime) {
        require(runtime.snapshot("ledger", "item").orElseThrow().version() == 0, "New store was not empty");
        for (int sequence = 1; sequence <= 3; sequence++) {
            var receipt = runtime.publish(fact(sequence, sequence, 1, "create", "0." + sequence));
            equal(receipt, accepted(sequence, sequence), "Create receipt");
        }
        equal(runtime.publish(fact(4, 2, 2, "retract", null)), accepted(4, 4), "Retraction receipt");
        equal(runtime.advanceProgress(progress(4)), new ProgressReceipt("watermark", "committed", "sqlite",
                STREAM, 4L, 5L, List.of("ledger")), "Initial watermark");
        equal(runtime.retireFacts(retirement(2)), retired("committed", 2, 6, true), "Initial retirement");
        var note = runtime.publish("""
                {"sourceId":"feed","epoch":"v1","sourceEntityId":"source-item","publicationSequence":5,
                 "type":"note","payload":{"ready":true}}
                """);
        equal(note, new PublicationReceipt("committed", "sqlite", STREAM, 5L, 7L, List.of("ledger"),
                List.of(new PublicationReceipt.Target("ledger", "item", "accepted", null, List.of("note"),
                        List.of(new PublicationReceipt.Field("note", "accepted", null, true))))), "Ordinary publication");
        baseline(runtime);
    }

    private static void reopen(EmbeddedRuntime runtime) throws InterruptedException {
        // No publication or control may repair the frozen store before this inspection.
        var original = baseline(runtime);
        try (var subscription = runtime.subscribe("ledger", "item")) {
            equal(JSON.readTree(subscription.next(Duration.ZERO).orElseThrow().json()), original, "Recovered subscription baseline");
            duplicateCreate(runtime);
            equal(runtime.advanceProgress(progress(4)), new ProgressReceipt("watermark", "duplicate", "alreadyCommitted",
                    STREAM, 4L, 5L, List.of()), "Historical watermark version");
            equal(runtime.retireFacts(retirement(2)), retired("unchanged", 2, 7, false), "Current retirement version");
            equal(snapshot(runtime), original, "Retries changed recovered state");
            require(subscription.next(Duration.ZERO).isEmpty(), "Retries emitted a new snapshot");

            var below = runtime.publish(fact(6, 1, 2, "revise", "1"));
            equal(below, new PublicationReceipt("committed", "sqlite", STREAM, 6L, 8L, List.of("ledger"),
                    List.of(new PublicationReceipt.Target("ledger", "item", "rejected", "factOutsideRetention", List.of(),
                            List.of(new PublicationReceipt.Field("goals", "rejected", "factOutsideRetention", false),
                                    new PublicationReceipt.Field("total", "rejected", "factOutsideRetention", false))))),
                    "New delivery below retirement floor");
            equal(runtime.publish(fact(7, 7, 1, "create", "0.4")), accepted(7, 9), "Continued create");
            String waiting = fact(8, 8, 1, "create", "0.1");
            var beforeFailure = snapshot(runtime);
            var capacity = runtime.publish(waiting);
            require(capacity.status().equals("rejected") && capacity.reason().equals("factLimit")
                    && capacity.version() == 9L, "Recovered tombstone did not consume capacity");
            equal(snapshot(runtime), beforeFailure, "Capacity refusal changed state");
            equal(runtime.retireFacts(retirement(3)), retired("committed", 3, 10, true), "Tombstone retirement");
            equal(runtime.publish(waiting), accepted(8, 11), "Exact refused input retry");
            equal(runtime.advanceProgress(progress(8)), new ProgressReceipt("watermark", "committed", "sqlite",
                    STREAM, 8L, 12L, List.of("ledger")), "Continued watermark");
            equal(runtime.retireFacts(retirement(7)), retired("committed", 7, 13, true), "Continued retirement");
            for (long version : List.of(8L, 9L, 10L, 11L, 12L, 13L)) {
                require(subscription.next(Duration.ZERO).orElseThrow().version() == version, "Missing or reordered state update");
            }
            require(subscription.next(Duration.ZERO).isEmpty(), "Unexpected state update");
        }
        var finalState = snapshot(runtime);
        assertState(finalState, 13, """
                [{"birthSequence":7,"revision":1,"payload":{"amount":0.4}},
                 {"birthSequence":8,"revision":1,"payload":{"amount":0.1}}]
                """, "0.5", 7, 2, 2, 8, 8);
        duplicateCreate(runtime);
        equal(snapshot(runtime), finalState, "Historical receipt resurrected retired state");
    }

    private static JsonNode baseline(EmbeddedRuntime runtime) {
        var state = snapshot(runtime);
        assertState(state, 7, "[{\"birthSequence\":3,\"revision\":1,\"payload\":{\"amount\":0.3}}]",
                "0.3", 2, 2, 1, 5, 4);
        return state;
    }

    private static void assertState(JsonNode state, long version, String goals, String total,
                                    long floor, long retained, long active, long observed, long watermark) {
        equal(state.path("viewId").asText(), "ledger", "View identity");
        equal(state.path("entityId").asText(), "item", "Canonical entity identity");
        require(state.path("version").longValue() == version, "Snapshot version");
        equal(state.path("data"), JSON.readTree("{\"goals\":" + goals + ",\"total\":" + total + ",\"note\":{\"ready\":true}}"), "Public values");
        require(state.at("/data/total").decimalValue().compareTo(new java.math.BigDecimal(total)) == 0, "Exact decimal sum");
        equal(state.path("publicationSequences"), JSON.readTree("{\"note\":[5]}"), "Ordinary publication identity");
        equal(state.at("/status/publication").asText(), "ready", "Field presence");
        require(state.at("/status/missingFields").isEmpty() && state.at("/status/missingRequiredFields").isEmpty(), "Unexpected missing fields");
        equal(state.at("/status/inputs/feed"), JSON.readTree("""
                {"state":"observed","mode":"contiguousSequence","epoch":"v1","sourceEntityId":"source-item",
                 "startSequence":1,"observedThrough":%d,"watermarkThrough":%d,"completeThrough":%d,
                 "completeness":"completeThrough","admissionFloor":1,"sourceContractViolated":false,"missingRanges":[]}
                """.formatted(observed, watermark, watermark)), "Recovered progress");
        for (String field : List.of("goals", "total")) {
            equal(state.at("/status/fields/" + field + "/facts"), JSON.readTree("""
                    {"minimumBirthSequence":%d,"retainedCount":%d,"activeCount":%d}
                    """.formatted(floor, retained, active)), "Fact retention status");
            require(state.at("/status/fields/" + field + "/receivedAtMillis").isNull(), "Unexpected host time evidence");
        }
        require(state.at("/status/fields/note/facts").isMissingNode(), "Ordinary field gained fact metadata");
    }

    private static PublicationReceipt accepted(long sequence, long version) {
        return new PublicationReceipt("committed", "sqlite", STREAM, sequence, version, List.of("ledger"),
                List.of(new PublicationReceipt.Target("ledger", "item", "accepted", null,
                        List.of("goals", "total"), ACCEPTED_FIELDS)));
    }

    private static FactRetirementReceipt retired(String status, long floor, long version, boolean changed) {
        return new FactRetirementReceipt("factRetirement", status, null,
                new FactRetirementReceipt.Control("ledger", "item", List.of("goals", "total"), floor),
                version, Map.of("goals", floor, "total", floor), changed ? List.of("ledger") : List.of());
    }

    private static void duplicateCreate(EmbeddedRuntime runtime) {
        equal(runtime.publish(fact(1, 1, 1, "create", "0.1")), new PublicationReceipt("duplicate", "alreadyCommitted",
                STREAM, 1L, 1L, List.of(), accepted(1, 1).targets()), "Retained original publication receipt");
    }

    private static String fact(long sequence, long birth, long revision, String operation, String amount) {
        return """
                {"sourceId":"feed","epoch":"v1","sourceEntityId":"source-item","publicationSequence":%d,
                 "type":"goal","fact":{"birthSequence":%d,"revision":%d,"operation":"%s"},"payload":%s}
                """.formatted(sequence, birth, revision, operation, amount == null ? "{}" : "{\"amount\":" + amount + "}");
    }

    private static String progress(long through) {
        return "{\"sourceId\":\"feed\",\"epoch\":\"v1\",\"sourceEntityId\":\"source-item\",\"throughSequence\":" + through + "}";
    }

    private static String retirement(long floor) {
        return "{\"viewId\":\"ledger\",\"entityId\":\"item\",\"fields\":[\"total\",\"goals\"],\"minimumBirthSequence\":" + floor + "}";
    }

    private static JsonNode snapshot(EmbeddedRuntime runtime) { return JSON.readTree(runtime.snapshot("ledger", "item").orElseThrow().json()); }

    private static void equal(Object actual, Object expected, String description) {
        if (!actual.equals(expected)) throw new AssertionError(description + ": " + actual + " != " + expected);
    }

    private static void require(boolean condition, String description) {
        if (!condition) throw new AssertionError(description);
    }
}
