package io.zooglass.embedded;

import java.nio.file.Path;

/** Owned storage selection and a finite subscription allowance; no caller-owned resources. */
public final class EmbeddedOptions {
    /** Storage exclusively owned by one runtime. */
    public enum Storage { MEMORY, SQLITE }

    private final Storage storage;
    private final Path database;
    private final int maxSubscriptions;

    private EmbeddedOptions(Storage storage, Path database, int maxSubscriptions) {
        if (maxSubscriptions < 1 || maxSubscriptions > 1024) {
            throw new IllegalArgumentException("maxSubscriptions must be between 1 and 1024");
        }
        this.storage = storage;
        this.database = database;
        this.maxSubscriptions = maxSubscriptions;
    }

    /**
     * Select non-durable memory storage.
     * @param maxSubscriptions active handle allowance, from 1 to 1,024
     * @return immutable options
     * @throws IllegalArgumentException if the allowance is outside its bounds
     */
    public static EmbeddedOptions memory(int maxSubscriptions) {
        return new EmbeddedOptions(Storage.MEMORY, null, maxSubscriptions);
    }

    /**
     * Select exclusively owned SQLite on a suitable local filesystem.
     * @param database non-null, non-blank path; normalised to an absolute path
     * @param maxSubscriptions active handle allowance, from 1 to 1,024
     * @return immutable options; no database is opened until the runtime is opened
     * @throws IllegalArgumentException for an invalid path or allowance
     */
    public static EmbeddedOptions sqlite(Path database, int maxSubscriptions) {
        if (database == null || database.toString().isBlank()) {
            throw new IllegalArgumentException("SQLite requires a database path");
        }
        return new EmbeddedOptions(Storage.SQLITE, database.toAbsolutePath().normalize(), maxSubscriptions);
    }

    /** @return the selected storage mode */
    public Storage storage() { return storage; }
    /** Null in memory mode. The path is owned exclusively while the runtime is open. */
    public Path database() { return database; }
    /** @return the active subscription allowance */
    public int maxSubscriptions() { return maxSubscriptions; }
}
