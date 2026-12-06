package example;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.ProgressReceipt;
import io.zooglass.embedded.PublicationReceipt;
import io.zooglass.embedded.PublicationReceipt.Field;
import io.zooglass.embedded.PublicationReceipt.Stream;
import io.zooglass.embedded.PublicationReceipt.Target;
import tools.jackson.core.StreamReadFeature;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;

/** A fixed walkthrough using only the public embedded API and an application-owned JSON parser. */
public final class EmbeddedProgress {
    private static final JsonMapper JSON = JsonMapper.builder()
            .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
            .build();
    private static final List<String> VIEW = List.of("positions");

    public static void main(String[] args) throws Exception {
        if (args.length != 5 || !(args[4].equals("create") || args[4].equals("reopen"))) {
            throw new IllegalArgumentException(
                    "Expected configuration.json publications.json controls.json DATABASE create|reopen");
        }
        String configuration = Files.readString(Path.of(args[0]));
        var publications = inputs(Path.of(args[1]), 7);
        var controls = inputs(Path.of(args[2]), 3);
        Path database = Path.of(args[3]);
        if (args[4].equals("create")) {
            Files.createFile(database); // Atomically refuse another walkthrough's state.
        } else {
            // Resolve existing state before opening: a missing database must never become a new run.
            database = database.toRealPath();
            check(Files.isRegularFile(database), "Expected an existing SQLite file");
        }
        try (var runtime = EmbeddedRuntime.open(configuration, EmbeddedOptions.sqlite(database, 2))) {
            if (args[4].equals("create")) create(runtime, publications, controls);
            else reopen(runtime, controls);
        }
        System.out.println("Embedded progress " + args[4] + " passed");
    }

    private static void create(EmbeddedRuntime runtime, List<String> publications, List<String> controls) {
        publish(runtime, publications.get(0), "fleet", "car-gap", 40, 1, false);
        publish(runtime, publications.get(1), "fleet", "car-gap", 42, 2, false);
        gap(runtime, "provisional");
        advance(runtime, controls.get(0), "fleet", "car-gap", 42, 3);
        gap(runtime, "confirmed");
        System.out.println("car-gap: 41 moved from provisional to confirmed missing");

        publish(runtime, publications.get(2), "fleet", "car-gap", 41, 4, true);
        verifyGap(snapshot(runtime, "car-gap"));
        System.out.println("car-gap: late 41 accepted by one field, rejected by the other; source promise violated");

        publish(runtime, publications.get(3), "fleet", "car-complete", 40, 5, false);
        publish(runtime, publications.get(4), "fleet", "car-complete", 41, 6, false);
        publish(runtime, publications.get(5), "fleet", "car-complete", 42, 7, false);
        advance(runtime, controls.get(1), "fleet", "car-complete", 42, 8);
        var fleetComplete = snapshot(runtime, "car-complete");
        check(fleetComplete.at("/status/inputs/fleet/completeThrough").longValue() == 42,
                "Fleet should be complete through 42");
        check(fleetComplete.at("/status/inputs/depot/state").asText().equals("notObserved"),
                "Fleet progress must not complete the depot source");

        publish(runtime, publications.get(6), "depot", "car-complete", 40, 9, false);
        advance(runtime, controls.get(2), "depot", "car-complete", 40, 10);
        verifyRecovered(runtime);
        System.out.println("car-complete: fleet complete through 42; depot independently complete through 40");
    }

    private static void reopen(EmbeddedRuntime runtime, List<String> controls) throws InterruptedException {
        // Check retained values and status before issuing any operation that could recreate progress.
        verifyRecovered(runtime);
        var gapBefore = snapshot(runtime, "car-gap");
        var completeBefore = snapshot(runtime, "car-complete");
        try (var gap = runtime.subscribe("positions", "car-gap");
                var complete = runtime.subscribe("positions", "car-complete")) {
            equal(JSON.readTree(gap.next(Duration.ZERO).orElseThrow().json()), gapBefore, "Recovered gap baseline");
            equal(JSON.readTree(complete.next(Duration.ZERO).orElseThrow().json()), completeBefore,
                    "Recovered complete baseline");
            retry(runtime, controls.get(0), "fleet", "car-gap", 42, 3);
            retry(runtime, controls.get(1), "fleet", "car-complete", 42, 8);
            retry(runtime, controls.get(2), "depot", "car-complete", 40, 10);
            lower(runtime, controls.get(0), "fleet", "car-gap", 41, "backwardsWatermark");
            lower(runtime, controls.get(1), "fleet", "car-complete", 41, "backwardsWatermark");
            lower(runtime, controls.get(2), "depot", "car-complete", 39, "invalidProgress");
            check(gap.next(Duration.ZERO).isEmpty() && complete.next(Duration.ZERO).isEmpty(),
                    "Retries and rejected controls must not deliver another snapshot");
            equal(snapshot(runtime, "car-gap"), gapBefore, "Retry changed recovered gap state");
            equal(snapshot(runtime, "car-complete"), completeBefore, "Retry changed recovered complete state");
        }
        System.out.println("Recovered before retry: original control versions 3, 8 and 10 retained; no new delivery");
    }

    private static void publish(EmbeddedRuntime runtime, String text, String source, String entity,
            long sequence, long version, boolean late) {
        List<Field> fields = source.equals("depot")
                ? List.of(new Field("depot", "accepted", null, true))
                : List.of(new Field("accept", "accepted", null, true),
                        new Field("reject", late ? "rejected" : "accepted", late ? "behindWatermark" : null, !late));
        var changed = source.equals("depot") ? List.of("depot")
                : late ? List.of("accept") : List.of("accept", "reject");
        var target = new Target("positions", entity, "accepted", null, changed, fields);
        equal(runtime.publish(text), new PublicationReceipt("committed", "sqlite",
                new Stream(source, "v1", entity), sequence, version, VIEW, List.of(target)),
                "Unexpected publication receipt at version " + version);
    }

    private static void advance(EmbeddedRuntime runtime, String text, String source, String entity,
            long boundary, long version) {
        equal(runtime.advanceProgress(text), receipt("committed", "sqlite", source, entity, boundary, version, VIEW),
                "Unexpected advancing control at version " + version);
    }

    private static void retry(EmbeddedRuntime runtime, String text, String source, String entity,
            long boundary, long originalVersion) {
        equal(runtime.advanceProgress(text), receipt("duplicate", "alreadyCommitted", source, entity,
                boundary, originalVersion, List.of()), "Control retry lost its original receipt");
    }

    private static void lower(EmbeddedRuntime runtime, String text, String source, String entity,
            long boundary, String reason) {
        var control = (tools.jackson.databind.node.ObjectNode) JSON.readTree(text);
        control.put("throughSequence", boundary);
        equal(runtime.advanceProgress(JSON.writeValueAsString(control)),
                receipt("rejected", reason, source, entity, boundary, 10, List.of()),
                "Unexpected lower-boundary rejection");
    }

    private static ProgressReceipt receipt(String status, String reason, String source, String entity,
            long boundary, long version, List<String> changedViews) {
        return new ProgressReceipt("watermark", status, reason, new Stream(source, "v1", entity),
                boundary, version, changedViews);
    }

    private static void gap(EmbeddedRuntime runtime, String state) {
        equal(snapshot(runtime, "car-gap").at("/status/inputs/fleet/missingRanges"),
                JSON.readTree("[{\"from\":41,\"through\":41,\"status\":\"" + state + "\"}]"),
                "Unexpected gap classification");
    }

    private static void verifyRecovered(EmbeddedRuntime runtime) {
        verifyGap(snapshot(runtime, "car-gap"));
        var complete = snapshot(runtime, "car-complete");
        check(complete.path("version").longValue() == 10, "Unexpected complete entity version");
        equal(complete.path("data"), JSON.readTree("""
                {"accept":[{"speed":40},{"speed":41},{"speed":42}],"depot":{"speed":7},
                 "reject":[{"speed":40},{"speed":41},{"speed":42}]}
                """), "Recovered complete values");
        progress(complete, "fleet", 42, "completeThrough", 42L, false);
        progress(complete, "depot", 40, "completeThrough", 40L, false);
    }

    private static void verifyGap(JsonNode gap) {
        check(gap.path("version").longValue() == 4, "Unexpected gap entity version");
        equal(gap.path("data"), JSON.readTree("""
                {"accept":[{"speed":40},{"speed":41},{"speed":42}],"reject":[{"speed":40},{"speed":42}]}
                """), "Recovered late-policy values");
        equal(gap.path("publicationSequences"), JSON.readTree("{\"accept\":[40,41,42],\"reject\":[40,42]}"),
                "Recovered publication sequences");
        progress(gap, "fleet", 42, "violated", null, true);
        check(gap.at("/status/inputs/depot/state").asText().equals("notObserved"), "Unseen depot must remain unseen");
    }

    private static void progress(JsonNode snapshot, String source, long boundary,
            String completeness, Long completeThrough, boolean violated) {
        var input = snapshot.at("/status/inputs/" + source);
        check(input.path("watermarkThrough").longValue() == boundary
                        && input.path("completeness").asText().equals(completeness)
                        && input.path("sourceContractViolated").booleanValue() == violated
                        && input.path("missingRanges").isEmpty(), "Unexpected retained progress for " + source);
        if (completeThrough == null) check(input.path("completeThrough").isNull(), "Unexpected complete prefix");
        else check(input.path("completeThrough").longValue() == completeThrough, "Wrong complete prefix");
    }

    private static JsonNode snapshot(EmbeddedRuntime runtime, String entity) {
        return JSON.readTree(runtime.snapshot("positions", entity).orElseThrow().json());
    }

    private static List<String> inputs(Path path, int count) throws Exception {
        var values = JSON.readTree(Files.readString(path));
        check(values.isArray() && values.size() == count, "Unexpected example inputs in " + path);
        var result = new ArrayList<String>();
        for (var value : values) result.add(JSON.writeValueAsString(value));
        return List.copyOf(result);
    }

    private static void equal(Object actual, Object expected, String message) {
        check(expected.equals(actual), message + ": " + actual);
    }

    private static void check(boolean condition, String message) {
        if (!condition) throw new IllegalStateException(message);
    }
}
