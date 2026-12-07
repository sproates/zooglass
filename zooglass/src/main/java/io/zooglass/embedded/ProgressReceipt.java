package io.zooglass.embedded;

import java.util.List;
import java.util.Objects;

/**
 * A source watermark outcome. Sequence completeness does not imply business completion.
 * Malformed controls have null stream, boundary and version. A latest-equal retry retains
 * its original version and has no changed views; lower boundaries are rejected.
 *
 * @param kind always {@code watermark} for returned outcomes
 * @param status applied, committed, duplicate or rejected
 * @param reason outcome reason, nullable
 * @param stream original source identity, nullable for malformed controls
 * @param throughSequence inclusive promised boundary, nullable for malformed controls
 * @param version current or retained control version, nullable for malformed controls
 * @param changedViews immutable copy of views changed by this control, never null
 */
public record ProgressReceipt(
        String kind, String status, String reason, PublicationReceipt.Stream stream,
        Long throughSequence, Long version, List<String> changedViews) {
    public ProgressReceipt {
        Objects.requireNonNull(kind, "kind");
        Objects.requireNonNull(status, "status");
        changedViews = List.copyOf(changedViews);
    }
}
