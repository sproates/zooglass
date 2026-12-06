package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;

import io.zooglass.ZooGlassApplication;
import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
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

/** Starts the ordinary HTTP/WebSocket service from prepared test classes; never invokes a build. */
@Timeout(60)
class EmbeddedServiceParityTest {
    private static final JsonMapper JSON = new JsonMapper();
    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void exampleReceiptsAndPublicSnapshotsMatchTheServiceAndIndependentExpectations(String storage) throws Exception {
        Path example = Path.of("../examples/embedded-orders");
        var configuration = JSON.readTree(Files.readString(example.resolve("configuration.json")));
        var expanded = (tools.jackson.databind.node.ObjectNode) configuration;
        expanded.put("storage", storage);
        String document = JSON.writeValueAsString(expanded);
        var inputs = JSON.readTree(Files.readString(example.resolve("publications.json")));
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
            try (var source = new PublicationTestClient(http, port)) {
                for (int index = 0; index < 3; index++) {
                    String input = JSON.writeValueAsString(inputs.get(index));
                    var expected = expected(storage, index);
                    var embedded = runtime.publish(input);
                    assertThat(embedded).isEqualTo(expected);
                    var wire = source.send(input);
                    assertThat(wire).isEqualTo(JSON.readTree(JSON.writeValueAsString(expected)));
                    for (var key : List.of(List.of("summary", "order-100"),
                            List.of("payment-details", "payment-500"),
                            List.of("payment-details", "unmapped-payment"))) {
                        var state = JSON.readTree(runtime.snapshot(key.getFirst(), key.getLast()).orElseThrow().json());
                        assertThat(read(http, port, key.getFirst(), key.getLast())).isEqualTo(state);
                    }
                    var summary = JSON.readTree(runtime.snapshot("summary", "order-100").orElseThrow().json());
                    assertThat(summary.path("version").longValue()).isEqualTo(index == 0 ? 1 : 2);
                    assertThat(summary.at("/status/publication").asText()).isEqualTo(index == 0 ? "waiting" : "ready");
                    assertThat(summary.path("data")).isEqualTo(JSON.readTree(index == 0 ? "{}"
                            : "{\"order\":{\"total\":19.95},\"payment\":{\"paid\":19.95}}"));
                }
                var detail = JSON.readTree(runtime.snapshot("payment-details", "unmapped-payment").orElseThrow().json());
                assertThat(detail.path("version").longValue()).isEqualTo(3);
                assertThat(detail.path("data")).isEqualTo(JSON.readTree("{\"payment\":{\"paid\":7}}"));
                String retry = JSON.writeValueAsString(inputs.get(2));
                var duplicate = runtime.publish(retry);
                assertThat(duplicate.status()).isEqualTo("duplicate");
                assertThat(duplicate.reason()).isEqualTo(storage.equals("sqlite") ? "alreadyCommitted" : "alreadyApplied");
                assertThat(duplicate.version()).isEqualTo(3L);
                assertThat(duplicate.targets()).isEqualTo(expected(storage, 2).targets());
                assertThat(duplicate.changedViews()).isEmpty();
                assertThat(source.send(retry)).isEqualTo(JSON.readTree(JSON.writeValueAsString(duplicate)));
            }
        }
    }

    private static PublicationReceipt expected(String storage, int index) {
        var targets = switch (index) {
            case 0 -> List.of(new PublicationReceipt.Target("summary", "order-100", "accepted", null, List.of(),
                    List.of(new PublicationReceipt.Field("order", "accepted", null, false))));
            case 1 -> List.of(
                    new PublicationReceipt.Target("summary", "order-100", "accepted", null, List.of("order", "payment"),
                            List.of(new PublicationReceipt.Field("payment", "accepted", null, true))),
                    accepted("payment-details", "payment-500"));
            case 2 -> List.of(new PublicationReceipt.Target("summary", null, "rejected", "unknownEntityMapping", List.of(), List.of()),
                    accepted("payment-details", "unmapped-payment"));
            default -> throw new AssertionError(index);
        };
        return new PublicationReceipt(storage.equals("sqlite") ? "committed" : "applied", storage,
                new PublicationReceipt.Stream(index == 0 ? "orders" : "payments", "example-1",
                        List.of("order-100", "payment-500", "unmapped-payment").get(index)),
                1L, (long) index + 1,
                index == 0 ? List.of("summary") : index == 1 ? List.of("summary", "payment-details") : List.of("payment-details"), targets);
    }

    private static PublicationReceipt.Target accepted(String view, String entity) {
        return new PublicationReceipt.Target(view, entity, "accepted", null, List.of("payment"),
                List.of(new PublicationReceipt.Field("payment", "accepted", null, true)));
    }

    private static JsonNode read(HttpClient http, int port, String view, String entity) throws Exception {
        var response = http.send(HttpRequest.newBuilder(URI.create("http://localhost:" + port + "/views/" + view + "/" + entity))
                .timeout(Duration.ofSeconds(5)).GET().build(), HttpResponse.BodyHandlers.ofString());
        assertThat(response.statusCode()).isEqualTo(200);
        return JSON.readTree(response.body());
    }
}
