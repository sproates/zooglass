package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import io.zooglass.embedded.RuntimeUnavailableException;
import io.zooglass.embedded.RuntimeClosedException;
import java.nio.file.Path;
import java.sql.DriverManager;
import java.time.Duration;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.atomic.AtomicBoolean;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.json.JsonMapper;

@Timeout(20)
class EmbeddedFactRecoveryTest {
    private static final JsonMapper JSON = new JsonMapper();
    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(strings = {"record", "projection", "incompatible"})
    void invalidRecoveryReleasesStoreAndOwnedAlarmsWithoutReplacingRetainedState(String failure) throws Exception {
        var config = FactFixtures.configuration("sqlite", 10, true);
        var clock = new ReceiptAgeTests.Clock();
        Path file = directory.resolve("recovery.sqlite");
        String input = JSON.writeValueAsString(FactFixtures.event(1, 1, 1, "create", "{}"));
        try (var owner = EmbeddedRuntimeOwner.open(config, file.toString(), clock,
                new FreshnessSchedulingTests.ManualAlarms(clock))) {
            owner.publish(input);
        }
        String original = state(file);
        if (failure.equals("record")) {
            ProgressFailureTests.execute(file, "UPDATE views SET state=json_set(state, '$.facts.goals.records.\"1\".revision',0) WHERE view='corrected'");
        } else if (failure.equals("projection")) {
            ProgressFailureTests.execute(file, "UPDATE views SET state=json_set(state, '$.data.goals',json('[]'),'$.candidates.goals.match.value',json('[]')) WHERE view='corrected'");
        }
        var requested = failure.equals("incompatible") ? RuntimeConfiguration.parseConfiguration(
                JSON.writeValueAsString(config).replace("latestFactRevision", "firstFact")) : config;
        var manual = new FreshnessSchedulingTests.ManualAlarms(clock);
        boolean[] closed = {false};
        var alarms = new AlarmScheduler() {
            public Task schedule(Runnable wake, long delay) { return manual.schedule(wake, delay); }
            public void close() { closed[0] = true; manual.close(); }
        };
        String beforeFailedOpen = state(file);
        assertThatThrownBy(() -> EmbeddedRuntimeOwner.open(requested, file.toString(), clock, alarms))
                .isInstanceOf(RuntimeUnavailableException.class);
        assertThat(closed[0]).isTrue();
        assertThat(state(file)).isEqualTo(beforeFailedOpen);
        try (var connection = DriverManager.getConnection("jdbc:sqlite:" + file);
                var restore = connection.prepareStatement("UPDATE views SET state=? WHERE view='corrected'")) {
            restore.setString(1, original);
            restore.executeUpdate();
        }
        // The same file can be owned again: failed startup did not retain its process lock.
        try (var recovered = EmbeddedRuntimeOwner.open(config, file.toString(), clock,
                new FreshnessSchedulingTests.ManualAlarms(clock))) {
            assertThat(recovered.publish(input).status()).isEqualTo("duplicate");
            var value = JSON.readTree(recovered.snapshot("corrected", "game").orElseThrow().json());
            assertThat(value.at("/data/goals")).hasSize(1);
            assertThat(value.path("version").longValue()).isEqualTo(1);
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"unchanged", "rejected", "malformed"})
    void retirementKeepsTheOriginalFreshnessDeadlineAndValidControlsExpireBeforeReturning(String operation) throws Exception {
        var clock = new ReceiptAgeTests.Clock();
        var config = FactFixtures.configuration("memory", 10, true);
        String retire = JSON.writeValueAsString(FactFixtures.retire("corrected", 2));
        try (var owner = EmbeddedRuntimeOwner.open(config, "", clock,
                new FreshnessSchedulingTests.ManualAlarms(clock));
                var subscription = owner.subscribe("corrected", "game")) {
            subscription.next(Duration.ZERO);
            owner.publish(JSON.writeValueAsString(FactFixtures.event(1, 1, 1, "create", "{}")));
            var fresh = JSON.readTree(subscription.next(Duration.ZERO).orElseThrow().json());
            clock.advance(1000);
            assertThat(owner.retireFacts(retire).version()).isEqualTo(2L);
            var retired = JSON.readTree(subscription.next(Duration.ZERO).orElseThrow().json());
            assertThat(retired.at("/data/goals")).isEmpty();
            assertThat(retired.at("/status/fields/goals/receivedAtMillis"))
                    .isEqualTo(fresh.at("/status/fields/goals/receivedAtMillis"));
            clock.advance(4000);
            var result = owner.retireFacts(switch (operation) {
                case "unchanged" -> retire;
                case "rejected" -> retire.replace("corrected", "missing");
                default -> "{}";
            });
            if (operation.equals("malformed")) {
                assertThat(result.version()).isNull();
                assertThat(subscription.next(Duration.ZERO)).isEmpty();
                owner.snapshot("corrected", "game"); // Only this read now performs the due expiry.
            } else {
                assertThat(result.status()).isEqualTo(operation);
                assertThat(result.version()).isEqualTo(3L);
                assertThat(result.changedViews()).isEmpty();
            }
            var expired = JSON.readTree(subscription.next(Duration.ZERO).orElseThrow().json());
            assertThat(expired.path("version").longValue()).isEqualTo(3);
            assertThat(expired.at("/status/fields/goals/freshness").asText()).isEqualTo("stale");
            assertThat(expired.at("/status/fields/goals/receivedAtMillis"))
                    .isEqualTo(fresh.at("/status/fields/goals/receivedAtMillis"));
        }
    }

    @Test
    void admittedRetirementCompletesBeforeCloseAndNoLaterCallIsAdmitted() throws Exception {
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var armed = new AtomicBoolean();
        var base = new ReceiptAgeTests.Clock();
        var clock = new ReceiptClock() {
            public long monotonicMillis() { return base.monotonicMillis(); }
            public long wallMillis() {
                if (armed.compareAndSet(true, false)) {
                    entered.countDown();
                    try {
                        if (!release.await(5, TimeUnit.SECONDS)) throw new AssertionError("Retirement not released");
                    } catch (InterruptedException failure) { throw new AssertionError(failure); }
                }
                return base.wallMillis();
            }
        };
        try (var owner = EmbeddedRuntimeOwner.open(FactFixtures.configuration("memory", 10, true), "", clock,
                new FreshnessSchedulingTests.ManualAlarms(base))) {
            owner.publish(JSON.writeValueAsString(FactFixtures.event(1, 1, 1, "create", "{}")));
            armed.set(true);
            var retiring = new FutureTask<>(() -> owner.retireFacts(JSON.writeValueAsString(FactFixtures.retire("corrected", 2))));
            var closing = new FutureTask<Void>(owner::close, null);
            var retireThread = new Thread(retiring, "embedded-retire-race");
            var closeThread = new Thread(closing, "embedded-retire-close");
            retireThread.start();
            try {
                assertThat(entered.await(5, TimeUnit.SECONDS)).isTrue();
                closeThread.start();
                long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
                while (closeThread.getState() != Thread.State.BLOCKED && closeThread.isAlive()
                        && System.nanoTime() < deadline) Thread.sleep(1);
                assertThat(closeThread.getState()).isEqualTo(Thread.State.BLOCKED);
                release.countDown();
                assertThat(retiring.get(5, TimeUnit.SECONDS).status()).isEqualTo("applied");
                closing.get(5, TimeUnit.SECONDS);
                assertThatThrownBy(() -> owner.retireFacts(null)).isInstanceOf(RuntimeClosedException.class);
                assertThatThrownBy(() -> owner.publish("{}")).isInstanceOf(RuntimeClosedException.class);
            } finally {
                release.countDown();
                retireThread.join(5000);
                closeThread.join(5000);
                assertThat(retireThread.isAlive()).isFalse();
                assertThat(closeThread.isAlive()).isFalse();
            }
        }
    }

    private static String state(Path file) throws Exception {
        try (var connection = DriverManager.getConnection("jdbc:sqlite:" + file);
                var query = connection.createStatement();
                var rows = query.executeQuery("SELECT state FROM views WHERE view='corrected'")) {
            assertThat(rows.next()).isTrue();
            return rows.getString(1);
        }
    }
}
