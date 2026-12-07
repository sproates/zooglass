package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;

import io.zooglass.ZooGlassApplication;
import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.FactRetirementReceipt;
import io.zooglass.embedded.PublicationReceipt;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

/** Shares example inputs only; receipt and projected-state expectations are independent literals. */
@Timeout(60)
class EmbeddedFactServiceParityTest {
    private static final JsonMapper JSON = new JsonMapper();
    private static final String FIRST = "{\"birthSequence\":1,\"revision\":1,\"payload\":{\"points\":0.1}}";
    private static final String SECOND = "{\"birthSequence\":2,\"revision\":1,\"payload\":{\"points\":0.2}}";
    private static final List<ExpectedState> CORRECTED = List.of(
            new ExpectedState("[" + FIRST + "]", "0.1", 1, 1, 1),
            new ExpectedState("[" + FIRST + "," + SECOND + "]", "0.3", 2, 2, 1),
            new ExpectedState("[{\"birthSequence\":1,\"revision\":2,\"payload\":{\"points\":0.125}}," + SECOND + "]", "0.325", 2, 2, 1),
            new ExpectedState("[" + SECOND + "]", "0.2", 2, 1, 1),
            new ExpectedState("[{\"birthSequence\":1,\"revision\":4,\"payload\":{\"points\":0.3}}," + SECOND + "]", "0.5", 2, 2, 1),
            new ExpectedState("[" + SECOND + "]", "0.2", 1, 1, 2));
    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void factCorrectionsRetirementAndHistoricalRetriesMatchTheServiceAndLiteralExpectations(String storage) throws Exception {
        Path example = Path.of("../examples/embedded-facts");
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
                    var retirement = new PublicationTestClient(http, port, "/facts/retire")) {
                assertSnapshots(runtime, http, port, 0);
                for (int index = 0; index < 5; index++) {
                    String input = JSON.writeValueAsString(publications.get(index));
                    var expected = expectedPublication(storage, index);
                    assertThat(runtime.publish(input)).isEqualTo(expected);
                    assertThat(source.send(input)).isEqualTo(wire(expected));
                    assertSnapshots(runtime, http, port, index + 1);
                }
                String control = JSON.writeValueAsString(controls.get(0));
                var canonical = new FactRetirementReceipt.Control("corrected", "game", List.of("goals", "score"), 2);
                var committed = new FactRetirementReceipt("factRetirement",
                        storage.equals("sqlite") ? "committed" : "applied", null, canonical, 6L,
                        Map.of("goals", 2L, "score", 2L), List.of("corrected"));
                assertThat(runtime.retireFacts(control)).isEqualTo(committed);
                assertThat(retirement.send(control)).isEqualTo(wire(committed));
                assertSnapshots(runtime, http, port, 6);

                // The retained create receipt describes its original targets without restoring retired state.
                var original = expectedPublication(storage, 0);
                var duplicate = new PublicationReceipt("duplicate",
                        storage.equals("sqlite") ? "alreadyCommitted" : "alreadyApplied", original.stream(),
                        1L, 1L, List.of(), original.targets());
                String retry = JSON.writeValueAsString(publications.get(0));
                assertThat(runtime.publish(retry)).isEqualTo(duplicate);
                assertThat(source.send(retry)).isEqualTo(wire(duplicate));
                assertSnapshots(runtime, http, port, 6);

                var unchanged = new FactRetirementReceipt("factRetirement", "unchanged", null, canonical,
                        6L, Map.of("goals", 2L, "score", 2L), List.of());
                assertThat(runtime.retireFacts(control)).isEqualTo(unchanged);
                assertThat(retirement.send(control)).isEqualTo(wire(unchanged));
                assertSnapshots(runtime, http, port, 6);
                String lower = JSON.writeValueAsString(controls.get(1));
                var backwards = new FactRetirementReceipt("factRetirement", "rejected", "backwardsFactFloor",
                        new FactRetirementReceipt.Control("corrected", "game", List.of("goals", "score"), 1),
                        6L, Map.of(), List.of());
                assertThat(runtime.retireFacts(lower)).isEqualTo(backwards);
                assertThat(retirement.send(lower)).isEqualTo(wire(backwards));
                assertSnapshots(runtime, http, port, 6);

                var malformed = new FactRetirementReceipt("factRetirement", "rejected", "invalidFactRetirement",
                        null, null, Map.of(), List.of());
                assertThat(runtime.retireFacts("{}")).isEqualTo(malformed);
                assertThat(retirement.send("{}")).isEqualTo(wire(malformed));
                assertSnapshots(runtime, http, port, 6);
            }
        }
    }

    private static PublicationReceipt expectedPublication(String storage, int index) {
        var targets = index < 2 ? List.of(accepted("original"), accepted("corrected"))
                : List.of(new PublicationReceipt.Target("original", "game", "rejected", "factImmutable", List.of(),
                        List.of(new PublicationReceipt.Field("goals", "rejected", "factImmutable", false),
                                new PublicationReceipt.Field("score", "rejected", "factImmutable", false))),
                        accepted("corrected"));
        return new PublicationReceipt(storage.equals("sqlite") ? "committed" : "applied", storage,
                new PublicationReceipt.Stream("match", "v1", "game"), (long) index + 1, (long) index + 1,
                index < 2 ? List.of("original", "corrected") : List.of("corrected"), targets);
    }

    private static PublicationReceipt.Target accepted(String view) {
        return new PublicationReceipt.Target(view, "game", "accepted", null, List.of("goals", "score"),
                List.of(new PublicationReceipt.Field("goals", "accepted", null, true),
                        new PublicationReceipt.Field("score", "accepted", null, true)));
    }

    private static void assertSnapshots(EmbeddedRuntime runtime, HttpClient http, int port, int step) throws Exception {
        for (String view : List.of("original", "corrected")) {
            var embedded = JSON.readTree(runtime.snapshot(view, "game").orElseThrow().json());
            var response = http.send(HttpRequest.newBuilder(URI.create("http://localhost:" + port + "/views/" + view + "/game"))
                    .timeout(Duration.ofSeconds(5)).GET().build(), HttpResponse.BodyHandlers.ofString());
            assertThat(response.statusCode()).isEqualTo(200);
            var standalone = JSON.readTree(response.body());
            // Both paths must satisfy the independent oracle, not merely agree with each other.
            assertState(embedded, view, step);
            assertState(standalone, view, step);
            assertThat(standalone).isEqualTo(embedded);
        }
    }

    private static void assertState(JsonNode snapshot, String view, int step) {
        if (step == 0) {
            assertThat(snapshot.path("version").longValue()).isZero();
            assertThat(snapshot.path("data")).isEmpty();
            assertThat(snapshot.at("/status/inputs/match/state").asText()).isEqualTo("notObserved");
            return;
        }
        boolean corrected = view.equals("corrected");
        var expected = corrected ? CORRECTED.get(step - 1) : CORRECTED.get(Math.min(step, 2) - 1);
        assertThat(snapshot.path("version").longValue()).isEqualTo(corrected ? step : Math.min(step, 2));
        assertThat(snapshot.path("data")).isEqualTo(JSON.readTree(
                "{\"goals\":" + expected.goals + ",\"score\":" + expected.score + "}"));
        assertThat(snapshot.at("/data/score").decimalValue()).isEqualByComparingTo(expected.score);
        assertThat(snapshot.at("/status/publication").asText()).isEqualTo("ready");
        assertThat(snapshot.at("/status/inputs/match/state").asText()).isEqualTo("observed");
        for (String field : List.of("goals", "score")) {
            var facts = snapshot.at("/status/fields/" + field + "/facts");
            assertThat(facts.path("retainedCount").longValue()).isEqualTo(expected.retained);
            assertThat(facts.path("activeCount").longValue()).isEqualTo(expected.active);
            assertThat(facts.path("minimumBirthSequence").longValue()).isEqualTo(expected.floor);
        }
    }

    private static JsonNode wire(Object value) { return JSON.readTree(JSON.writeValueAsString(value)); }

    private record ExpectedState(String goals, String score, long retained, long active, long floor) {}
}
