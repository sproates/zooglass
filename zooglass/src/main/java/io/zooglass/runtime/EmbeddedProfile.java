package io.zooglass.runtime;

import io.zooglass.delivery.DisconnectOnOverflow;
import io.zooglass.embedded.EmbeddedConfigurationException;
import io.zooglass.embedded.EmbeddedOptions;

/** Validates the finite embedded profile before clocks, alarms or storage are acquired. */
final class EmbeddedProfile {
    private EmbeddedProfile() {}

    static RuntimeConfiguration validate(String document, EmbeddedOptions options) {
        if (options == null) throw new IllegalArgumentException("Embedded options are required");
        var result = ConfigurationInspection.inspect(document);
        if (!result.valid()) {
            var diagnostic = result.diagnostic();
            throw new EmbeddedConfigurationException(diagnostic.code(), diagnostic.path(), diagnostic.reason());
        }
        var configuration = result.configuration();
        String storage = options.storage() == EmbeddedOptions.Storage.MEMORY ? "memory" : "sqlite";
        if (!configuration.storage().equals(storage)) reject("/storage", "Storage must match embedded options");
        for (int index = 0; index < configuration.sources().size(); index++) {
            if (!"untracked".equals(configuration.sources().get(index).progress().mode())) {
                reject("/sources/" + index + "/progress", "Embedded progress controls are not supported yet");
            }
        }
        if (configuration.tracksFacts()) reject("/views", "Embedded fact controls are not supported yet");
        var delivery = configuration.delivery();
        if (!(delivery.slowClient() instanceof DisconnectOnOverflow)) {
            reject("/delivery/slowClient", "Embedded delivery requires disconnectOnOverflow");
        }
        if (delivery.maxQueuedMessages() > 65536) {
            reject("/delivery/maxQueuedMessages", "Embedded queues allow at most 65536 messages");
        }
        if (delivery.maxQueuedBytes() > 67108864) {
            reject("/delivery/maxQueuedBytes", "Embedded queues allow at most 67108864 bytes");
        }
        return configuration;
    }

    private static void reject(String path, String reason) {
        throw new EmbeddedConfigurationException("unsupported-embedded-profile", path, reason);
    }
}
