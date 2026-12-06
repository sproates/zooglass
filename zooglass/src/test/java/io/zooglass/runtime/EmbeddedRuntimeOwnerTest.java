package io.zooglass.runtime;

import static io.zooglass.runtime.FreshnessSchedulingTests.config;
import static io.zooglass.runtime.ProgressFailureTests.execute;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.assertj.core.api.Assertions.catchThrowable;

import io.zooglass.embedded.RuntimeCloseException;
import io.zooglass.embedded.RuntimeClosedException;
import io.zooglass.embedded.RuntimeUnavailableException;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import java.nio.file.Path;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

@Timeout(15)
class EmbeddedRuntimeOwnerTest {
    private static final String INPUT = """
            {"sourceId":"fleet","epoch":"v1","sourceEntityId":"car",
             "publicationSequence":1,"type":"position","payload":{"speed":12}}
            """;
    private static final String BLOCK_WRITE = """
            CREATE TRIGGER refuse_view BEFORE INSERT ON views
            BEGIN SELECT RAISE(ABORT, 'injected write failure'); END
            """;

    @TempDir Path directory;
    private final ReceiptAgeTests.Clock clock = new ReceiptAgeTests.Clock();

    private class Driver implements AlarmScheduler {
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

        public boolean awaitTermination(long timeout, TimeUnit unit) throws InterruptedException {
            joins++;
            return true;
        }
    }

    private EmbeddedRuntimeOwner sqlite(Path file, AlarmScheduler alarms) {
        return sqlite(file, clock, alarms);
    }

    private EmbeddedRuntimeOwner sqlite(Path file, ReceiptClock receiptClock, AlarmScheduler alarms) {
        var definitions = config();
        var sqlite = new RuntimeConfiguration(2, "sqlite", 20, 20, 20,
                definitions.sources(), definitions.views());
        return EmbeddedRuntimeOwner.open(sqlite, file.toString(), receiptClock, alarms);
    }

    @Test
    void productionAlarmFailureIsVisibleBeforeAnotherCoordinatorTurn() throws Exception {
        var file = directory.resolve("autonomous.sqlite");
        try (var initial = sqlite(file, new Driver())) {
            initial.publish(INPUT);
        }
        execute(file, BLOCK_WRITE);
        var workerEntered = new CountDownLatch(1);
        var caller = Thread.currentThread();
        var receiptClock = new ReceiptClock() {
            public long wallMillis() {
                return clock.wallMillis();
            }

            public long monotonicMillis() {
                if (Thread.currentThread() == caller) return 0;
                // The alarm holds the coordinator monitor until the failing turn completes.
                workerEntered.countDown();
                return 100;
            }
        };
        var alarms = new SystemAlarmScheduler();
        try (var runtime = sqlite(file, receiptClock, alarms)) {
            assertThat(workerEntered.await(5, TimeUnit.SECONDS)).isTrue();
            assertThatThrownBy(() -> runtime.publish(null))
                    .isInstanceOf(RuntimeUnavailableException.class).hasCauseInstanceOf(StorageUnavailable.class);
        }
        assertThat(alarms.awaitTermination(0, TimeUnit.NANOSECONDS)).isTrue();
    }

    @Test
    void recoveryErrorReleasesSqliteAndPropagatesUnchanged() {
        var file = directory.resolve("clock.sqlite");
        var error = new AssertionError("clock unavailable");
        var failing = new ReceiptClock() {
            public long wallMillis() { throw error; }
            public long monotonicMillis() { return 0; }
        };
        var driver = new Driver();
        assertThatThrownBy(() -> sqlite(file, failing, driver)).isSameAs(error);
        assertThat(driver.closes).isOne();
        assertThat(driver.joins).isOne();
        try (var recovered = sqlite(file, new Driver())) {
            assertThat(recovered.publish(INPUT).status()).isEqualTo("committed");
        }
    }

    @Test
    void schedulingErrorAfterInstallationPoisonsAdmissionAndPropagatesUnchanged() {
        var error = new AssertionError("schedule failed");
        var driver = new Driver() {
            public Task schedule(Runnable wake, long delay) { throw error; }
        };
        try (var runtime = EmbeddedRuntimeOwner.open(config(), "", clock, driver)) {
            assertThatThrownBy(() -> runtime.publish(INPUT)).isSameAs(error);
            assertThatThrownBy(() -> runtime.publish(null))
                    .isInstanceOf(RuntimeUnavailableException.class).hasCauseReference(error);
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"publish", "snapshot", "alarm"})
    void failedCommitStopsAdmissionEvenForMalformedInputs(String operation) throws Exception {
        var file = directory.resolve("commit.sqlite");
        boolean expiry = !operation.equals("publish");
        try (var initial = sqlite(file, new Driver())) {
            if (expiry) assertThat(initial.publish(INPUT).status()).isEqualTo("committed");
        }
        execute(file, BLOCK_WRITE);
        var driver = new Driver();
        try (var runtime = sqlite(file, driver)) {
            clock.advance(100);
            Throwable loss;
            if (operation.equals("alarm")) {
                loss = catchThrowable(driver.manual::dispatchDue);
            } else {
                var reported = catchThrowable(() -> {
                    if (expiry) runtime.snapshot("fleet", "car");
                    else runtime.publish(INPUT);
                });
                assertThat(reported).isInstanceOf(RuntimeUnavailableException.class);
                loss = reported.getCause();
            }
            assertThat(loss).isInstanceOf(StorageUnavailable.class);
            assertThat(loss.getCause()).hasMessageContaining("injected write failure");
            assertThatThrownBy(() -> runtime.publish(null))
                    .isInstanceOf(RuntimeUnavailableException.class).hasCauseReference(loss);
            assertThatThrownBy(() -> runtime.snapshot("fleet", "car"))
                    .isInstanceOf(RuntimeUnavailableException.class).hasCauseReference(loss);
        }
        execute(file, "DROP TRIGGER refuse_view");
        try (var recovered = sqlite(file, new Driver())) {
            assertThat(recovered.publish(INPUT).status()).isEqualTo(expiry ? "duplicate" : "committed");
        }
    }

    @Test
    void failedFreshnessRecoveryRollsBackAndReleasesStoreAndDriver() throws Exception {
        var file = directory.resolve("recovery.sqlite");
        try (var initial = sqlite(file, new Driver())) {
            initial.publish(INPUT);
        }
        clock.advance(100);
        execute(file, BLOCK_WRITE);
        var driver = new Driver();
        assertThatThrownBy(() -> sqlite(file, driver)).isInstanceOf(RuntimeUnavailableException.class)
                .hasStackTraceContaining("injected write failure");
        assertThat(driver.closes).isOne();
        assertThat(driver.joins).isOne();
        execute(file, "DROP TRIGGER refuse_view");
        try (var recovered = sqlite(file, new Driver())) {
            assertThat(recovered.snapshot("fleet", "car").orElseThrow().version()).isEqualTo(2);
        }
    }

    @Test
    void startupPreservesStoreOpenFailureWhenAlarmCleanupAlsoFails() {
        var cleanup = new IllegalStateException("driver close");
        var driver = new Driver() {
            public void close() {
                super.close();
                throw cleanup;
            }
        };
        var problem = catchThrowable(() -> sqlite(directory.resolve("missing/db.sqlite"), driver));
        assertThat(problem).isInstanceOf(RuntimeUnavailableException.class);
        assertThat(problem.getCause()).hasMessage("Cannot open SQLite database");
        assertThat(problem.getCause().getSuppressed()).containsExactly(cleanup);
        assertThat(driver.closes).isOne();
        assertThat(driver.joins).isOne();
    }

    @Test
    void rejectedRecoveryAlarmReleasesAlreadyDispatchedWakeAndExclusivity() {
        var file = directory.resolve("scheduled.sqlite");
        try (var initial = sqlite(file, new Driver())) {
            initial.publish(INPUT);
        }
        var rejection = new RejectedExecutionException("startup schedule");
        var driver = new Driver() {
            Thread dispatched;

            public Task schedule(Runnable wake, long delay) {
                dispatched = Thread.startVirtualThread(wake);
                throw rejection;
            }

            public boolean awaitTermination(long timeout, TimeUnit unit) throws InterruptedException {
                unit.timedJoin(dispatched, timeout);
                return !dispatched.isAlive();
            }
        };
        assertThatThrownBy(() -> sqlite(file, driver))
                .isInstanceOf(RuntimeUnavailableException.class).hasCauseReference(rejection);
        assertThat(rejection.getSuppressed()).isEmpty();
        assertThat(driver.dispatched.isAlive()).isFalse();
        assertThat(driver.closes).isOne();
        try (var recovered = sqlite(file, new Driver())) {
            assertThat(recovered.publish(INPUT).status()).isEqualTo("duplicate");
        }
    }

    @Test
    void admittedPublicationFinishesBeforeShutdown() throws Exception {
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var driver = new Driver() {
            public Task schedule(Runnable wake, long delay) {
                entered.countDown();
                try {
                    if (!release.await(5, TimeUnit.SECONDS)) throw new AssertionError("publication not released");
                } catch (InterruptedException interrupted) {
                    throw new AssertionError(interrupted);
                }
                return super.schedule(wake, delay);
            }
        };
        var runtime = EmbeddedRuntimeOwner.open(config(), "", clock, driver);
        var publication = new FutureTask<>(() -> runtime.publish(INPUT));
        var closing = new CountDownLatch(1);
        var close = new FutureTask<Void>(() -> {
            closing.countDown();
            runtime.close();
        }, null);
        Thread.startVirtualThread(publication);
        try {
            assertThat(entered.await(5, TimeUnit.SECONDS)).isTrue();
            Thread.startVirtualThread(close);
            assertThat(closing.await(5, TimeUnit.SECONDS)).isTrue();
            assertThat(close.isDone()).isFalse();
        } finally {
            release.countDown();
        }
        assertThat(publication.get(5, TimeUnit.SECONDS).status()).isEqualTo("applied");
        close.get(5, TimeUnit.SECONDS);
        assertThat(driver.closes).isOne();
        assertThatThrownBy(() -> runtime.publish(INPUT)).isInstanceOf(RuntimeClosedException.class);
    }

    @Test
    void closeJoinsOutsideCoordinatorAndRefusesAdmissionWhileJoining() throws Exception {
        var joining = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var driver = new Driver() {
            public boolean awaitTermination(long timeout, TimeUnit unit) throws InterruptedException {
                joining.countDown();
                return release.await(timeout, unit);
            }
        };
        var runtime = EmbeddedRuntimeOwner.open(config(), "", clock, driver);
        runtime.publish(INPUT);
        var close = new FutureTask<Void>(runtime::close, null);
        Thread.startVirtualThread(close);
        try {
            assertThat(joining.await(5, TimeUnit.SECONDS)).isTrue();
            assertThatThrownBy(() -> runtime.publish(INPUT)).isInstanceOf(RuntimeClosedException.class);
            // A dispatched callback can still need the coordinator after shutdown has begun.
            driver.manual.pending.getFirst().wake.run();
        } finally {
            release.countDown();
        }
        close.get(5, TimeUnit.SECONDS);
        runtime.close();
        assertThat(driver.closes).isOne();
    }

    @Test
    void interruptedJoinRetriesWithinOriginalBudgetAndRestoresInterrupt() {
        var driver = new Driver() {
            public boolean awaitTermination(long timeout, TimeUnit unit) throws InterruptedException {
                joins++;
                assertThat(unit.toNanos(timeout)).isBetween(1L, TimeUnit.SECONDS.toNanos(5));
                if (Thread.interrupted()) throw new InterruptedException();
                return true;
            }
        };
        var runtime = EmbeddedRuntimeOwner.open(config(), "", clock, driver);
        Thread.currentThread().interrupt();
        try {
            runtime.close();
            assertThat(Thread.currentThread().isInterrupted()).isTrue();
        } finally {
            Thread.interrupted();
        }
        assertThat(driver.joins).isEqualTo(2);
        assertThat(driver.closes).isOne();
    }

    @Test
    void concurrentCloseReportsOneStableFailureAndStillReleasesSqlite() throws Exception {
        var cleanup = new IllegalStateException("driver close");
        var driver = new Driver() {
            public void close() {
                super.close();
                throw cleanup;
            }

            public boolean awaitTermination(long timeout, TimeUnit unit) {
                joins++;
                return false;
            }
        };
        var file = directory.resolve("close.sqlite");
        var runtime = sqlite(file, driver);
        var other = new FutureTask<>(() -> catchThrowable(runtime::close));
        Thread.startVirtualThread(other);
        var failure = catchThrowable(runtime::close);
        assertThat(failure).isInstanceOf(RuntimeCloseException.class).hasCauseReference(cleanup);
        assertThat(other.get(5, TimeUnit.SECONDS)).isSameAs(failure);
        assertThat(cleanup.getSuppressed()).singleElement().isInstanceOf(TimeoutException.class);
        assertThat(driver.closes).isOne();
        assertThat(driver.joins).isOne();
        assertThatThrownBy(() -> runtime.snapshot("fleet", "car")).isInstanceOf(RuntimeClosedException.class);
        try (var recovered = sqlite(file, new Driver())) {
            assertThat(recovered.publish(INPUT).status()).isEqualTo("committed");
        }
    }
}
