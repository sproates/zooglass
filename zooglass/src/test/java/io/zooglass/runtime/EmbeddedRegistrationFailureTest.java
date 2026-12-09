package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.assertj.core.api.Assertions.catchThrowable;

import io.zooglass.embedded.RuntimeUnavailableException;
import io.zooglass.embedded.SubscriptionClosedException;
import io.zooglass.embedded.ViewRegistrationResult;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.function.UnaryOperator;

class EmbeddedRegistrationFailureTest {
    private static final String ADDED = """
            {"id":"added","fields":{"position":{
             "sourceId":"fleet","type":"position","mode":"latestBySequence"}}}
            """;
    private static final String TIMED = """
            {"id":"timed","fields":{"position":{"sourceId":"fleet","type":"position",
             "mode":"latestBySequence","freshness":{"mode":"receiptAge","staleAfterMillis":100}}}}
            """;
    private static final String INPUT = """
            {"sourceId":"fleet","epoch":"v1","sourceEntityId":"car",
             "publicationSequence":1,"type":"position","payload":{"speed":12}}
            """;
    @TempDir Path directory;
    private final ReceiptAgeTests.Clock clock = new ReceiptAgeTests.Clock();

    @ParameterizedTest
    @ValueSource(booleans = {false, true})
    void failureAfterConfigurationCommitPoisonsOwnerAndReadersAndExpandedRecoveryFindsDefinition(boolean fatal)
            throws Exception {
        var initial = configuration("sqlite");
        String database = directory.resolve("committed.sqlite").toString();
        Throwable failure = fatal ? new AssertionError("after configuration commit")
                : new IllegalArgumentException("after configuration commit");
        try (var owner = EmbeddedRuntimeOwner.openLazy(initial, database, clock,
                () -> { throw new AssertionError("Untimed views need no timer"); }, 1);
                var reader = owner.subscribe("base", "car")) {
            owner.publish(INPUT);
            failAfterConfigurationCommit(owner, failure);
            Throwable reported = catchThrowable(() -> owner.registerView(ADDED));
            if (fatal) assertThat(reported).isSameAs(failure);
            else assertThat(reported).isInstanceOf(RuntimeUnavailableException.class).hasCauseReference(failure);
            assertThatThrownBy(() -> reader.next(Duration.ZERO)).isInstanceOfSatisfying(
                    SubscriptionClosedException.class,
                    closed -> assertThat(closed.reason()).isEqualTo(SubscriptionClosedException.Reason.RUNTIME_FAILED));
            assertThatThrownBy(() -> owner.registerView(null)).isInstanceOf(RuntimeUnavailableException.class)
                    .hasCauseReference(failure);
            assertThatThrownBy(() -> owner.publish(null)).isInstanceOf(RuntimeUnavailableException.class);
        }
        assertThatThrownBy(() -> EmbeddedRuntimeOwner.openLazy(initial, database, clock,
                () -> { throw new AssertionError("Untimed views need no timer"); }, 1))
                .isInstanceOf(RuntimeUnavailableException.class);
        var expanded = new RuntimeConfiguration(2, "sqlite", 20, 20, 20, initial.sources(),
                List.of(initial.views().getFirst(), RuntimeConfiguration.parseView(ADDED)));
        try (var recovered = EmbeddedRuntimeOwner.openLazy(expanded, database, clock,
                () -> { throw new AssertionError("Untimed views need no timer"); }, 1)) {
            assertThat(recovered.registerView(ADDED)).isEqualTo(ViewRegistrationResult.UNCHANGED);
            assertThat(recovered.publish(INPUT).status()).isEqualTo("duplicate");
            assertThat(recovered.snapshot("added", "car").orElseThrow().version()).isZero();
        }
    }

    @Test
    void firstTimedAllocationFailureIsOperationalAndTerminatesExistingReaders() throws Exception {
        var failure = new IllegalArgumentException("timer allocation failure");
        try (var owner = EmbeddedRuntimeOwner.openLazy(configuration("memory"), "", clock,
                () -> { throw failure; }, 1); var reader = owner.subscribe("base", "car")) {
            assertThatThrownBy(() -> owner.registerView(TIMED)).isInstanceOf(RuntimeUnavailableException.class)
                    .hasCauseReference(failure);
            assertThatThrownBy(() -> reader.next(Duration.ZERO)).isInstanceOfSatisfying(
                    SubscriptionClosedException.class,
                    closed -> assertThat(closed.reason()).isEqualTo(SubscriptionClosedException.Reason.RUNTIME_FAILED));
            assertThatThrownBy(() -> owner.registerView("{bad")).isInstanceOf(RuntimeUnavailableException.class);
        }
    }

    @Test
    void registrationActivatesFirstTimerAndDeliversExpiryWithoutAnotherRead() throws Exception {
        var alarms = new FreshnessSchedulingTests.ManualAlarms(clock);
        int[] acquired = {0};
        try (var owner = EmbeddedRuntimeOwner.openLazy(configuration("memory"), "", clock, () -> {
            acquired[0]++;
            return alarms;
        }, 1)) {
            assertThat(acquired[0]).isZero();
            assertThat(owner.registerView(TIMED)).isEqualTo(ViewRegistrationResult.REGISTERED);
            assertThat(acquired[0]).isOne();
            try (var reader = owner.subscribe("timed", "car")) {
                reader.next(Duration.ZERO).orElseThrow();
                owner.publish(INPUT);
                assertThat(reader.next(Duration.ZERO).orElseThrow().version()).isEqualTo(1);
                clock.advance(100);
                alarms.dispatchDue();
                var expiry = reader.next(Duration.ZERO).orElseThrow();
                assertThat(expiry.version()).isEqualTo(2);
                assertThat(StateRowJson.JSON.readTree(expiry.json())
                        .at("/status/fields/position/freshness").stringValue()).isEqualTo("stale");
            }
        }
        assertThat(alarms.closed).isTrue();
    }

    private static RuntimeConfiguration configuration(String storage) {
        return new RuntimeConfiguration(2, storage, 20, 20, 20,
                List.of(new RuntimeConfiguration.Source("fleet", "v1")),
                List.of(new RuntimeConfiguration.View("base", Map.of("position",
                        new RuntimeConfiguration.Field("fleet", "position", "latestBySequence")))));
    }

    private static void failAfterConfigurationCommit(EmbeddedRuntimeOwner owner, Throwable failure) throws Exception {
        // Inject at the existing storage boundary, after its real SQLite commit; no production hook.
        var coordinatorField = EmbeddedRuntimeOwner.class.getDeclaredField("coordinator");
        coordinatorField.setAccessible(true);
        var coordinator = (ViewCoordinator) coordinatorField.get(owner);
        var storageField = ViewCoordinator.class.getDeclaredField("storage");
        storageField.setAccessible(true);
        var original = (StateStore) storageField.get(coordinator);
        storageField.set(coordinator, new StateStore() {
            public StateImage current() { return original.current(); }
            public void install(StateImage next) { original.install(next); }
            public boolean durable() { return original.durable(); }
            public void close() { original.close(); }

            public void configure(RuntimeConfiguration configuration, UnaryOperator<StateImage> prepare) {
                original.configure(configuration, prepare);
                if (failure instanceof Error error) throw error;
                throw (RuntimeException) failure;
            }
        });
    }
}
