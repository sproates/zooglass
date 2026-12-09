package io.zooglass.embedded;

/** Outcome of adding one validated view definition; no publication or subscriber acknowledgement. */
public enum ViewRegistrationResult {
    /** New definition installed; SQLite committed it before returning. Memory is not durable. */
    REGISTERED,
    /** The same normalized definition already exists; no mutation or backfill occurred. */
    UNCHANGED,
    /** This identifier belongs to a different valid definition; nothing changed. */
    CONFLICT
}
