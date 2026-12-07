package io.zooglass.embedded;

/** This subscription cannot deliver more snapshots. Open a new one for a fresh baseline. */
public final class SubscriptionClosedException extends IllegalStateException {
    /** First terminal reason, preserved through subsequent close/failure attempts. */
    public enum Reason {
        /** The application closed this subscription. */
        CLOSED,
        /** The owning runtime closed. */
        RUNTIME_CLOSED,
        /** The runtime failed; close and reopen it before subscribing. */
        RUNTIME_FAILED,
        /** The queue exceeded its configured count or byte budget. */
        OVERFLOW,
        /** A snapshot exceeded the configured byte budget. */
        SNAPSHOT_TOO_LARGE,
        /** A live update could not be projected or encoded. */
        PROJECTION_FAILED
    }

    private final Reason reason;

    public SubscriptionClosedException(Reason reason) {
        super("Embedded subscription closed: " + reason);
        this.reason = java.util.Objects.requireNonNull(reason);
    }

    /** @return the first terminal reason, never null */
    public Reason reason() { return reason; }
}
