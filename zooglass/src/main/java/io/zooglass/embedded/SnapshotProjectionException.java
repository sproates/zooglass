package io.zooglass.embedded;

/** This read could not produce a public value; it is not evidence of storage loss. */
public final class SnapshotProjectionException extends IllegalStateException {
    public SnapshotProjectionException(Throwable cause) { super("Could not project embedded snapshot", cause); }
}
