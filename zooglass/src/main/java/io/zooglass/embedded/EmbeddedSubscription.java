package io.zooglass.embedded;

import java.time.Duration;
import java.util.Optional;

/** A bounded, single-reader queue of public snapshots, starting with the current baseline. */
public interface EmbeddedSubscription extends AutoCloseable {
    /**
     * Poll with zero or wait for a finite, nonnegative duration representable in nanoseconds.
     * An empty result means timeout. Interruption leaves the subscription usable.
     *
     * @param timeout non-null finite wait, or {@link Duration#ZERO} to poll
     * @return the next snapshot, or empty when the wait expires
     * @throws InterruptedException if interrupted while waiting
     * @throws IllegalArgumentException for an invalid timeout
     * @throws IllegalStateException if another reader is already active
     * @throws SubscriptionClosedException after termination, with the first terminal reason
     */
    Optional<EmbeddedSnapshot> next(Duration timeout) throws InterruptedException;

    /** Discard queued snapshots and wake the reader. An already claimed snapshot may still return. */
    @Override
    void close();
}
