package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import io.zooglass.embedded.RuntimeUnavailableException;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.TimeUnit;

class EmbeddedLazyAlarmTest {
    @TempDir Path directory;
    private final ReceiptAgeTests.Clock clock = new ReceiptAgeTests.Clock();

    private static final String INPUT = """
            {"sourceId":"fleet","epoch":"v1","sourceEntityId":"car",
             "publicationSequence":1,"type":"position","payload":{"speed":12}}
            """;

    @Test
    void untimedOwnerNeverAcquiresAnAlarmDriverEvenWhenClosed() {
        var owner = EmbeddedRuntimeOwner.openLazy(empty("memory"), "", clock,
                () -> { throw new AssertionError("Untimed owner acquired a driver"); }, 1);
        assertThat(owner.publish(INPUT).status()).isEqualTo("applied");
        owner.close();
        owner.close();
    }

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void firstTimedRegistrationAcquiresOneDriverAndExpiryReachesItsReader(String storage) throws Exception {
        var driver = new Driver();
        int[] acquired = {0};
        var owner = EmbeddedRuntimeOwner.openLazy(empty(storage), database(), clock, () -> {
            acquired[0]++;
            return driver;
        }, 1);
        try (owner) {
            assertThat(acquired[0]).isZero();
            var core = coordinator(owner);
            var timed = FreshnessSchedulingTests.config().views().getFirst();
            assertThat(core.define(timed)).isTrue();
            assertThat(core.define(new RuntimeConfiguration.View("another", timed.fields()))).isTrue();
            assertThat(acquired[0]).isOne();
            try (var reader = owner.subscribe("fleet", "car")) {
                assertThat(reader.next(Duration.ZERO).orElseThrow().version()).isZero();
                owner.publish(INPUT);
                assertThat(reader.next(Duration.ZERO).orElseThrow().version()).isOne();
                clock.advance(100);
                driver.manual.dispatchDue();
                var expired = reader.next(Duration.ZERO).orElseThrow();
                assertThat(expired.version()).isEqualTo(2);
                assertThat(StateRowJson.JSON.readTree(expired.json())
                        .at("/status/fields/position/freshness").stringValue()).isEqualTo("stale");
            }
        }
        owner.close();
        assertThat(driver.closes).isOne();
        assertThat(driver.joins).isOne();
    }

    @Test
    void failedFirstTimedRegistrationReleasesTheLazilyAcquiredDriverAndStore() throws Exception {
        var initial = empty("sqlite");
        try (var owner = EmbeddedRuntimeOwner.openLazy(initial, database(), clock, Driver::new, 1)) {
            assertThat(owner.publish(INPUT).status()).isEqualTo("committed");
        }
        ProgressFailureTests.execute(directory.resolve("state.sqlite"), """
                CREATE TRIGGER refuse_registration BEFORE INSERT ON runtime
                WHEN json_array_length(NEW.configuration, '$.views') > 0
                BEGIN SELECT RAISE(ABORT, 'registration rejected'); END
                """);
        var driver = new Driver();
        try (var owner = EmbeddedRuntimeOwner.openLazy(initial, database(), clock, () -> driver, 1)) {
            assertThatThrownBy(() -> coordinator(owner).define(FreshnessSchedulingTests.config().views().getFirst()))
                    .isInstanceOf(StorageUnavailable.class);
            assertThat(driver.closes).isOne();
        }
        assertThat(driver.closes).isOne();
        assertThat(driver.joins).isOne();
        try (var recovered = EmbeddedRuntimeOwner.openLazy(initial, database(), clock, Driver::new, 1)) {
            assertThat(recovered.publish(INPUT).status()).isEqualTo("duplicate");
        }
    }

    @Test
    void firstUseFactoryFailureDoesNotPersistTheDefinition() throws Exception {
        var failure = new IllegalStateException("driver allocation failed");
        var initial = empty("sqlite");
        try (var owner = EmbeddedRuntimeOwner.openLazy(initial, database(), clock, () -> { throw failure; }, 1)) {
            assertThatThrownBy(() -> coordinator(owner).define(FreshnessSchedulingTests.config().views().getFirst()))
                    .isSameAs(failure);
        }
        try (var recovered = EmbeddedRuntimeOwner.openLazy(initial, database(), clock, Driver::new, 1)) {
            assertThat(recovered.snapshot("fleet", "car")).isEmpty();
        }
    }

    @Test
    void startupFactoryFailureRetainsItsCause() {
        var failure = new IllegalStateException("driver allocation failed");
        assertThatThrownBy(() -> EmbeddedRuntimeOwner.openLazy(FreshnessSchedulingTests.config(), "", clock,
                () -> { throw failure; }, 1))
                .isInstanceOf(RuntimeUnavailableException.class).hasCauseReference(failure);
    }

    private String database() {
        return directory.resolve("state.sqlite").toString();
    }

    private static RuntimeConfiguration empty(String storage) {
        var base = FreshnessSchedulingTests.config();
        return new RuntimeConfiguration(2, storage, 20, 20, 20, base.sources(), List.of());
    }

    // Registration is still internal in this preparation slice; do not add a public test hook.
    private static ViewCoordinator coordinator(EmbeddedRuntimeOwner owner) throws Exception {
        var field = EmbeddedRuntimeOwner.class.getDeclaredField("coordinator");
        field.setAccessible(true);
        return (ViewCoordinator) field.get(owner);
    }

    private final class Driver implements AlarmScheduler {
        final FreshnessSchedulingTests.ManualAlarms manual = new FreshnessSchedulingTests.ManualAlarms(clock);
        int closes;
        int joins;

        public Task schedule(Runnable wake, long delay) {
            return manual.schedule(wake, delay);
        }

        public void close() {
            closes++;
            manual.close();
        }

        public boolean awaitTermination(long timeout, TimeUnit unit) {
            joins++;
            return true;
        }
    }
}
