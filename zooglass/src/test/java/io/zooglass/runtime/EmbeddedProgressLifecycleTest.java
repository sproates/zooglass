package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static io.zooglass.runtime.ProgressFailureTests.execute;

import io.zooglass.embedded.RuntimeClosedException;
import io.zooglass.embedded.RuntimeUnavailableException;
import io.zooglass.embedded.SubscriptionClosedException;
import java.nio.file.Path;
import java.time.Duration;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.json.JsonMapper;

@Timeout(20)
class EmbeddedProgressLifecycleTest {
    private static final String INPUT = """
            {"sourceId":"fleet","epoch":"v1","sourceEntityId":"car",
             "publicationSequence":1,"type":"position","payload":{"speed":12}}
            """;
    private static final String CONTROL = """
            {"sourceId":"fleet","epoch":"v1","sourceEntityId":"car","throughSequence":1}
            """;
    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(strings = {"duplicate", "unknownSource", "malformed"})
    void expiryOrderingIsPreservedWithoutRefreshingReceiptAge(String operation) throws Exception {
        var clock = new ReceiptAgeTests.Clock();
        try (var owner = EmbeddedRuntimeOwner.open(configuration("memory"), "", clock,
                new FreshnessSchedulingTests.ManualAlarms(clock));
                var subscription = owner.subscribe("fleet", "car")) {
            subscription.next(Duration.ZERO);
            owner.publish(INPUT);
            var fresh = subscription.next(Duration.ZERO).orElseThrow();
            assertThat(owner.advanceProgress(CONTROL).version()).isEqualTo(2L);
            subscription.next(Duration.ZERO).orElseThrow();
            clock.advance(100);
            var result = owner.advanceProgress(switch (operation) {
                case "duplicate" -> CONTROL;
                case "unknownSource" -> CONTROL.replace("fleet", "missing");
                default -> "{}";
            });
            if (operation.equals("malformed")) {
                assertThat(result.version()).isNull();
                assertThat(subscription.next(Duration.ZERO)).isEmpty();
                return;
            }
            assertThat(result.status()).isEqualTo(operation.equals("duplicate") ? "duplicate" : "rejected");
            assertThat(result.version()).isEqualTo(operation.equals("duplicate") ? 2L : 3L);
            assertThat(result.changedViews()).isEmpty();
            var expired = subscription.next(Duration.ZERO).orElseThrow();
            var json = new JsonMapper();
            assertThat(expired.version()).isEqualTo(3);
            assertThat(json.readTree(expired.json()).at("/status/fields/position/freshness").asText()).isEqualTo("stale");
            assertThat(json.readTree(expired.json()).at("/status/fields/position/receivedAtMillis"))
                    .isEqualTo(json.readTree(fresh.json()).at("/status/fields/position/receivedAtMillis"));
            assertThat(subscription.next(Duration.ZERO)).isEmpty();
        }
    }

    @Test
    void failedControlTerminatesWaitingSubscriptionsAndRejectsFurtherAdmission() throws Exception {
        var file = directory.resolve("failure.sqlite");
        var clock = new ReceiptAgeTests.Clock();
        try (var initial = EmbeddedRuntimeOwner.open(configuration("sqlite"), file.toString(), clock,
                new FreshnessSchedulingTests.ManualAlarms(clock))) {
            initial.publish(INPUT);
        }
        execute(file, """
                CREATE TRIGGER refuse_progress BEFORE INSERT ON views
                BEGIN SELECT RAISE(ABORT, 'progress storage failure'); END
                """);
        try (var owner = EmbeddedRuntimeOwner.open(configuration("sqlite"), file.toString(), clock,
                new FreshnessSchedulingTests.ManualAlarms(clock));
                var subscription = owner.subscribe("fleet", "car")) {
            subscription.next(Duration.ZERO);
            var waiting = new FutureTask<>(() -> {
                try {
                    subscription.next(Duration.ofDays(1));
                    throw new AssertionError("Failure must terminate the reader");
                } catch (SubscriptionClosedException failure) {
                    return failure.reason();
                }
            });
            var thread = new Thread(waiting);
            thread.start();
            try {
                awaitState(thread, Thread.State.TIMED_WAITING);
                assertThatThrownBy(() -> owner.advanceProgress(CONTROL))
                        .isInstanceOf(RuntimeUnavailableException.class).hasStackTraceContaining("progress storage failure");
                assertThat(waiting.get(5, TimeUnit.SECONDS)).isEqualTo(SubscriptionClosedException.Reason.RUNTIME_FAILED);
                assertThatThrownBy(() -> owner.advanceProgress(null)).isInstanceOf(RuntimeUnavailableException.class);
                assertThatThrownBy(() -> owner.publish(INPUT)).isInstanceOf(RuntimeUnavailableException.class);
            } finally {
                thread.interrupt();
                thread.join(5000);
                assertThat(thread.isAlive()).isFalse();
            }
        }
        execute(file, "DROP TRIGGER refuse_progress");
        try (var recovered = EmbeddedRuntimeOwner.open(configuration("sqlite"), file.toString(), clock,
                new FreshnessSchedulingTests.ManualAlarms(clock))) {
            assertThat(recovered.advanceProgress(CONTROL).status()).isEqualTo("committed");
            assertThat(recovered.advanceProgress(CONTROL).version()).isEqualTo(2L);
        }
    }

    @Test
    void admittedControlCompletesBeforeCloseAndLaterCallsAreRejected() throws Exception {
        var clock = new ReceiptAgeTests.Clock();
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var manual = new FreshnessSchedulingTests.ManualAlarms(clock);
        var driver = new AlarmScheduler() {
            boolean block;
            public Task schedule(Runnable wake, long delay) {
                if (block) {
                    entered.countDown();
                    try {
                        if (!release.await(5, TimeUnit.SECONDS)) throw new AssertionError("Control not released");
                    } catch (InterruptedException failure) { throw new AssertionError(failure); }
                }
                block = true;
                var task = manual.schedule(wake, delay);
                // Model a completed alarm awaiting replacement, without executing expiry.
                return new Task() {
                    public boolean isDone() { return true; }
                    public void cancel() { task.cancel(); }
                };
            }
            public void close() { manual.close(); }
        };
        var owner = EmbeddedRuntimeOwner.open(configuration("memory"), "", clock, driver);
        owner.publish(INPUT);
        // The completed alarm is replaced during control admission under the monitor.
        var control = new FutureTask<>(() -> owner.advanceProgress(CONTROL));
        var controlThread = new Thread(control);
        var closing = new FutureTask<Void>(owner::close, null);
        var closeThread = new Thread(closing);
        try (owner) {
            controlThread.start();
            try {
                assertThat(entered.await(5, TimeUnit.SECONDS)).isTrue();
                closeThread.start();
                awaitState(closeThread, Thread.State.BLOCKED);
                assertThat(closing.isDone()).isFalse();
                release.countDown();
                assertThat(control.get(5, TimeUnit.SECONDS).status()).isEqualTo("applied");
                closing.get(5, TimeUnit.SECONDS);
                assertThatThrownBy(() -> owner.advanceProgress(null)).isInstanceOf(RuntimeClosedException.class);
                assertThatThrownBy(() -> owner.publish(INPUT)).isInstanceOf(RuntimeClosedException.class);
            } finally {
                release.countDown();
                controlThread.join(5000);
                closeThread.join(5000);
                assertThat(controlThread.isAlive()).isFalse();
                assertThat(closeThread.isAlive()).isFalse();
            }
        }
    }

    private static void awaitState(Thread thread, Thread.State expected) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (thread.getState() != expected && thread.isAlive() && System.nanoTime() < deadline) Thread.sleep(1);
        assertThat(thread.getState()).isEqualTo(expected);
    }

    private static RuntimeConfiguration configuration(String storage) {
        return RuntimeConfiguration.parseConfiguration("""
                {"contractVersion":2,"storage":"%s","maxStreams":10,"identityWindow":10,"maxHistoryEntries":5,
                 "sources":[{"id":"fleet","epoch":"v1","progress":{"mode":"contiguousSequence",
                   "startSequence":1,"maxReceivedRanges":5,"maxMissingRanges":5}}],
                 "views":[{"id":"fleet","fields":{"position":{"sourceId":"fleet","type":"position",
                   "mode":"latestBySequence","freshness":{"mode":"receiptAge","staleAfterMillis":100}}}}]}
                """.formatted(storage));
    }
}
