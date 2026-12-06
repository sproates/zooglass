package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import io.zooglass.access.AdmissionAccess;
import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import tools.jackson.databind.json.JsonMapper;

class ServiceRuntimeFactoryTests {
    @TempDir Path directory;

    private ApplicationContextRunner context() {
        return new ApplicationContextRunner()
                .withBean(AdmissionAccess.class, AdmissionAccess::new)
                .withUserConfiguration(ServiceRuntimeFactory.class);
    }

    @Test
    void serviceContextOwnsAndReleasesTheConfiguredSqliteRuntime() throws Exception {
        var configuration = SqliteRecoveryTests.configuration();
        Path config = directory.resolve("runtime.json");
        Path database = directory.resolve("state.sqlite");
        Files.writeString(config, new JsonMapper().writeValueAsString(configuration));
        context().withPropertyValues("zooglass.config=" + config.toUri(),
                        "zooglass.database=" + database)
                .run(context -> {
                    assertThat(context).hasSingleBean(ViewCoordinator.class);
                    assertThat(context.getBean(ViewCoordinator.class).snapshot("scores", "match-9"))
                            .isEmpty(); // Unknown view does not create state.
                    assertThatThrownBy(() -> new ViewCoordinator(configuration, database.toString()))
                            .isInstanceOf(IllegalStateException.class);
                });
        // Closing the context must invoke close on the factory-produced bean.
        try (var reopened = new ViewCoordinator(configuration, database.toString())) {
            assertThat(reopened.healthy()).isTrue();
        }
    }

    @Test
    void haDeploymentDoesNotConstructAStandaloneCoordinator() {
        context().withPropertyValues("zooglass.deployment.profile=ha-static-v1")
                .run(context -> assertThat(context).doesNotHaveBean(ViewCoordinator.class));
    }
}
