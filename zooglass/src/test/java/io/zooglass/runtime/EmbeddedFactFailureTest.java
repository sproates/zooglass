package io.zooglass.runtime;

import static io.zooglass.runtime.ProgressFailureTests.execute;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.RuntimeClosedException;
import io.zooglass.embedded.RuntimeUnavailableException;
import io.zooglass.embedded.SubscriptionClosedException;
import java.nio.file.Path;
import java.time.Duration;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.json.JsonMapper;

@Timeout(20)
class EmbeddedFactFailureTest {
    private static final String INPUT = """
            {"sourceId":"match","epoch":"v1","sourceEntityId":"game","publicationSequence":1,
             "type":"goal","fact":{"birthSequence":1,"revision":1,"operation":"create"},"payload":{}}
            """;
    private static final String RETIRE = """
            {"viewId":"corrected","entityId":"game","fields":["goals"],"minimumBirthSequence":2}
            """;
    private static final JsonMapper JSON = new JsonMapper();
    @TempDir Path directory;

    @Test
    void failedRetirementWakesReadersDiscardsQueuesAndRecoveryPreservesTheUnretiredFact() throws Exception {
        var file = directory.resolve("retirement.sqlite");
        var options = EmbeddedOptions.sqlite(file, 2);
        String config = JSON.writeValueAsString(FactFixtures.configuration("sqlite", 10, false));
        try (var initial = EmbeddedRuntime.open(config, options)) {
            assertThat(initial.publish(INPUT).version()).isEqualTo(1L);
        }
        execute(file, """
                CREATE TRIGGER refuse_retirement BEFORE INSERT ON views
                BEGIN SELECT RAISE(ABORT, 'retirement storage failure'); END
                """);
        try (var owner = EmbeddedRuntime.open(config, options);
                var waiting = owner.subscribe("corrected", "game");
                var queued = owner.subscribe("corrected", "game")) {
            waiting.next(Duration.ZERO).orElseThrow();
            var result = new FutureTask<>(() -> {
                try {
                    waiting.next(Duration.ofDays(1));
                    throw new AssertionError("A failed retirement must terminate the reader");
                } catch (SubscriptionClosedException closed) {
                    return closed.reason();
                }
            });
            var thread = new Thread(result, "embedded-retirement-reader");
            thread.start();
            try {
                long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
                while (thread.getState() != Thread.State.TIMED_WAITING && thread.isAlive()
                        && System.nanoTime() < deadline) Thread.sleep(1);
                assertThat(thread.getState()).isEqualTo(Thread.State.TIMED_WAITING);
                assertThatThrownBy(() -> owner.retireFacts(RETIRE)).isInstanceOf(RuntimeUnavailableException.class)
                        .hasStackTraceContaining("retirement storage failure");
                assertThat(result.get(5, TimeUnit.SECONDS)).isEqualTo(SubscriptionClosedException.Reason.RUNTIME_FAILED);
                assertThatThrownBy(() -> queued.next(Duration.ZERO)).isInstanceOfSatisfying(
                        SubscriptionClosedException.class,
                        closed -> assertThat(closed.reason()).isEqualTo(SubscriptionClosedException.Reason.RUNTIME_FAILED));
                assertThatThrownBy(() -> owner.retireFacts(null)).isInstanceOf(RuntimeUnavailableException.class);
                assertThatThrownBy(() -> owner.publish(INPUT)).isInstanceOf(RuntimeUnavailableException.class);
                assertThatThrownBy(() -> owner.advanceProgress("{}")).isInstanceOf(RuntimeUnavailableException.class);
                owner.close();
                assertThatThrownBy(() -> waiting.next(Duration.ZERO)).isInstanceOfSatisfying(
                        SubscriptionClosedException.class,
                        closed -> assertThat(closed.reason()).isEqualTo(SubscriptionClosedException.Reason.RUNTIME_FAILED));
            } finally {
                thread.interrupt();
                thread.join(5000);
                assertThat(thread.isAlive()).isFalse();
            }
        }
        execute(file, "DROP TRIGGER refuse_retirement");
        try (var recovered = EmbeddedRuntime.open(config, options)) {
            var state = JSON.readTree(recovered.snapshot("corrected", "game").orElseThrow().json());
            assertThat(state.path("version").longValue()).isEqualTo(1);
            assertThat(state.at("/status/fields/goals/facts/minimumBirthSequence").longValue()).isEqualTo(1);
            assertThat(state.at("/data/goals")).hasSize(1);
            assertThat(recovered.publish(INPUT).status()).isEqualTo("duplicate");
            assertThat(recovered.retireFacts(RETIRE).status()).isEqualTo("committed");
            assertThat(recovered.retireFacts(RETIRE).status()).isEqualTo("unchanged");
        }
    }

    @Test
    void rejectedControlLeavesSubscriptionUsableAndClosedOwnerChecksAdmissionBeforeParsing() throws Exception {
        String config = JSON.writeValueAsString(FactFixtures.configuration("memory", 10, false));
        var owner = EmbeddedRuntime.open(config, EmbeddedOptions.memory(1));
        try (owner; var subscription = owner.subscribe("corrected", "game")) {
            subscription.next(Duration.ZERO).orElseThrow();
            assertThat(owner.retireFacts(RETIRE.replace("corrected", "missing")).reason()).isEqualTo("unknownView");
            assertThat(subscription.next(Duration.ZERO)).isEmpty();
            owner.publish(INPUT);
            assertThat(subscription.next(Duration.ZERO).orElseThrow().version()).isEqualTo(1);
            owner.retireFacts(RETIRE);
            var state = JSON.readTree(subscription.next(Duration.ZERO).orElseThrow().json());
            assertThat(state.at("/data/goals")).isEmpty();
            assertThat(state.at("/status/fields/goals/facts/minimumBirthSequence").longValue()).isEqualTo(2);
            assertThat(owner.retireFacts(RETIRE).status()).isEqualTo("unchanged");
            assertThat(subscription.next(Duration.ZERO)).isEmpty();
        }
        assertThatThrownBy(() -> owner.retireFacts(null)).isInstanceOf(RuntimeClosedException.class);
        assertThatThrownBy(() -> owner.retireFacts(RETIRE)).isInstanceOf(RuntimeClosedException.class);
    }
}
