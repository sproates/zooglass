package io.zooglass.embedded;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** JSON inputs and public snapshot reads; no internal runtime construction. */
final class EmbeddedProgressFixtures {
    static final JsonMapper JSON = new JsonMapper();

    private EmbeddedProgressFixtures() {}

    static String configuration(String storage) {
        return """
                {"contractVersion":2,"storage":"%s","maxStreams":10,"identityWindow":10,
                 "maxHistoryEntries":20,"sources":[
                  {"id":"fleet","epoch":"v1","progress":{"mode":"contiguousSequence",
                   "startSequence":40,"maxReceivedRanges":8,"maxMissingRanges":8}},
                  {"id":"shared","epoch":"v1"}],
                 "views":[{"id":"mixed","fields":{
                  "accept":{"sourceId":"fleet","type":"position","mode":"historyBySequence"},
                  "reject":{"sourceId":"fleet","type":"position","mode":"historyBySequence",
                   "late":{"mode":"rejectBehindWatermark"}}}},
                  {"id":"shared","fields":{"position":{
                   "sourceId":"shared","type":"position","mode":"latestBySequence"}}}]}
                """.formatted(storage);
    }

    static String event(long sequence) { return event("fleet", "car", sequence); }

    static String event(String source, String entity, long sequence) {
        return """
                {"sourceId":"%s","epoch":"v1","sourceEntityId":"%s",
                 "publicationSequence":%d,"type":"position","payload":{"speed":12}}
                """.formatted(source, entity, sequence);
    }

    static String control(long through) { return control("fleet", "car", through); }

    static String control(String source, String entity, long through) {
        return """
                {"sourceId":"%s","epoch":"v1","sourceEntityId":"%s","throughSequence":%d}
                """.formatted(source, entity, through);
    }

    static JsonNode snapshot(EmbeddedRuntime runtime) { return snapshot(runtime, "mixed", "car"); }

    static JsonNode snapshot(EmbeddedRuntime runtime, String view, String entity) {
        return JSON.readTree(runtime.snapshot(view, entity).orElseThrow().json());
    }

    static JsonNode input(EmbeddedRuntime runtime) {
        return snapshot(runtime).at("/status/inputs/fleet");
    }
}
