package io.zooglass.embedded;

/** A closing or closed handle cannot admit another operation. */
public final class RuntimeClosedException extends IllegalStateException {
    public RuntimeClosedException() { super("Embedded runtime is closing or closed"); }
}
