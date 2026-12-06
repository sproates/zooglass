package io.zooglass.kafka;

import java.time.Duration;
import java.util.List;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.function.LongSupplier;
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.common.Uuid;
import org.apache.kafka.common.errors.UnknownTopicOrPartitionException;

/** Waits only for post-create metadata visibility; never retries broker mutations. */
final class TopicReadiness {
    private static final long BUDGET = Duration.ofSeconds(5).toNanos();
    private static final long BACKOFF = Duration.ofMillis(50).toNanos();

    static Uuid await(Admin admin, String topic) throws Exception {
        return await(topic, remaining -> admin.describeTopics(List.of(topic)).allTopicNames()
                .get(remaining, TimeUnit.NANOSECONDS).get(topic).topicId(),
                System::nanoTime, nanos -> TimeUnit.NANOSECONDS.sleep(nanos));
    }

    @FunctionalInterface
    interface Lookup { Uuid describe(long remainingNanos) throws Exception; }
    @FunctionalInterface
    interface Pause { void sleep(long nanos) throws InterruptedException; }

    static Uuid await(String topic, Lookup lookup, LongSupplier clock, Pause pause) throws Exception {
        long start = clock.getAsLong();
        ExecutionException lastFailure = null;
        while (true) {
            long remaining = BUDGET - (clock.getAsLong() - start);
            if (remaining <= 0) throw timedOut(topic, lastFailure);
            try {
                Uuid id = lookup.describe(remaining);
                if (clock.getAsLong() - start >= BUDGET) throw timedOut(topic, lastFailure);
                return id;
            } catch (ExecutionException failure) {
                if (!(failure.getCause() instanceof UnknownTopicOrPartitionException)) throw failure;
                lastFailure = failure;
            }
            remaining = BUDGET - (clock.getAsLong() - start);
            if (remaining > 0) pause.sleep(Math.min(BACKOFF, remaining));
        }
    }

    private static TimeoutException timedOut(String topic, ExecutionException lastFailure) {
        var timeout = new TimeoutException("Topic metadata not visible within 5 seconds: " + topic);
        timeout.initCause(lastFailure);
        return timeout;
    }
}
