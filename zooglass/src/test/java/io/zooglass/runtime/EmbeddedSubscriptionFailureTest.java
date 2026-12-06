package io.zooglass.runtime;

import static io.zooglass.runtime.FreshnessSchedulingTests.config;
import static io.zooglass.runtime.ProgressFailureTests.execute;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.assertj.core.api.Assertions.catchThrowable;
import static org.junit.jupiter.api.Assertions.assertThrows;

import io.zooglass.embedded.EmbeddedSubscription;
import io.zooglass.embedded.RuntimeUnavailableException;
import io.zooglass.embedded.SubscriptionClosedException;
import java.nio.file.Path;
import java.time.Duration;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

@Timeout(20)
class EmbeddedSubscriptionFailureTest {
    private static final String INPUT = """
            {"sourceId":"fleet","epoch":"v1","sourceEntityId":"car",
             "publicationSequence":1,"type":"position","payload":{"speed":12}}
            """;
    private static final String BLOCK_WRITE = """
            CREATE TRIGGER refuse_view BEFORE INSERT ON views
            BEGIN SELECT RAISE(ABORT, 'subscription storage failure'); END
            """;

    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(strings = {"publish", "snapshot", "alarm", "subscribe"})
    void storageFailureWakesReadersDiscardsQueuedDataAndRetainsItsReasonAfterClose(String operation)
            throws Exception {
        var file = directory.resolve(operation + ".sqlite");
        var clock = new ReceiptAgeTests.Clock();
        boolean expiry = !operation.equals("publish");
        try (var initial = open(file, clock, new FreshnessSchedulingTests.ManualAlarms(clock))) {
            if (expiry) assertThat(initial.publish(INPUT).status()).isEqualTo("committed");
        }
        execute(file, BLOCK_WRITE);
        var alarms = new FreshnessSchedulingTests.ManualAlarms(clock);
        try (var runtime = open(file, clock, alarms);
                var waiting = runtime.subscribe("fleet", "car");
                var queued = runtime.subscribe("fleet", "car")) {
            assertThat(waiting.next(Duration.ZERO)).isPresent();
            var result = new FutureTask<>(() -> {
                try {
                    waiting.next(Duration.ofDays(1));
                    throw new AssertionError("A failed runtime must not deliver another snapshot");
                } catch (SubscriptionClosedException failure) {
                    return failure.reason();
                }
            });
            var reader = new Thread(result, "embedded-storage-failure-reader");
            reader.start();
            try {
                awaitWaiting(reader);
                clock.advance(100);
                Throwable loss;
                if (operation.equals("alarm")) {
                    // Dispatch the scheduled callback on a separate thread, without a facade call.
                    var dispatch = new FutureTask<>(() -> catchThrowable(alarms::dispatchDue));
                    Thread.startVirtualThread(dispatch);
                    loss = dispatch.get(5, TimeUnit.SECONDS);
                } else {
                    var reported = catchThrowable(() -> {
                        switch (operation) {
                            case "publish" -> runtime.publish(INPUT);
                            case "snapshot" -> runtime.snapshot("fleet", "car");
                            case "subscribe" -> runtime.subscribe("fleet", "car");
                            default -> throw new AssertionError(operation);
                        }
                    });
                    assertThat(reported).isInstanceOf(RuntimeUnavailableException.class);
                    loss = reported.getCause();
                }
                assertThat(loss).isInstanceOf(StorageUnavailable.class);
                assertThat(loss.getCause()).hasMessageContaining("subscription storage failure");
                assertThat(result.get(5, TimeUnit.SECONDS)).isEqualTo(SubscriptionClosedException.Reason.RUNTIME_FAILED);
                failed(queued); // Its queued baseline must have been discarded, not delivered.
                failed(waiting);
                assertThatThrownBy(() -> runtime.publish(INPUT)).isInstanceOf(RuntimeUnavailableException.class);
                assertThatThrownBy(() -> runtime.subscribe("fleet", "car")).isInstanceOf(RuntimeUnavailableException.class);
                runtime.close();
                failed(waiting);
                failed(queued);
            } finally {
                reader.interrupt();
                reader.join(5000);
                assertThat(reader.isAlive()).isFalse();
            }
        }
    }

    private static EmbeddedRuntimeOwner open(Path file, ReceiptAgeTests.Clock clock, AlarmScheduler alarms) {
        var definitions = config();
        var sqlite = new RuntimeConfiguration(2, "sqlite", 20, 20, 20,
                definitions.sources(), definitions.views());
        // Two existing handles plus a spare slot let opening exercise expiry rather than capacity refusal.
        return EmbeddedRuntimeOwner.open(sqlite, file.toString(), clock, alarms, 3);
    }

    private static void failed(EmbeddedSubscription subscription) {
        var failure = assertThrows(SubscriptionClosedException.class, () -> subscription.next(Duration.ZERO));
        assertThat(failure.reason()).isEqualTo(SubscriptionClosedException.Reason.RUNTIME_FAILED);
    }

    private static void awaitWaiting(Thread reader) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (reader.getState() != Thread.State.TIMED_WAITING && reader.isAlive() && System.nanoTime() < deadline) {
            Thread.sleep(1);
        }
        assertThat(reader.getState()).isEqualTo(Thread.State.TIMED_WAITING);
    }
}
