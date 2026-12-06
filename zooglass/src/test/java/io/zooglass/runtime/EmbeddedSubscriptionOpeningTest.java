package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;

import io.zooglass.embedded.EmbeddedSubscription;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import tools.jackson.core.JsonGenerator;
import tools.jackson.databind.SerializationContext;
import tools.jackson.databind.node.JsonNodeFactory;
import tools.jackson.databind.node.ObjectNode;

import java.time.Duration;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

@Timeout(15)
class EmbeddedSubscriptionOpeningTest {
    private final ReceiptAgeTests.Clock clock = new ReceiptAgeTests.Clock();
    private final FreshnessSchedulingTests.ManualAlarms alarms = new FreshnessSchedulingTests.ManualAlarms(clock);

    @Test
    void openingReconcilesExpiryBeforeRegistrationAndExistingReadersSeeThatChange() throws Exception {
        try (var owner = EmbeddedRuntimeOwner.open(FreshnessSchedulingTests.config(), "", clock, alarms, 2);
                var first = owner.subscribe("fleet", "car")) {
            assertThat(take(first)).isZero();
            owner.publish("""
                    {"sourceId":"fleet","epoch":"v1","sourceEntityId":"car",
                     "publicationSequence":1,"type":"position","payload":{}}
                    """);
            assertThat(take(first)).isOne();
            // Leave the alarm pending. Opening the second handle must perform this turn itself.
            clock.advance(100);
            try (var second = owner.subscribe("fleet", "car")) {
                var expiry = first.next(Duration.ZERO).orElseThrow();
                assertThat(expiry.version()).isEqualTo(2);
                assertThat(StateRowJson.JSON.readTree(expiry.json()).at("/status/fields/position/freshness")
                        .stringValue()).isEqualTo("stale");
                assertThat(second.next(Duration.ZERO)).contains(expiry);
                alarms.dispatchDue();
                assertThat(first.next(Duration.ZERO)).isEmpty();
                assertThat(second.next(Duration.ZERO)).isEmpty();
            }
        }
    }

    @Test
    void racingPublicationCannotPassBetweenEncodingBaselineAndAttachingListener() throws Exception {
        try (var owner = EmbeddedRuntimeOwner.open(FreshnessSchedulingTests.config(), "", clock, alarms)) {
            // The controlled node parks only the baseline encoder, without a production pause hook.
            var field = EmbeddedRuntimeOwner.class.getDeclaredField("coordinator");
            field.setAccessible(true);
            var core = (ViewCoordinator) field.get(owner);
            var encoding = new CountDownLatch(1);
            var release = new CountDownLatch(1);
            var payload = new EncodingBarrier(() -> {
                assertThat(Thread.holdsLock(core)).isTrue();
                encoding.countDown();
                try {
                    if (!release.await(5, TimeUnit.SECONDS)) throw new AssertionError("Baseline still blocked");
                } catch (InterruptedException interrupted) {
                    throw new AssertionError(interrupted);
                }
            });
            core.apply(new Publication("fleet", "v1", "car", 1, "position", payload));
            var opening = new FutureTask<>(() -> owner.subscribe("fleet", "car"));
            var publishing = new FutureTask<>(() -> owner.publish("""
                    {"sourceId":"fleet","epoch":"v1","sourceEntityId":"car",
                     "publicationSequence":2,"type":"position","payload":{"speed":9}}
                    """));
            Thread.startVirtualThread(opening);
            try {
                assertThat(encoding.await(5, TimeUnit.SECONDS)).isTrue();
                var publisher = Thread.ofPlatform().daemon().start(publishing);
                long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
                while (publisher.getState() != Thread.State.BLOCKED && !publishing.isDone()
                        && System.nanoTime() < deadline) {
                    Thread.sleep(1);
                }
                assertThat(publisher.getState()).isEqualTo(Thread.State.BLOCKED);
            } finally {
                release.countDown();
            }
            try (var handle = opening.get(5, TimeUnit.SECONDS)) {
                assertThat(publishing.get(5, TimeUnit.SECONDS).status()).isEqualTo("applied");
                assertThat(take(handle)).isOne();
                assertThat(take(handle)).isEqualTo(2);
                assertThat(handle.next(Duration.ZERO)).isEmpty();
            }
        }
    }

    private static long take(EmbeddedSubscription handle) throws InterruptedException {
        return handle.next(Duration.ZERO).orElseThrow().version();
    }

    private static final class EncodingBarrier extends ObjectNode {
        private final Runnable barrier;

        EncodingBarrier(Runnable barrier) {
            super(JsonNodeFactory.instance);
            this.barrier = barrier;
        }

        @Override
        public ObjectNode deepCopy() {
            return new EncodingBarrier(barrier).setAll(super.deepCopy());
        }

        @Override
        public void serialize(JsonGenerator generator, SerializationContext context) {
            barrier.run();
            super.serialize(generator, context);
        }
    }
}
