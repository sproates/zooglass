package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.Map;
import org.junit.jupiter.api.Test;

class ViewRegistrationAdmissionTest {
    @Test
    void normalizedRetriesAndConflictsDoNotChangeInstalledBehaviour() {
        try (var runtime = new ViewCoordinator(IdentityFixtures.configuration(10, 10, 10))) {
            var normalized = RuntimeConfiguration.parseView("""
                    {"id":"added","publication":{"mode":"publishPartial"},
                     "fields":{"position":{"sourceId":"fleet","type":"position","mode":"arrival"}}}
                    """);
            var original = IdentityFixtures.view("added", "arrival");
            assertThat(runtime.registerView(original)).isEqualTo(ViewRegistration.Result.REGISTERED);
            assertThat(runtime.registerView(normalized)).isEqualTo(ViewRegistration.Result.UNCHANGED);
            assertThat(runtime.registerView(IdentityFixtures.view("added", "latestBySequence")))
                    .isEqualTo(ViewRegistration.Result.CONFLICT);
            assertThat(runtime.define(original)).isFalse();
            assertThat(runtime.define(IdentityFixtures.view("added", "latestBySequence"))).isFalse();
            runtime.apply(IdentityFixtures.event(2));
            runtime.apply(IdentityFixtures.event(1));
            assertThat(runtime.snapshot("added", "car").orElseThrow().data().get("position")
                    .path("publicationSequence").longValue()).isEqualTo(1);
        }
    }

    @Test
    void invalidExistingIdentifierIsRefusedBeforeMutationAndLeavesRuntimeUsable() {
        try (var runtime = new ViewCoordinator(IdentityFixtures.configuration(10, 10, 10))) {
            var invalid = new RuntimeConfiguration.View("latest", Map.of("position",
                    new RuntimeConfiguration.Field("missing", "position", "arrival")));
            assertThatThrownBy(() -> runtime.registerView(invalid))
                    .isInstanceOfSatisfying(ViewRegistration.InvalidDefinition.class,
                            failure -> assertThat(failure.path()).isEqualTo("/fields/position"));
            assertThatThrownBy(() -> runtime.registerView(null))
                    .isInstanceOf(ViewRegistration.InvalidDefinition.class);
            assertThat(runtime.apply(IdentityFixtures.event(1)).status()).isEqualTo("applied");
            assertThat(runtime.snapshot("latest", "car").orElseThrow().version()).isEqualTo(1);
        }
    }
}
