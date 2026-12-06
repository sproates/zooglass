package io.zooglass.runtime;

/** Isolated consumer of the packaging proof. These internal classes are not public API. */
public final class PackagingProbe {
    public static void main(String[] args) throws Exception {
        exercise("memory", "", "applied");
        // A new database exercises JDBC discovery, native loading and restart recovery.
        exercise("sqlite", args[0], "committed");
        exercise("sqlite", args[0], "duplicate");
        System.out.println("Isolated Java consumer passed");
    }

    private static void exercise(String storage, String database, String expected) {
        var inspected = ConfigurationInspection.inspect("""
                {"contractVersion":2,"storage":"%s","maxStreams":10,
                 "identityWindow":10,"maxHistoryEntries":10,
                 "sources":[{"id":"orders","epoch":"run"}],
                 "views":[{"id":"summary","fields":{"order":{
                   "sourceId":"orders","type":"created","mode":"latestBySequence"}}}]}
                """.formatted(storage));
        if (!inspected.valid()) throw new AssertionError(inspected.diagnostic());
        try (var runtime = new ViewCoordinator(inspected.configuration(), database)) {
            var input = PublicationJson.parse("""
                    {"sourceId":"orders","epoch":"run","sourceEntityId":"order-1",
                     "publicationSequence":1,"type":"created","payload":{"amount":42}}
                    """);
            var receipt = runtime.apply(input);
            if (!expected.equals(receipt.status())) throw new AssertionError(receipt);
            var snapshot = runtime.projectedSnapshot("summary", "order-1").orElseThrow();
            if (snapshot.version() != 1 || snapshot.data().get("order").path("amount").intValue() != 42) {
                throw new AssertionError("Unexpected projected snapshot");
            }
        }
    }
}
