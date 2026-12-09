package io.zooglass.runtime;

import io.zooglass.embedded.EmbeddedConfigurationException;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.DatabindException;

/** Shared view grammar with safe, view-relative embedded diagnostics. */
final class EmbeddedViewDefinition {
    private EmbeddedViewDefinition() {}

    static RuntimeConfiguration.View parse(String json) {
        if (json == null) throw invalid("invalid-configuration", "", "View definition is required");
        String[] path = {""};
        try {
            return RuntimeConfiguration.parseView(json, value -> path[0] = value);
        } catch (DatabindException failure) {
            var location = new StringBuilder();
            for (var reference : failure.getPath()) {
                if (reference.getPropertyName() != null) {
                    location.append('/').append(ConfigurationInspection.pointerToken(reference.getPropertyName()));
                } else if (reference.getIndex() >= 0) {
                    location.append('/').append(reference.getIndex());
                }
            }
            throw invalid("invalid-value", location.toString(), "Value, property or constructor settings are not valid for a view");
        } catch (JacksonException failure) {
            throw invalid("invalid-json", "", "Invalid JSON syntax, duplicate key or parser limit");
        } catch (IllegalArgumentException failure) {
            // Only shared document validators reach this branch; parser messages are handled above.
            throw invalid("invalid-configuration", path[0], failure.getMessage());
        } catch (NullPointerException failure) {
            throw invalid("invalid-configuration", path[0], "Missing or null view configuration value");
        }
    }

    private static EmbeddedConfigurationException invalid(String code, String path, String reason) {
        return new EmbeddedConfigurationException(code, path, reason);
    }
}
