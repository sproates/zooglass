package io.zooglass.runtime;

import static io.zooglass.runtime.IdentityFixtures.envelope;
import static org.assertj.core.api.Assertions.assertThat;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.json.JsonMapper;

// Distinct context identity keeps this boundary probe out of other tests' finite stream budget.
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {"zooglass.config=classpath:runtime-views-test.json",
                "spring.application.name=wrapped-depth-test"})
class ServiceJsonFunctionalTests {
    @LocalServerPort private int port;
    @Autowired private ObjectMapper serviceJson;
    private static final JsonMapper JSON = new JsonMapper();

    @Test
    void httpSnapshotsRetainTheAcceptedPublicationDepthInsideResponseWrappers() throws Exception {
        int inputDepth = tools.jackson.core.StreamReadConstraints.defaults().getMaxNestingDepth();
        assertThat(serviceJson.tokenStreamFactory().streamWriteConstraints().getMaxNestingDepth())
                .isEqualTo(inputDepth + 32);
        String payload = "{\"nested\":" + "[".repeat(inputDepth - 2) + "0"
                + "]".repeat(inputDepth - 2) + "}";
        try (var http = HttpClient.newHttpClient();
                var source = new PublicationTestClient(http, port)) {
            String input = envelope(1, payload).replace("\"car\"", "\"deep\"");
            PublicationJson.parse(input);
            var receipt = source.send(input);
            assertThat(receipt.path("status").asText()).as(receipt.toString()).isEqualTo("applied");
            var response = http.send(HttpRequest.newBuilder(URI.create("http://localhost:" + port + "/views/history/deep")).GET().build(),
                    HttpResponse.BodyHandlers.ofString());
            assertThat(response.statusCode()).isEqualTo(200);
            var factory = tools.jackson.core.json.JsonFactory.builder()
                    .streamReadConstraints(tools.jackson.core.StreamReadConstraints.builder()
                            .maxNestingDepth(inputDepth + 32).build()).build();
            var snapshot = new JsonMapper(factory).readTree(response.body());
            assertThat(snapshot.at("/data/position/0")).isEqualTo(JSON.readTree(payload));
        }
    }

}
