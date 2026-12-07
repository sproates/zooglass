package io.zooglass.embedded;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Public JSON inputs only; expected results are asserted independently in each test. */
final class EmbeddedFactFixtures {
    static final JsonMapper JSON = new JsonMapper();

    private EmbeddedFactFixtures() {}

    static String configuration(String storage, int capacity) {
        return """
                {"contractVersion":2,"storage":"%s","maxStreams":10,"identityWindow":20,
                 "maxHistoryEntries":20,"sources":[{"id":"match","epoch":"v1"}],
                 "views":[%s,%s]}
                """.formatted(storage, view("original", "firstFact", capacity), view("corrected", "latestFactRevision", capacity));
    }

    private static String view(String id, String policy, int capacity) {
        String facts = "\"facts\":{\"revision\":\"%s\",\"maxRetainedFacts\":%d,\"minimumBirthSequence\":1}"
                .formatted(policy, capacity);
        return """
                {"id":"%s","fields":{
                 "goals":{"sourceId":"match","type":"goal","mode":"activeFacts",%s},
                 "score":{"sourceId":"match","type":"goal","mode":"sumActiveFacts","property":"points",%s}}}
                """.formatted(id, facts, facts);
    }

    static String event(long publication, long birth, long revision, String operation, String payload) {
        return """
                {"sourceId":"match","epoch":"v1","sourceEntityId":"game","publicationSequence":%d,
                 "type":"goal","fact":{"birthSequence":%d,"revision":%d,"operation":"%s"},"payload":%s}
                """.formatted(publication, birth, revision, operation, payload);
    }

    static String points(long publication, long birth, long revision, String number) {
        return event(publication, birth, revision, revision == 1 ? "create" : "revise", "{\"points\":" + number + "}");
    }

    static String retire(String view, long floor) { return retire(view, "[\"score\",\"goals\"]", floor); }

    static String retire(String view, String fields, long floor) {
        return """
                {"viewId":"%s","entityId":"game","fields":%s,"minimumBirthSequence":%d}
                """.formatted(view, fields, floor);
    }

    static JsonNode snapshot(EmbeddedRuntime runtime, String view) {
        return JSON.readTree(runtime.snapshot(view, "game").orElseThrow().json());
    }
}
