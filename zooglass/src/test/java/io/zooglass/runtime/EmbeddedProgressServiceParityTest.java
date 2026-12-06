package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;

import io.zooglass.ZooGlassApplication;
import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.ProgressReceipt;
import io.zooglass.embedded.PublicationReceipt;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

/** Compares the public embedded API with real service sockets and independent expected outcomes. */
@Timeout(60)
class EmbeddedProgressServiceParityTest {
    private static final JsonMapper JSON = new JsonMapper();
    private static final List<Step> STEPS = List.of(
            new Step(false, 0, 1), new Step(false, 1, 2), new Step(true, 0, 3),
            new Step(false, 2, 4), new Step(false, 3, 5), new Step(false, 4, 6),
            new Step(false, 5, 7), new Step(true, 1, 8), new Step(false, 6, 9),
            new Step(true, 2, 10));
    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void exampleProgressReceiptsAndSnapshotsMatchServiceAndIndependentExpectations(String storage) throws Exception {
        Path example = Path.of("../examples/embedded-progress");
        var configuration = (ObjectNode) JSON.readTree(Files.readString(example.resolve("configuration.json")));
        configuration.put("storage", storage);
        String document = JSON.writeValueAsString(configuration);
        var publications = JSON.readTree(Files.readString(example.resolve("publications.json")));
        var controls = JSON.readTree(Files.readString(example.resolve("controls.json")));
        Path file = directory.resolve("configuration.json");
        Files.writeString(file, document);
        var options = storage.equals("sqlite")
                ? EmbeddedOptions.sqlite(directory.resolve("embedded.sqlite"), 1) : EmbeddedOptions.memory(1);
        try (var service = new SpringApplicationBuilder(ZooGlassApplication.class).run(
                    "--server.port=0", "--spring.main.banner-mode=off", "--zooglass.config=" + file.toUri(),
                    "--zooglass.database=" + directory.resolve("service.sqlite"));
                var runtime = EmbeddedRuntime.open(document, options);
                var http = HttpClient.newHttpClient()) {
            int port = ((WebServerApplicationContext) service).getWebServer().getPort();
            try (var source = new PublicationTestClient(http, port);
                    var progress = new PublicationTestClient(http, port, "/progress")) {
                assertSnapshotParity(runtime, http, port);
                for (var step : STEPS) {
                    String input = JSON.writeValueAsString((step.control ? controls : publications).get(step.index));
                    if (step.control) {
                        var expected = expectedControl(storage, step.index);
                        assertThat(runtime.advanceProgress(input)).isEqualTo(expected);
                        assertThat(progress.send(input)).isEqualTo(wire(expected));
                    } else {
                        var expected = expectedPublication(storage, step.index);
                        assertThat(runtime.publish(input)).isEqualTo(expected);
                        assertThat(source.send(input)).isEqualTo(wire(expected));
                    }
                    assertSnapshotParity(runtime, http, port);
                    assertIndependentState(runtime, step.version);
                }
                var gap = snapshot(runtime, "car-gap");
                var complete = snapshot(runtime, "car-complete");
                for (int index = 0; index < 3; index++) {
                    var original = expectedControl(storage, index);
                    var expected = new ProgressReceipt("watermark", "duplicate",
                            storage.equals("sqlite") ? "alreadyCommitted" : "alreadyApplied",
                            original.stream(), original.throughSequence(), original.version(), List.of());
                    String input = JSON.writeValueAsString(controls.get(index));
                    assertThat(runtime.advanceProgress(input)).isEqualTo(expected);
                    assertThat(progress.send(input)).isEqualTo(wire(expected));
                    assertSnapshotParity(runtime, http, port);
                }
                for (int index = 0; index < 3; index++) {
                    var original = expectedControl(storage, index);
                    long boundary = index == 2 ? 39 : 41;
                    var rejected = new ProgressReceipt("watermark", "rejected",
                            index == 2 ? "invalidProgress" : "backwardsWatermark",
                            original.stream(), boundary, 10L, List.of());
                    var lower = (ObjectNode) controls.get(index).deepCopy();
                    lower.put("throughSequence", boundary);
                    String input = JSON.writeValueAsString(lower);
                    assertThat(runtime.advanceProgress(input)).isEqualTo(rejected);
                    assertThat(progress.send(input)).isEqualTo(wire(rejected));
                    assertSnapshotParity(runtime, http, port);
                }
                assertThat(snapshot(runtime, "car-gap")).isEqualTo(gap);
                assertThat(snapshot(runtime, "car-complete")).isEqualTo(complete);
            }
        }
    }

    private static PublicationReceipt expectedPublication(String storage, int index) {
        long sequence = List.of(40L, 42L, 41L, 40L, 41L, 42L, 40L).get(index);
        long version = List.of(1L, 2L, 4L, 5L, 6L, 7L, 9L).get(index);
        String entity = index < 3 ? "car-gap" : "car-complete";
        String source = index == 6 ? "depot" : "fleet";
        List<String> changed = index == 6 ? List.of("depot") : index == 2 ? List.of("accept") : List.of("accept", "reject");
        var fields = index == 6 ? List.of(new PublicationReceipt.Field("depot", "accepted", null, true))
                : List.of(new PublicationReceipt.Field("accept", "accepted", null, true),
                        new PublicationReceipt.Field("reject", index == 2 ? "rejected" : "accepted",
                                index == 2 ? "behindWatermark" : null, index != 2));
        var target = new PublicationReceipt.Target("positions", entity, "accepted", null, changed, fields);
        return new PublicationReceipt(storage.equals("sqlite") ? "committed" : "applied", storage,
                new PublicationReceipt.Stream(source, "v1", entity), sequence, version,
                List.of("positions"), List.of(target));
    }

    private static ProgressReceipt expectedControl(String storage, int index) {
        return new ProgressReceipt("watermark", storage.equals("sqlite") ? "committed" : "applied", storage,
                new PublicationReceipt.Stream(index == 2 ? "depot" : "fleet", "v1", index == 0 ? "car-gap" : "car-complete"),
                index == 2 ? 40L : 42L, List.of(3L, 8L, 10L).get(index), List.of("positions"));
    }

    private static void assertIndependentState(EmbeddedRuntime runtime, long step) {
        var gap = snapshot(runtime, "car-gap");
        assertThat(gap.path("version").longValue()).isEqualTo(Math.min(step, 4));
        assertThat(gap.at("/publicationSequences/accept"))
                .isEqualTo(JSON.readTree(step == 1 ? "[40]" : step < 4 ? "[40,42]" : "[40,41,42]"));
        assertThat(gap.at("/publicationSequences/reject"))
                .isEqualTo(JSON.readTree(step == 1 ? "[40]" : "[40,42]"));
        var gapInput = gap.at("/status/inputs/fleet");
        assertThat(gapInput.path("completeness").asText())
                .isEqualTo(step < 3 ? "unknown" : step == 3 ? "incomplete" : "violated");
        assertThat(gapInput.path("sourceContractViolated").booleanValue()).isEqualTo(step >= 4);
        assertThat(gapInput.path("completeThrough").isNull()).isTrue();
        String missing = step == 2 ? "[{\"from\":41,\"through\":41,\"status\":\"provisional\"}]"
                : step == 3 ? "[{\"from\":41,\"through\":41,\"status\":\"confirmed\"}]" : "[]";
        assertThat(gapInput.path("missingRanges")).isEqualTo(JSON.readTree(missing));
        assertThat(gap.path("data")).isEqualTo(JSON.readTree(step == 1
                ? "{\"accept\":[{\"speed\":40}],\"reject\":[{\"speed\":40}]}"
                : step < 4 ? "{\"accept\":[{\"speed\":40},{\"speed\":42}],\"reject\":[{\"speed\":40},{\"speed\":42}]}"
                : "{\"accept\":[{\"speed\":40},{\"speed\":41},{\"speed\":42}],\"reject\":[{\"speed\":40},{\"speed\":42}]}"));

        var complete = snapshot(runtime, "car-complete");
        assertThat(complete.path("version").longValue()).isEqualTo(step < 5 ? 0 : step);
        var fleet = complete.at("/status/inputs/fleet");
        var depot = complete.at("/status/inputs/depot");
        assertThat(fleet.path("completeness").asText()).isEqualTo(step < 8 ? "unknown" : "completeThrough");
        assertThat(depot.path("completeness").asText()).isEqualTo(step < 10 ? "unknown" : "completeThrough");
        if (step >= 8) assertThat(fleet.path("completeThrough").longValue()).isEqualTo(42);
        else assertThat(fleet.path("completeThrough").isNull()).isTrue();
        if (step == 10) assertThat(depot.path("completeThrough").longValue()).isEqualTo(40);
        else assertThat(depot.path("completeThrough").isNull()).isTrue();
        assertThat(fleet.path("sourceContractViolated").booleanValue()).isFalse();
        assertThat(depot.path("sourceContractViolated").booleanValue()).isFalse();
        assertThat(fleet.path("missingRanges")).isEmpty();
        assertThat(depot.path("missingRanges")).isEmpty();
        if (step >= 9) {
            assertThat(complete.path("data")).isEqualTo(JSON.readTree("""
                    {"accept":[{"speed":40},{"speed":41},{"speed":42}],
                     "reject":[{"speed":40},{"speed":41},{"speed":42}],"depot":{"speed":7}}
                    """));
            assertThat(complete.at("/status/publication").asText()).isEqualTo("ready");
        }
    }

    private static JsonNode wire(Object value) { return JSON.readTree(JSON.writeValueAsString(value)); }

    private static JsonNode snapshot(EmbeddedRuntime runtime, String entity) {
        return JSON.readTree(runtime.snapshot("positions", entity).orElseThrow().json());
    }

    private static void assertSnapshotParity(EmbeddedRuntime runtime, HttpClient http, int port) throws Exception {
        for (String entity : List.of("car-gap", "car-complete")) {
            var response = http.send(HttpRequest.newBuilder(URI.create("http://localhost:" + port + "/views/positions/" + entity))
                    .timeout(Duration.ofSeconds(5)).GET().build(), HttpResponse.BodyHandlers.ofString());
            assertThat(response.statusCode()).isEqualTo(200);
            assertThat(JSON.readTree(response.body())).isEqualTo(snapshot(runtime, entity));
        }
    }

    private record Step(boolean control, int index, long version) {}
}
