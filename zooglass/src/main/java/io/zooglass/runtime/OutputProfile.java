package io.zooglass.runtime;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.UUID;

/** Internal, single-owner recording profile. A missing feed must never be silently replaced. */
record OutputProfile(UUID feedId, String consumer, int maxRecords, long maxBytes, int maxRecordBytes) {
    OutputProfile {
        if (feedId == null || consumer == null || consumer.isBlank()
                || consumer.length() > 256 || !consumer.equals(consumer.strip())
                || maxRecords < 1 || maxRecordBytes < 1 || maxRecordBytes > maxBytes) {
            throw new IllegalArgumentException("Invalid output identity or limits");
        }
        StoredJson.requireUnicode(consumer);
    }

    /** Only these two entry points can request an output store from the coordinator. */
    static final class Opening {
        final OutputProfile profile;
        final boolean create;

        private Opening(OutputProfile profile, boolean create) {
            this.profile = profile;
            this.create = create;
        }
    }

    static ViewCoordinator create(Path file, RuntimeConfiguration configuration, String consumer,
            int maxRecords, long maxBytes, int maxRecordBytes) {
        var profile = new OutputProfile(UUID.randomUUID(), consumer, maxRecords, maxBytes, maxRecordBytes);
        return profile.create(file, configuration);
    }

    ViewCoordinator create(Path file, RuntimeConfiguration configuration) {
        validate(configuration);
        try {
            file = Files.createFile(file.toAbsolutePath().normalize());
        } catch (IOException failure) {
            throw new IllegalStateException("Output requires a new SQLite file", failure);
        }
        return ViewCoordinator.recording(configuration, file.toString(), new Opening(this, true));
    }

    ViewCoordinator reopen(Path file, RuntimeConfiguration configuration) {
        validate(configuration);
        return ViewCoordinator.recording(configuration, file.toString(), new Opening(this, false));
    }

    static void validate(RuntimeConfiguration configuration) {
        configuration.validate();
        if (!"sqlite".equals(configuration.storage()) || configuration.views().size() != 1
                || configuration.sources().stream().anyMatch(source -> !"untracked".equals(source.progress().mode()))) {
            throw new IllegalArgumentException("Output requires SQLite, one view and untracked sources");
        }
        var view = configuration.views().getFirst();
        if (view.entities().values().stream().anyMatch(entity -> !"envelopeEntity".equals(entity.mode()))
                || view.fields().values().stream().anyMatch(field -> field.sourceId() == null
                        || field.conflict() != null || !"latestBySequence".equals(field.mode())
                        || !"unspecified".equals(field.freshness().mode()) || field.facts() != null)) {
            throw new IllegalArgumentException("Output requires independent latest fields and envelope entities");
        }
    }
}
