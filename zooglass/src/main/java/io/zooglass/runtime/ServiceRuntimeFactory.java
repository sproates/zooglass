package io.zooglass.runtime;

import io.zooglass.access.AdmissionAccess;
import io.zooglass.logging.OperationalLog;
import java.io.IOException;
import java.util.List;
import java.util.Optional;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.env.Environment;
import org.springframework.core.io.ResourceLoader;

/** Service-owned settings and lifecycle; the coordinator has no framework dependency. */
@StandaloneDeployment
@Configuration(proxyBeanMethods = false)
public class ServiceRuntimeFactory {
    @Bean(destroyMethod = "close")
    public ViewCoordinator coordinator(ResourceLoader resources, Environment environment,
            AdmissionAccess access, Optional<OperationalLog> recorder) {
        var operations = recorder.orElse(OperationalLog.NONE);
        return new ViewCoordinator(loadConfiguration(resources, environment, operations),
                environment.getProperty("zooglass.database", ""), ReceiptClock.SYSTEM, access.tenant(),
                SystemAlarmScheduler::new, operations);
    }

    private static RuntimeConfiguration loadConfiguration(ResourceLoader resources,
            Environment environment, OperationalLog recorder) {
        try {
            if (environment.containsProperty("zooglass.views.config")) {
                throw new IllegalArgumentException(
                        "Migrate the view definitions from zooglass.views.config to a runtime"
                                + " configuration and set zooglass.config");
            }
            for (String setting : List.of("config", "database")) {
                String oldName = "zooglass.v2." + setting;
                if (environment.containsProperty(oldName)) {
                    throw new IllegalArgumentException(
                            "Replace " + oldName + " with zooglass." + setting);
                }
            }
            return load(resources,
                    environment.getProperty("zooglass.config", "classpath:runtime-views.json"));
        } catch (RuntimeException failure) {
            recorder.startupConfigurationFailed();
            throw failure;
        }
    }

    static RuntimeConfiguration load(ResourceLoader resources, String location) {
        var mapper = RuntimeConfiguration.configurationMapper();
        try (var input = resources.getResource(location).getInputStream()) {
            RuntimeConfiguration config = RuntimeConfiguration.decode(mapper, mapper.readTree(input));
            if (config == null) {
                throw new IllegalArgumentException("Missing configuration");
            }
            config.validate();
            return config;
        } catch (IOException exception) {
            throw new IllegalStateException("Cannot load configuration: " + location, exception);
        }
    }
}
