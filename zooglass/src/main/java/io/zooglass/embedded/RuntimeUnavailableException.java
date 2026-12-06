package io.zooglass.embedded;

/** A publication may have committed. Close/reopen and retry its original identity and bytes. */
public final class RuntimeUnavailableException extends IllegalStateException {
    public RuntimeUnavailableException(Throwable cause) {
        super("Embedded runtime is unavailable; publication outcome may be unknown. Close and reopen to recover.", cause);
    }
}
