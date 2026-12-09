package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;
import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.ViewRegistrationResult;
import java.nio.file.Path;
import java.util.List;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.json.JsonMapper;

class EmbeddedRegistrationFactTest {
    private static final JsonMapper JSON = new JsonMapper();
    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void firstFactRegistrationEnablesRevisionAndRetirementOverExistingProgress(String storage) {
        var full = FactFixtures.scores(storage);
        var empty = new RuntimeConfiguration(2, storage, 10, 10, 20, full.sources(), List.of());
        var options = storage.equals("sqlite")
                ? EmbeddedOptions.sqlite(directory.resolve("facts.sqlite"), 1) : EmbeddedOptions.memory(1);
        try (var runtime = EmbeddedRuntime.open(JSON.writeValueAsString(empty), options)) {
            runtime.advanceProgress("""
                    {"sourceId":"match","epoch":"v1","sourceEntityId":"game","throughSequence":1}
                    """);
            for (var view : full.views()) {
                assertThat(runtime.registerView(JSON.writeValueAsString(view))).isEqualTo(ViewRegistrationResult.REGISTERED);
            }
            runtime.publish(JSON.writeValueAsString(FactFixtures.event(2, 2, 1, "create", "{\"points\":3}")));
            runtime.publish(JSON.writeValueAsString(FactFixtures.event(3, 2, 2, "revise", "{\"points\":5}")));
            assertThat(JSON.readTree(runtime.snapshot("corrected", "game").orElseThrow().json())
                    .at("/data/score").intValue()).isEqualTo(5);
            assertThat(JSON.readTree(runtime.snapshot("original", "game").orElseThrow().json())
                    .at("/data/score").intValue()).isEqualTo(3);
            for (String id : List.of("original", "corrected")) {
                var receipt = runtime.retireFacts("""
                        {"viewId":"%s","entityId":"game","fields":["goals","score"],"minimumBirthSequence":3}
                        """.formatted(id));
                assertThat(receipt.status()).isEqualTo(storage.equals("sqlite") ? "committed" : "applied");
                var snapshot = JSON.readTree(runtime.snapshot(id, "game").orElseThrow().json());
                assertThat(snapshot.at("/data/goals")).isEmpty();
                assertThat(snapshot.at("/data/score").intValue()).isZero();
                assertThat(snapshot.at("/status/inputs/match/watermarkThrough").longValue()).isEqualTo(1);
            }
        }
    }
}
