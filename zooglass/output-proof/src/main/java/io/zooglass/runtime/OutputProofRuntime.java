package io.zooglass.runtime;

import org.springframework.core.io.ByteArrayResource;
import org.springframework.core.io.DefaultResourceLoader;
import org.springframework.core.io.Resource;
import java.nio.charset.StandardCharsets;

/** Reads the same strict configuration contract as the service, without starting a server. */
public final class OutputProofRuntime {
    private OutputProofRuntime() {}

    public static ViewCoordinator create(String configuration) {
        var bytes = configuration.getBytes(StandardCharsets.UTF_8);
        var resources = new DefaultResourceLoader() {
            @Override public Resource getResource(String location) { return new ByteArrayResource(bytes); }
        };
        return new ViewCoordinator(RuntimeConfiguration.load(resources, "proof"));
    }
}
