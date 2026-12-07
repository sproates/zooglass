package io.zooglass.embedded;

/**
 * The owner cannot admit more work after a processing or background freshness failure.
 * A publication or control may have committed. Close/reopen and retry the original input;
 * progress retries retain the latest boundary receipt, while retirement retries report
 * current floors. The cause is retained for diagnosis and may contain application data.
 */
public final class RuntimeUnavailableException extends IllegalStateException {
    public RuntimeUnavailableException(Throwable cause) {
        super("Embedded runtime is unavailable; publication outcome may be unknown. Close and reopen to recover.", cause);
    }
}
