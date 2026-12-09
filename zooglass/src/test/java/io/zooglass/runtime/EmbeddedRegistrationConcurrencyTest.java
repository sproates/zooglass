package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import io.zooglass.embedded.RuntimeClosedException;
import io.zooglass.embedded.SubscriptionClosedException;
import io.zooglass.embedded.ViewRegistrationResult;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.function.UnaryOperator;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;

@Timeout(20)
class EmbeddedRegistrationConcurrencyTest {
    private static final String VIEW = """
            {"id":"added","fields":{"position":{"sourceId":"fleet","type":"position",
             "mode":"latestBySequence","freshness":{"mode":"receiptAge","staleAfterMillis":100}}}}
            """;
    private static final String INPUT = """
            {"sourceId":"fleet","epoch":"v1","sourceEntityId":"car","publicationSequence":1,
             "type":"position","payload":{"speed":12}}
            """;
    @TempDir Path directory;
    private final ReceiptAgeTests.Clock clock = new ReceiptAgeTests.Clock();
    private final List<Thread> workers = new ArrayList<>();

    @AfterEach
    void joinEveryControlledCaller() throws Exception {
        for (var worker : workers) {
            worker.join(5000);
            if (worker.isAlive()) {
                worker.interrupt();
                worker.join(5000);
            }
            assertThat(worker.isAlive()).isFalse();
        }
    }

    @ParameterizedTest
    @CsvSource({"memory,false", "memory,true", "sqlite,false", "sqlite,true"})
    void sameIdRequestsSerializeToOneInstallation(String storage, boolean different) throws Exception {
        var barrier = new Barrier();
        try (var owner = owner(storage, barrier)) {
            var first = launch(() -> owner.registerView(VIEW));
            try {
                barrier.awaitEntered();
                String secondView = different ? VIEW.replace("latestBySequence", "arrival") : VIEW;
                var second = launch(() -> owner.registerView(secondView));
                second.awaitBlocked();
                barrier.release();
                assertThat(first.result()).isEqualTo(ViewRegistrationResult.REGISTERED);
                assertThat(second.result()).isEqualTo(different
                        ? ViewRegistrationResult.CONFLICT : ViewRegistrationResult.UNCHANGED);
                assertThat(owner.publish(INPUT).targets()).extracting(target -> target.viewId())
                        .containsExactly("base", "added");
            } finally {
                barrier.release();
            }
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void publicationWaitingForRegistrationSeesTheInstalledDefinition(String storage) throws Exception {
        var barrier = new Barrier();
        try (var owner = owner(storage, barrier)) {
            var registration = launch(() -> owner.registerView(VIEW));
            try {
                barrier.awaitEntered();
                var publication = launch(() -> owner.publish(INPUT));
                publication.awaitBlocked();
                barrier.release();
                assertThat(registration.result()).isEqualTo(ViewRegistrationResult.REGISTERED);
                assertThat(publication.result().targets()).extracting(target -> target.viewId())
                        .containsExactly("base", "added");
                assertThat(owner.snapshot("added", "car").orElseThrow().version()).isEqualTo(1);
            } finally {
                barrier.release();
            }
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void registrationWaitingForPublicationDoesNotBackfillItsCommittedInput(String storage) throws Exception {
        var barrier = new Barrier();
        var alarms = new FreshnessSchedulingTests.ManualAlarms(clock);
        try (var owner = EmbeddedRuntimeOwner.openLazy(configuration(storage), database(), clock, () -> alarms, 1)) {
            pausePublicationInstall(owner, barrier);
            var publication = launch(() -> owner.publish(INPUT));
            try {
                barrier.awaitEntered();
                var registration = launch(() -> owner.registerView(VIEW));
                registration.awaitBlocked();
                barrier.release();
                assertThat(publication.result().targets()).extracting(target -> target.viewId()).containsExactly("base");
                assertThat(registration.result()).isEqualTo(ViewRegistrationResult.REGISTERED);
                assertThat(owner.snapshot("added", "car").orElseThrow().version()).isZero();
                assertThat(owner.publish(INPUT).status()).isEqualTo("duplicate");
                assertThat(owner.snapshot("added", "car").orElseThrow().version()).isZero();
            } finally {
                barrier.release();
            }
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void subscriptionWaitsForRegistrationThenReceivesBaselineBeforeUpdate(String storage) throws Exception {
        var barrier = new Barrier();
        try (var owner = owner(storage, barrier)) {
            assertThatThrownBy(() -> owner.subscribe("added", "car")).isInstanceOf(IllegalArgumentException.class);
            var registration = launch(() -> owner.registerView(VIEW));
            try {
                barrier.awaitEntered();
                var opening = launch(() -> owner.subscribe("added", "car"));
                opening.awaitBlocked();
                barrier.release();
                assertThat(registration.result()).isEqualTo(ViewRegistrationResult.REGISTERED);
                try (var reader = opening.result()) {
                    owner.publish(INPUT);
                    assertThat(reader.next(Duration.ZERO).orElseThrow().version()).isZero();
                    assertThat(reader.next(Duration.ZERO).orElseThrow().version()).isEqualTo(1);
                    assertThat(reader.next(Duration.ZERO)).isEmpty();
                }
            } finally {
                barrier.release();
            }
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void admittedRegistrationFinishesBeforeCloseAndExistingReaderTerminates(String storage) throws Exception {
        var barrier = new Barrier();
        try (var owner = owner(storage, barrier); var reader = owner.subscribe("base", "car")) {
            var registration = launch(() -> owner.registerView(VIEW));
            try {
                barrier.awaitEntered();
                var closing = launch(() -> { owner.close(); return null; });
                closing.awaitBlocked();
                barrier.release();
                assertThat(registration.result()).isEqualTo(ViewRegistrationResult.REGISTERED);
                closing.result();
                assertThatThrownBy(() -> owner.registerView(null)).isInstanceOf(RuntimeClosedException.class);
                assertThatThrownBy(() -> reader.next(Duration.ZERO)).isInstanceOfSatisfying(
                        SubscriptionClosedException.class,
                        closed -> assertThat(closed.reason()).isEqualTo(SubscriptionClosedException.Reason.RUNTIME_CLOSED));
            } finally {
                barrier.release();
            }
        }
    }

    @Test
    void registrationIsRefusedWhileCloseJoinsOutsideTheCoordinatorMonitor() throws Exception {
        var joining = new Barrier();
        var manual = new FreshnessSchedulingTests.ManualAlarms(clock);
        var driver = new AlarmScheduler() {
            public Task schedule(Runnable wake, long delay) { return manual.schedule(wake, delay); }
            public void close() { manual.close(); }
            public boolean awaitTermination(long timeout, TimeUnit unit) {
                joining.pause();
                return true;
            }
        };
        try (var owner = EmbeddedRuntimeOwner.openLazy(configuration("memory"), "", clock, () -> driver, 1)) {
            owner.registerView(VIEW);
            var closing = launch(() -> { owner.close(); return null; });
            try {
                joining.awaitEntered();
                assertThatThrownBy(() -> owner.registerView(null)).isInstanceOf(RuntimeClosedException.class);
                assertThatThrownBy(() -> owner.registerView(VIEW)).isInstanceOf(RuntimeClosedException.class);
            } finally {
                joining.release();
            }
            closing.result();
        }
    }

    private EmbeddedRuntimeOwner owner(String storage, Barrier barrier) {
        return EmbeddedRuntimeOwner.openLazy(configuration(storage), database(), clock, () -> {
            barrier.pause();
            return new FreshnessSchedulingTests.ManualAlarms(clock);
        }, 1);
    }

    private String database() { return directory.resolve("state.sqlite").toString(); }

    private static RuntimeConfiguration configuration(String storage) {
        return new RuntimeConfiguration(2, storage, 20, 20, 20,
                List.of(new RuntimeConfiguration.Source("fleet", "v1")),
                List.of(new RuntimeConfiguration.View("base", Map.of("position",
                        new RuntimeConfiguration.Field("fleet", "position", "latestBySequence")))));
    }

    private static void pausePublicationInstall(EmbeddedRuntimeOwner owner, Barrier barrier) throws Exception {
        var ownerField = EmbeddedRuntimeOwner.class.getDeclaredField("coordinator");
        ownerField.setAccessible(true);
        var coordinator = ownerField.get(owner);
        var storageField = ViewCoordinator.class.getDeclaredField("storage");
        storageField.setAccessible(true);
        var original = (StateStore) storageField.get(coordinator);
        storageField.set(coordinator, new StateStore() {
            public StateImage current() { return original.current(); }
            public void install(StateImage next) { original.install(next); barrier.pause(); }
            public void configure(RuntimeConfiguration configuration, UnaryOperator<StateImage> prepare) {
                original.configure(configuration, prepare);
            }
            public boolean durable() { return original.durable(); }
            public void close() { original.close(); }
        });
    }

    private <T> Running<T> launch(Callable<T> action) {
        var result = new FutureTask<>(action);
        var thread = Thread.ofPlatform().daemon().start(result);
        workers.add(thread);
        return new Running<>(thread, result);
    }

    private record Running<T>(Thread thread, FutureTask<T> future) {
        T result() throws Exception { return future.get(5, TimeUnit.SECONDS); }

        void awaitBlocked() throws Exception {
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
            while (thread.getState() != Thread.State.BLOCKED && !future.isDone() && System.nanoTime() < deadline)
                Thread.sleep(1); // Poll an observed monitor state; elapsed time never establishes ordering.
            assertThat(thread.getState()).isEqualTo(Thread.State.BLOCKED);
        }
    }

    private static final class Barrier {
        private final CountDownLatch entered = new CountDownLatch(1);
        private final CountDownLatch released = new CountDownLatch(1);

        void pause() {
            entered.countDown();
            try {
                if (!released.await(5, TimeUnit.SECONDS)) throw new AssertionError("Barrier was not released");
            } catch (InterruptedException failure) {
                Thread.currentThread().interrupt();
                throw new AssertionError(failure);
            }
        }

        void awaitEntered() throws Exception { assertThat(entered.await(5, TimeUnit.SECONDS)).isTrue(); }
        void release() { released.countDown(); }
    }
}
