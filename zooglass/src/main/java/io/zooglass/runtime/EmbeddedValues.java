package io.zooglass.runtime;

import io.zooglass.api.ViewSnapshot;
import io.zooglass.embedded.EmbeddedSnapshot;
import io.zooglass.embedded.PublicationReceipt;
import io.zooglass.embedded.ProgressReceipt;
import io.zooglass.embedded.FactRetirementReceipt;

/** Copies the existing public contract without leaking mutable JSON or internal runtime types. */
final class EmbeddedValues {
    private EmbeddedValues() {}

    static PublicationReceipt receipt(PublicationOutcome result) {
        var key = result.stream();
        var stream = key == null ? null : new PublicationReceipt.Stream(
                key.sourceId(), key.epoch(), key.sourceEntityId());
        var targets = result.targets() == null ? null
                : result.targets().stream().map(EmbeddedValues::target).toList();
        return new PublicationReceipt(result.status(), result.reason(), stream, result.publicationSequence(),
                result.version(), result.changedViews(), targets);
    }

    static ProgressReceipt receipt(ProgressOutcome result) {
        var key = result.stream();
        var stream = key == null ? null : new PublicationReceipt.Stream(
                key.sourceId(), key.epoch(), key.sourceEntityId());
        return new ProgressReceipt(result.kind(), result.status(), result.reason(), stream,
                result.throughSequence(), result.version(), result.changedViews());
    }

    static FactRetirementReceipt receipt(FactRetirementOutcome result) {
        var original = result.control();
        var control = original == null ? null : new FactRetirementReceipt.Control(
                original.viewId(), original.entityId(), original.fields(), original.minimumBirthSequence());
        return new FactRetirementReceipt(result.kind(), result.status(), result.reason(), control,
                result.version(), result.floors(), result.changedViews());
    }

    private static PublicationReceipt.Target target(TargetOutcome target) {
        var fields = target.fields() == null ? null : target.fields().stream()
                .map(field -> new PublicationReceipt.Field(
                        field.field(), field.status(), field.reason(), field.changed()))
                .toList();
        return new PublicationReceipt.Target(target.viewId(), target.entityId(), target.status(),
                target.reason(), target.changedFields(), fields);
    }

    static EmbeddedSnapshot snapshot(ViewSnapshot snapshot) {
        return new EmbeddedSnapshot(snapshot.viewId(), snapshot.entityId(), snapshot.version(),
                StateRowJson.JSON.writeValueAsString(snapshot));
    }
}
