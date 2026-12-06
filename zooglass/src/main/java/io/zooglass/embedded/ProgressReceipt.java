package io.zooglass.embedded;

import java.util.List;
import java.util.Objects;

/** A source watermark outcome. Sequence completeness does not imply business completion. */
public record ProgressReceipt(
        String kind, String status, String reason, PublicationReceipt.Stream stream,
        Long throughSequence, Long version, List<String> changedViews) {
    public ProgressReceipt {
        Objects.requireNonNull(kind, "kind");
        Objects.requireNonNull(status, "status");
        changedViews = List.copyOf(changedViews);
    }
}
