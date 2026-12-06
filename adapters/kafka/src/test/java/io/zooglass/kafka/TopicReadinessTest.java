package io.zooglass.kafka;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CancellationException;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeoutException;
import org.apache.kafka.common.Uuid;
import org.apache.kafka.common.errors.TopicAuthorizationException;
import org.apache.kafka.common.errors.UnknownTopicOrPartitionException;

public final class TopicReadinessTest {
    private static final long MS = 1_000_000;
    private static final Uuid ID = new Uuid(1, 2);

    public static void main(String[] args) throws Exception {
        var immediate = new Clock();
        equal(ID, TopicReadiness.await("orders", remaining -> ID, immediate::now, immediate::sleep));
        equal(List.of(), immediate.pauses);

        var delayed = new Clock();
        var budgets = new ArrayList<Long>();
        equal(ID, TopicReadiness.await("orders", remaining -> {
            budgets.add(remaining);
            delayed.time += 100 * MS;
            if (budgets.size() < 3) throw unknown();
            return ID;
        }, delayed::now, delayed::sleep));
        equal(List.of(5000 * MS, 4850 * MS, 4700 * MS), budgets);
        equal(List.of(50 * MS, 50 * MS), delayed.pauses);

        var justInTime = new Clock();
        equal(ID, TopicReadiness.await("orders", remaining -> {
            justInTime.time += 4999 * MS;
            return ID;
        }, justInTime::now, justInTime::sleep));
        for (long elapsed : List.of(5000L, 5001L)) {
            var late = new Clock();
            var lateFailure = fails(() -> TopicReadiness.await("orders", remaining -> {
                late.time += elapsed * MS;
                return ID;
            }, late::now, late::sleep));
            if (!(lateFailure instanceof TimeoutException)) throw new AssertionError(lateFailure);
            equal(List.of(), late.pauses);
        }

        // A lookup consumes almost the whole budget; sleep must not renew it.
        var exhausted = new Clock();
        var original = unknown();
        var calls = new int[1];
        var failure = fails(() -> TopicReadiness.await("orders", remaining -> {
            if (++calls[0] > 1) throw new AssertionError("Lookup after deadline");
            exhausted.time += 4990 * MS;
            throw original;
        }, exhausted::now, exhausted::sleep));
        if (!(failure instanceof TimeoutException) || failure.getCause() != original
                || !failure.getMessage().contains("orders")) throw new AssertionError(failure);
        equal(List.of(10 * MS), exhausted.pauses);
        equal(1, calls[0]);

        // A lookup itself reaching the deadline must not add even a backoff.
        var expired = new Clock();
        failure = fails(() -> TopicReadiness.await("orders", remaining -> {
            expired.time += 5000 * MS;
            throw original;
        }, expired::now, expired::sleep));
        if (!(failure instanceof TimeoutException)) throw new AssertionError(failure);
        equal(List.of(), expired.pauses);

        for (Exception fatal : List.of(
                new ExecutionException(new TopicAuthorizationException("denied")),
                new ExecutionException(new TimeoutException("broker timeout")),
                new TimeoutException("lookup timed out"), new CancellationException("cancelled"),
                new InterruptedException("lookup interrupted"))) {
            var clock = new Clock();
            var observed = fails(() -> TopicReadiness.await("orders", remaining -> { throw fatal; },
                    clock::now, clock::sleep));
            if (observed != fatal) throw new AssertionError("Failure was replaced", observed);
            equal(List.of(), clock.pauses);
        }
        var interrupted = new InterruptedException("backoff interrupted");
        var clock = new Clock();
        failure = fails(() -> TopicReadiness.await("orders", remaining -> { throw unknown(); },
                clock::now, nanos -> { throw interrupted; }));
        if (failure != interrupted) throw new AssertionError("Interruption was replaced", failure);
        System.out.println("Topic readiness contracts passed");
    }

    private static ExecutionException unknown() {
        return new ExecutionException(new UnknownTopicOrPartitionException("metadata not visible"));
    }

    private static final class Clock {
        long time;
        final List<Long> pauses = new ArrayList<>();
        long now() { return time; }
        void sleep(long nanos) { pauses.add(nanos); time += nanos; }
    }

    @FunctionalInterface
    private interface Action { void run() throws Exception; }
    private static Exception fails(Action action) throws Exception {
        try { action.run(); }
        catch (Exception failure) { return failure; }
        throw new AssertionError("Expected failure");
    }
    private static void equal(Object expected, Object actual) {
        if (!expected.equals(actual)) throw new AssertionError("Expected " + expected + ", got " + actual);
    }
}
