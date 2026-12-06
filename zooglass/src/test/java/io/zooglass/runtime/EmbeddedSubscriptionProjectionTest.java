package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import io.zooglass.embedded.EmbeddedSubscription;
import io.zooglass.embedded.SnapshotProjectionException;
import io.zooglass.embedded.SubscriptionClosedException;
import io.zooglass.embedded.SubscriptionClosedException.Reason;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.EnumSource;
import tools.jackson.core.JsonGenerator;
import tools.jackson.databind.SerializationContext;
import tools.jackson.databind.node.JsonNodeFactory;
import tools.jackson.databind.node.ObjectNode;

import java.time.Duration;
import java.util.List;
import java.util.Map;

class EmbeddedSubscriptionProjectionTest {
    private final ReceiptAgeTests.Clock clock = new ReceiptAgeTests.Clock();
    private final FreshnessSchedulingTests.ManualAlarms alarms = new FreshnessSchedulingTests.ManualAlarms(clock);

    private EmbeddedRuntimeOwner open() {
        return EmbeddedRuntimeOwner.open(FreshnessSchedulingTests.config(), "", clock, alarms);
    }

    // Neither malformed storage images nor custom JSON nodes can be supplied through the public API.
    private static ViewCoordinator coordinator(EmbeddedRuntimeOwner owner) throws ReflectiveOperationException {
        var field = EmbeddedRuntimeOwner.class.getDeclaredField("coordinator");
        field.setAccessible(true);
        return (ViewCoordinator) field.get(owner);
    }

    private static StateImage missingMetadata(StateImage.ViewEntity key) {
        var broken = new StateImage.StoredView(1, Map.of(), Map.of());
        return new StateImage(1, Map.of(), Map.of(key, broken));
    }

    @Test
    void failedStatusProjectionLeavesHealthyStoreAndOtherHandlesAvailable() throws Exception {
        try (var owner = open(); var peer = owner.subscribe("fleet", "peer")) {
            var core = coordinator(owner);
            var field = ViewCoordinator.class.getDeclaredField("storage");
            field.setAccessible(true);
            var storage = (InMemoryState) field.get(core);
            synchronized (core) {
                var original = storage.current();
                try {
                    storage.install(missingMetadata(new StateImage.ViewEntity("fleet", "car")));
                    assertThatThrownBy(() -> owner.snapshot("fleet", "car"))
                            .isInstanceOf(SnapshotProjectionException.class)
                            .hasCauseInstanceOf(ViewCoordinator.SnapshotProjectionFailure.class);
                } finally {
                    storage.install(original);
                }
            }
            assertThat(peer.next(Duration.ZERO).orElseThrow().version()).isZero();
            assertThat(owner.snapshot("fleet", "car").orElseThrow().version()).isZero();
        }
    }

    @Test
    void failedStatusProjectionCannotSilentlyDropAnUpdate() throws Exception {
        try (var owner = open(); var subscription = owner.subscribe("fleet", "car")) {
            var core = coordinator(owner);
            var key = new StateImage.ViewEntity("fleet", "car");
            // Deliver a transient image with missing contribution metadata. Never install it.
            var image = missingMetadata(key);
            var publish = ViewCoordinator.class.getDeclaredMethod(
                    "publishChanges", StateImage.class, StateImage.class, List.class);
            publish.setAccessible(true);
            synchronized (core) {
                publish.invoke(core, StateImage.empty(), image, List.of(key));
            }
            assertProjectionFailure(subscription);
            try (var replacement = owner.subscribe("fleet", "car")) {
                assertThat(replacement.next(Duration.ZERO).orElseThrow().version()).isZero();
            }
        }
    }

    private static void assertProjectionFailure(EmbeddedSubscription subscription) {
        assertThatThrownBy(() -> subscription.next(Duration.ZERO))
                .isInstanceOfSatisfying(SubscriptionClosedException.class,
                        failure -> assertThat(failure.reason()).isEqualTo(Reason.PROJECTION_FAILED));
    }

    enum Fault { COPY, ENCODE }
    private Fault active;

    @ParameterizedTest
    @EnumSource(Fault.class)
    void baselineOrUpdateFailureReleasesTheOnlySlotAndPreservesTheRuntime(Fault fault) throws Exception {
        try (var owner = open()) {
            var core = coordinator(owner);
            var event = new Publication("fleet", "v1", "car", 1, "position", new FaultyPayload());
            assertThat(core.apply(event).status()).isEqualTo("applied");
            active = fault;
            assertThatThrownBy(() -> owner.subscribe("fleet", "car"))
                    .isInstanceOf(SnapshotProjectionException.class).hasRootCauseMessage("injected " + fault);
            active = null;
            try (var subscription = owner.subscribe("fleet", "car")) {
                active = fault;
                clock.advance(100);
                alarms.dispatchDue();
                assertProjectionFailure(subscription);
                active = null;
                try (var replacement = owner.subscribe("fleet", "car")) {
                    assertThat(replacement.next(Duration.ZERO).orElseThrow().version()).isEqualTo(2);
                    assertThat(core.apply(ProgressTests.event(2)).status()).isEqualTo("applied");
                    assertThat(replacement.next(Duration.ZERO).orElseThrow().version()).isEqualTo(3);
                }
            }
        }
    }

    private final class FaultyPayload extends ObjectNode {
        FaultyPayload() { super(JsonNodeFactory.instance); }

        @Override
        public ObjectNode deepCopy() {
            if (active == Fault.COPY) throw new IllegalStateException("injected COPY");
            return new FaultyPayload().setAll(super.deepCopy());
        }

        @Override
        public void serialize(JsonGenerator generator, SerializationContext context) {
            if (active == Fault.ENCODE) throw new IllegalStateException("injected ENCODE");
            super.serialize(generator, context);
        }
    }
}
