package io.zooglass.runtime;

import org.springframework.boot.jackson.autoconfigure.JsonFactoryBuilderCustomizer;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/** HTTP projection uses the same wrapped-value depth as storage and live delivery. */
@Configuration(proxyBeanMethods = false)
class ServiceJsonConfiguration {
    @Bean
    JsonFactoryBuilderCustomizer snapshotOutputDepth() {
        return builder -> builder.streamWriteConstraints(StoredJson.outputConstraints());
    }
}
