package io.zooglass.embedded;

/** All owned cleanup was attempted; subsequent close calls report this same failure. */
public final class RuntimeCloseException extends IllegalStateException {
    public RuntimeCloseException(Throwable cause) { super("Embedded runtime cleanup failed", cause); }
}
