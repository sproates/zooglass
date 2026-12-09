package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;
import io.zooglass.ZooGlassApplication;
import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.ViewRegistrationResult;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import tools.jackson.databind.json.JsonMapper;

@Timeout(60)
class EmbeddedRegistrationServiceParityTest {
    private static final JsonMapper JSON = new JsonMapper();
    private static final String VIEW = """
            {"id":"added","fields":{"position":{"sourceId":"fleet","type":"position","mode":"latestBySequence"}}}
            """;
    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void realServiceRegistrationAndInputsMatchEmbeddedSemantics(String storage) throws Exception {
        var base = IdentityFixtures.configuration(20, 20, 20);
        String document = JSON.writeValueAsString(new RuntimeConfiguration(2, storage, 20, 20, 20,
                base.sources(), base.views()));
        var file = directory.resolve("configuration.json");
        Files.writeString(file, document);
        var options = storage.equals("sqlite")
                ? EmbeddedOptions.sqlite(directory.resolve("embedded.sqlite"), 1) : EmbeddedOptions.memory(1);
        try (var service = new SpringApplicationBuilder(ZooGlassApplication.class).run(
                "--server.port=0", "--spring.main.banner-mode=off", "--zooglass.config=" + file.toUri(),
                "--zooglass.database=" + directory.resolve("service.sqlite"));
                var runtime = EmbeddedRuntime.open(document, options); var http = HttpClient.newHttpClient()) {
            int port = ((WebServerApplicationContext) service).getWebServer().getPort();
            try (var source = new PublicationTestClient(http, port)) {
                String first = IdentityFixtures.envelope(1, "{\"speed\":11}");
                assertThat(source.send(first)).isEqualTo(JSON.readTree(JSON.writeValueAsString(runtime.publish(first))));
                assertThat(define(http, port, VIEW)).isEqualTo(201);
                assertThat(runtime.registerView(VIEW)).isEqualTo(ViewRegistrationResult.REGISTERED);
                assertThat(define(http, port, VIEW)).isEqualTo(409);
                assertThat(runtime.registerView(VIEW)).isEqualTo(ViewRegistrationResult.UNCHANGED);
                assertThat(define(http, port, VIEW.replace("latestBySequence", "arrival"))).isEqualTo(409);
                assertThat(runtime.registerView(VIEW.replace("latestBySequence", "arrival")))
                        .isEqualTo(ViewRegistrationResult.CONFLICT);
                assertThat(define(http, port, VIEW.replace("fleet", "missing"))).isEqualTo(400);
                var baseline = JSON.readTree(runtime.snapshot("added", "car").orElseThrow().json());
                assertThat(baseline.path("data")).isEmpty();
                assertThat(read(http, port)).isEqualTo(baseline);
                for (String input : new String[]{first, IdentityFixtures.envelope(2, "{\"speed\":22}")}) {
                    assertThat(source.send(input)).isEqualTo(JSON.readTree(JSON.writeValueAsString(runtime.publish(input))));
                    assertThat(read(http, port)).isEqualTo(JSON.readTree(runtime.snapshot("added", "car").orElseThrow().json()));
                }
                assertThat(read(http, port).at("/data/position/speed").intValue()).isEqualTo(22);
                assertThat(read(http, port).path("version").longValue()).isEqualTo(2);
            }
        }
    }

    private static int define(HttpClient http, int port, String body) throws Exception {
        return http.send(HttpRequest.newBuilder(URI.create("http://localhost:" + port + "/views"))
                .timeout(Duration.ofSeconds(10)).header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(body)).build(), HttpResponse.BodyHandlers.ofString()).statusCode();
    }

    private static tools.jackson.databind.JsonNode read(HttpClient http, int port) throws Exception {
        var response = http.send(HttpRequest.newBuilder(URI.create("http://localhost:" + port + "/views/added/car"))
                .timeout(Duration.ofSeconds(10)).build(), HttpResponse.BodyHandlers.ofString());
        assertThat(response.statusCode()).isEqualTo(200);
        return JSON.readTree(response.body());
    }
}
