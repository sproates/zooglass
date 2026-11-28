package io.zooglass.runtime;

import java.util.Set;

/** The first output pipeline qualifies static, memory-backed envelope views only. */
final class ParallelOutputProfile {
    private static final Set<String> MODES = Set.of("arrival", "latestBySequence", "historyBySequence");

    private ParallelOutputProfile() {}

    static void validate(RuntimeConfiguration config) {
        if (!config.delivery().execution().parallelOutput()) return;
        if (!"memory".equals(config.storage()))
            throw new IllegalArgumentException("Parallel output requires standalone memory storage");
        for (var source : config.sources()) {
            if (!"untracked".equals(source.progress().mode()))
                throw new IllegalArgumentException("Parallel output requires untracked progress");
        }
        for (var view : config.views()) {
            if (!"publishPartial".equals(view.publication().mode())
                    || view.entities().values().stream().anyMatch(entity -> !"envelopeEntity".equals(entity.mode())))
                throw new IllegalArgumentException("Parallel output requires partial envelope views");
            for (var field : view.fields().values()) {
                if (!MODES.contains(field.mode()) || field.facts() != null
                        || !"unspecified".equals(field.freshness().mode())
                        || !"acceptLate".equals(field.late().mode()))
                    throw new IllegalArgumentException("Unsupported parallel output field strategy");
            }
        }
    }
}
