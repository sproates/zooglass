package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import io.zooglass.embedded.SnapshotProjectionException;

import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.EnumSource;
import tools.jackson.core.JsonGenerator;
import tools.jackson.databind.SerializationContext;
import tools.jackson.databind.node.JsonNodeFactory;
import tools.jackson.databind.node.ObjectNode;

class EmbeddedProjectionFailureTest {
    enum Fault { COPY, ENCODE }

    private Fault active;

    @ParameterizedTest
    @EnumSource(Fault.class)
    void failedReadLeavesInstalledStateAndAdmissionIntact(Fault fault) throws ReflectiveOperationException {
        var config = IdentityFixtures.configuration(10, 10, 10);
        try (var owner = EmbeddedRuntimeOwner.open(config, "", ReceiptClock.SYSTEM, null)) {
            // JSON callers cannot supply a custom node. Inject one through the existing core
            // just for this test, without adding a production accessor or changing public input.
            var field = EmbeddedRuntimeOwner.class.getDeclaredField("coordinator");
            field.setAccessible(true);
            var coordinator = (ViewCoordinator) field.get(owner);
            var payload = new FaultyPayload().put("value", 19);
            var event = new Publication("fleet", "trip-1", "car", 1, "position", payload);
            assertThat(coordinator.apply(event).status()).isEqualTo("applied");

            active = fault;
            assertThatThrownBy(() -> owner.snapshot("latest", "car"))
                    .isInstanceOf(SnapshotProjectionException.class)
                    .hasRootCauseMessage("injected " + fault);

            active = null;
            var retained = owner.snapshot("latest", "car").orElseThrow();
            assertThat(retained.version()).isOne();
            assertThat(StateRowJson.JSON.readTree(retained.json()).at("/data/position/value").intValue())
                    .isEqualTo(19);
            assertThat(owner.publish(IdentityFixtures.envelope(2, "{}")).status()).isEqualTo("applied");
            assertThat(owner.snapshot("latest", "car").orElseThrow().version()).isEqualTo(2);
        }
    }

    private final class FaultyPayload extends ObjectNode {
        FaultyPayload() {
            super(JsonNodeFactory.instance);
        }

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
