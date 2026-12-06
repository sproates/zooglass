package io.zooglass.embedded;

import static io.zooglass.embedded.EmbeddedFixtures.configuration;
import static io.zooglass.embedded.EmbeddedFixtures.publication;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;

class EmbeddedSubscriptionTests {
    @Test
    void slowHandleOverflowLeavesAnotherActiveReaderUsable() throws Exception {
        String config = configuration("memory").replaceFirst("\\{",
                "{\"delivery\":{\"maxQueuedMessages\":2},");
        try (var runtime = EmbeddedRuntime.open(config, EmbeddedOptions.memory(2));
             var slow = runtime.subscribe("view", "item");
             var current = runtime.subscribe("view", "item")) {
            assertThatThrownBy(() -> runtime.subscribe("view", "other"))
                    .isInstanceOf(IllegalStateException.class);
            current.next(Duration.ZERO);
            runtime.publish(publication(1, "{}"));
            assertThat(current.next(Duration.ZERO).orElseThrow().version()).isEqualTo(1);
            runtime.publish(publication(2, "{}"));
            terminal(slow, "OVERFLOW");
            assertThat(current.next(Duration.ZERO).orElseThrow().version()).isEqualTo(2);
            try (var replacement = runtime.subscribe("view", "item")) {
                assertThat(replacement.next(Duration.ZERO).orElseThrow().version()).isEqualTo(2);
                runtime.publish(publication(3, "{}"));
                assertThat(current.next(Duration.ZERO).orElseThrow().version()).isEqualTo(3);
                assertThat(replacement.next(Duration.ZERO).orElseThrow().version()).isEqualTo(3);
            }
        }
    }

    @Test
    void baselinePrecedesFifoUpdatesAndReturnedSnapshotsRemainDetached() throws Exception {
        try (var runtime = open(8, 1048576); var subscription = runtime.subscribe("view", "item")) {
            var baseline = runtime.snapshot("view", "item").orElseThrow();
            runtime.publish(publication(1, "{\"label\":\"first\"}"));
            var first = runtime.snapshot("view", "item").orElseThrow();
            runtime.publish(publication(2, "{\"label\":\"second\"}"));
            var second = runtime.snapshot("view", "item").orElseThrow();
            assertThat(subscription.next(Duration.ZERO)).contains(baseline);
            assertThat(subscription.next(Duration.ZERO)).contains(first);
            assertThat(subscription.next(Duration.ZERO)).contains(second);
            assertThat(subscription.next(Duration.ZERO)).isEmpty();
            assertThat(baseline.version()).isZero();
            assertThat(first.json()).contains("first").doesNotContain("second");
            runtime.publish(publication(2, "{\"label\":\"second\"}"));
            assertThat(subscription.next(Duration.ZERO)).isEmpty();
        }
    }

    @Test
    void countOverflowDiscardsQueuedItemsAndReleasesSlotForCurrentStateBaseline() throws Exception {
        try (var runtime = open(2, 1048576); var slow = runtime.subscribe("view", "item")) {
            runtime.publish(publication(1, "{}")); // Baseline and first update exactly fill the queue.
            runtime.publish(publication(2, "{}"));
            terminal(slow, "OVERFLOW");
            try (var replacement = runtime.subscribe("view", "item")) {
                assertThat(replacement.next(Duration.ZERO)).contains(runtime.snapshot("view", "item").orElseThrow());
            }
            slow.close();
            terminal(slow, "OVERFLOW");
        }
    }

    @Test
    void exactUtf8BaselineLimitIsInclusiveAndFailedOpeningDoesNotConsumeCapacity() throws Exception {
        int bytes;
        try (var measuring = open(4, 1048576)) {
            bytes = size(measuring.snapshot("view", "é🚢").orElseThrow());
        }
        try (var runtime = open(4, bytes); var exact = runtime.subscribe("view", "é🚢")) {
            assertThat(size(exact.next(Duration.ZERO).orElseThrow())).isEqualTo(bytes);
        }
        try (var runtime = open(4, bytes - 1)) {
            var failure = assertThrows(SubscriptionClosedException.class, () -> runtime.subscribe("view", "é🚢"));
            assertThat(failure.reason().name()).isEqualTo("SNAPSHOT_TOO_LARGE");
            try (var smaller = runtime.subscribe("view", "x")) {
                assertThat(smaller.next(Duration.ZERO)).isPresent();
            }
        }
    }

    @Test
    void byteBudgetCountsAllQueuedUtf8SnapshotsAndDequeueReturnsBudget() throws Exception {
        String input = publication(1, "{\"label\":\"é🚢\"}");
        int baselineBytes, updateBytes;
        try (var measuring = open(4, 1048576)) {
            baselineBytes = size(measuring.snapshot("view", "item").orElseThrow());
            measuring.publish(input);
            updateBytes = size(measuring.snapshot("view", "item").orElseThrow());
        }
        try (var runtime = open(4, baselineBytes + updateBytes);
                var exact = runtime.subscribe("view", "item")) {
            runtime.publish(input);
            assertThat(size(exact.next(Duration.ZERO).orElseThrow())).isEqualTo(baselineBytes);
            assertThat(size(exact.next(Duration.ZERO).orElseThrow())).isEqualTo(updateBytes);
            runtime.publish(publication(2, "{\"label\":\"é🚢\"}"));
            assertThat(exact.next(Duration.ZERO).orElseThrow().version()).isEqualTo(2);
        }
        try (var runtime = open(4, baselineBytes + updateBytes - 1);
                var overflow = runtime.subscribe("view", "item")) {
            runtime.publish(input);
            terminal(overflow, "OVERFLOW");
            try (var replacement = runtime.subscribe("view", "item")) {
                assertThat(replacement.next(Duration.ZERO).orElseThrow().version()).isEqualTo(1);
            }
        }
    }

    @Test
    void oversizedUpdateTerminatesOnlyItsSubscriptionAndReleasesCapacity() throws Exception {
        try (var runtime = open(4, 2048); var subscription = runtime.subscribe("view", "item")) {
            runtime.publish(publication(1, "{\"large\":\"" + "é".repeat(2048) + "\"}"));
            terminal(subscription, "SNAPSHOT_TOO_LARGE");
            assertThat(runtime.snapshot("view", "item").orElseThrow().version()).isEqualTo(1);
            try (var other = runtime.subscribe("view", "other")) {
                assertThat(other.next(Duration.ZERO).orElseThrow().version()).isZero();
            }
        }
    }

    @Test
    void invalidOpeningAndCapacityRefusalLeaveTheExistingHandleAndAvailableSlotsIntact() throws Exception {
        try (var runtime = open(4, 1048576)) {
            assertThatThrownBy(() -> runtime.subscribe("absent", "item")).isInstanceOf(IllegalArgumentException.class);
            assertThatThrownBy(() -> runtime.subscribe("", "item")).isInstanceOf(IllegalArgumentException.class);
            assertThatThrownBy(() -> runtime.subscribe("view", null)).isInstanceOf(IllegalArgumentException.class);
            try (var first = runtime.subscribe("view", "item")) {
                assertThatThrownBy(() -> runtime.subscribe("view", "other")).isInstanceOf(IllegalStateException.class);
                assertThat(first.next(Duration.ZERO)).isPresent();
                runtime.publish(publication(1, "{}"));
                assertThat(first.next(Duration.ZERO).orElseThrow().version()).isEqualTo(1);
            }
            try (var replacement = runtime.subscribe("view", "item")) {
                assertThat(replacement.next(Duration.ZERO).orElseThrow().version()).isEqualTo(1);
            }
        }
    }

    @Test
    void pollingTimeoutAndInvalidDurationsDoNotConsumeQueuedData() throws Exception {
        try (var runtime = open(4, 1048576); var subscription = runtime.subscribe("view", "item")) {
            assertThatThrownBy(() -> subscription.next(Duration.ofNanos(-1))).isInstanceOf(IllegalArgumentException.class);
            assertThatThrownBy(() -> subscription.next(Duration.ofSeconds(Long.MAX_VALUE))).isInstanceOf(IllegalArgumentException.class);
            assertThat(subscription.next(Duration.ZERO)).isPresent();
            assertThat(subscription.next(Duration.ZERO)).isEmpty();
            long start = System.nanoTime();
            assertThat(subscription.next(Duration.ofMillis(20))).isEmpty();
            assertThat(System.nanoTime() - start).isGreaterThanOrEqualTo(Duration.ofMillis(20).toNanos());
            runtime.publish(publication(1, "{}"));
            assertThat(subscription.next(Duration.ofDays(1))).isPresent();
        }
    }

    @Test
    void explicitCloseDiscardsPendingSnapshotsAndKeepsItsFirstTerminalReason() throws Exception {
        try (var runtime = open(4, 1048576)) {
            var subscription = runtime.subscribe("view", "item");
            runtime.publish(publication(1, "{}"));
            subscription.close();
            subscription.close();
            terminal(subscription, "CLOSED");
            try (var replacement = runtime.subscribe("view", "item")) {
                assertThat(replacement.next(Duration.ZERO).orElseThrow().version()).isEqualTo(1);
            }
            runtime.close();
            terminal(subscription, "CLOSED");
        }
    }

    @Test
    void waitingReaderIsExclusiveAndInterruptionLeavesTheHandleUsable() throws Exception {
        try (var runtime = open(4, 1048576); var subscription = runtime.subscribe("view", "item")) {
            subscription.next(Duration.ZERO);
            var task = new FutureTask<>(() -> subscription.next(Duration.ofDays(1)));
            var reader = new Thread(task, "embedded-subscription-reader");
            reader.start();
            try {
                awaitWaiting(reader);
                assertThatThrownBy(() -> subscription.next(Duration.ZERO)).isInstanceOf(IllegalStateException.class);
                reader.interrupt();
                assertThat(assertThrows(ExecutionException.class, () -> task.get(5, TimeUnit.SECONDS)).getCause())
                        .isInstanceOf(InterruptedException.class);
                runtime.publish(publication(1, "{}"));
                assertThat(subscription.next(Duration.ZERO).orElseThrow().version()).isEqualTo(1);
            } finally {
                reader.interrupt();
                reader.join(5000);
                assertThat(reader.isAlive()).isFalse();
            }
        }
    }

    @Test
    void explicitAndRuntimeCloseWakeBlockedReaders() throws Exception {
        for (boolean closeRuntime : new boolean[] {false, true}) {
            try (var runtime = open(4, 1048576); var subscription = runtime.subscribe("view", "item")) {
                subscription.next(Duration.ZERO);
                var task = new FutureTask<>(() -> {
                    try { subscription.next(Duration.ofDays(1)); return "unexpected snapshot"; }
                    catch (SubscriptionClosedException failure) { return failure.reason().name(); }
                });
                var reader = new Thread(task, "embedded-subscription-close-reader");
                reader.start();
                try {
                    awaitWaiting(reader);
                    if (closeRuntime) runtime.close(); else subscription.close();
                    assertThat(task.get(5, TimeUnit.SECONDS)).isEqualTo(closeRuntime ? "RUNTIME_CLOSED" : "CLOSED");
                } finally {
                    reader.interrupt();
                    reader.join(5000);
                    assertThat(reader.isAlive()).isFalse();
                }
            }
        }
    }

    private static EmbeddedRuntime open(int messages, int bytes) {
        String document = configuration("memory").replaceFirst("\\{", "{\"delivery\":{\"maxQueuedMessages\":"
                + messages + ",\"maxQueuedBytes\":" + bytes + "},");
        return EmbeddedRuntime.open(document, EmbeddedOptions.memory(1));
    }

    private static int size(EmbeddedSnapshot snapshot) {
        return snapshot.json().getBytes(StandardCharsets.UTF_8).length;
    }

    private static void terminal(EmbeddedSubscription subscription, String expected) {
        var failure = assertThrows(SubscriptionClosedException.class, () -> subscription.next(Duration.ZERO));
        assertThat(failure.reason().name()).isEqualTo(expected);
    }

    private static void awaitWaiting(Thread reader) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (reader.getState() != Thread.State.TIMED_WAITING && reader.isAlive() && System.nanoTime() < deadline) {
            Thread.sleep(1);
        }
        assertThat(reader.getState()).isEqualTo(Thread.State.TIMED_WAITING);
    }
}
