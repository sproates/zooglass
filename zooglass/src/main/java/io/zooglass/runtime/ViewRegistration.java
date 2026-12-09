package io.zooglass.runtime;

import java.util.ArrayList;
import java.util.List;

/** Side-effect-free admission; only the coordinator installs an admitted definition. */
final class ViewRegistration {
    enum Result { REGISTERED, UNCHANGED, CONFLICT }

    record Admission(Result result, RuntimeConfiguration configuration) {}

    /** Distinguishes expected validation refusal from failures during installation. */
    static final class InvalidDefinition extends IllegalArgumentException {
        private final String path;

        InvalidDefinition(String path, String reason) {
            super(reason);
            this.path = path;
        }

        String path() { return path; }
    }

    private ViewRegistration() {}

    static Admission admit(RuntimeConfiguration current, RuntimeConfiguration.View definition) {
        if (definition == null) throw new InvalidDefinition("", "View definition is required");
        var existing = current.views().stream()
                .filter(view -> view.id().equals(definition.id())).findFirst();
        var definitions = new ArrayList<>(current.views());
        if (existing.isPresent()) definitions.clear();
        definitions.add(definition);
        var candidate = withViews(current, List.copyOf(definitions));
        String prefix = "/views/" + (definitions.size() - 1);
        String[] path = {""};
        try {
            ConfigurationValidation.validate(candidate, value -> path[0] = value);
        } catch (IllegalArgumentException invalid) {
            String relative = path[0].equals(prefix) ? ""
                    : path[0].startsWith(prefix + "/") ? path[0].substring(prefix.length()) : "";
            throw new InvalidDefinition(relative, invalid.getMessage());
        }
        // Validate first, including invalid requests for an already registered identifier.
        if (existing.isPresent()) {
            return new Admission(existing.get().equals(definition) ? Result.UNCHANGED : Result.CONFLICT, current);
        }
        return new Admission(Result.REGISTERED, candidate);
    }

    private static RuntimeConfiguration withViews(
            RuntimeConfiguration current, List<RuntimeConfiguration.View> definitions) {
        return new RuntimeConfiguration(current.contractVersion(), current.storage(),
                current.maxStreams(), current.identityWindow(), current.maxHistoryEntries(),
                current.sources(), definitions, current.delivery());
    }
}
