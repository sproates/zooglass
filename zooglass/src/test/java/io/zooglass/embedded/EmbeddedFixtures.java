package io.zooglass.embedded;

final class EmbeddedFixtures {
    private EmbeddedFixtures() {}

    static String configuration(String storage) {
        return """
                {"contractVersion":2,"storage":"%s","maxStreams":10,"identityWindow":10,
                 "maxHistoryEntries":3,"sources":[{"id":"feed","epoch":"v1"}],
                 "views":[{"id":"view","fields":{
                   "value":{"sourceId":"feed","type":"reading","mode":"latestBySequence"}}}]}
                """.formatted(storage);
    }

    static String publication(long sequence, String payload) {
        return """
                {"sourceId":"feed","epoch":"v1","sourceEntityId":"item","publicationSequence":%d,
                 "type":"reading","payload":%s}
                """.formatted(sequence, payload);
    }
}
