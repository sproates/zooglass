package io.zooglass.embedded;

/** This subscription cannot deliver more snapshots. Open a new one for a fresh baseline. */
public final class SubscriptionClosedException extends IllegalStateException {
    public enum Reason {
        CLOSED,
        RUNTIME_CLOSED,
        RUNTIME_FAILED,
        OVERFLOW,
        SNAPSHOT_TOO_LARGE,
        PROJECTION_FAILED
    }

    private final Reason reason;

    public SubscriptionClosedException(Reason reason) {
        super("Embedded subscription closed: " + reason);
        this.reason = java.util.Objects.requireNonNull(reason);
    }

    public Reason reason() { return reason; }
}
