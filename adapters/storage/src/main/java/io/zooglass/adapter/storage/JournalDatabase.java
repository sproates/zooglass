package io.zooglass.adapter.storage;

import java.io.IOException;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.BasicFileAttributes;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.HashSet;
import java.util.Set;

/** Owns the stable local lock and the single SQLite connection, including failed startup. */
public final class JournalDatabase implements AutoCloseable {
    // On POSIX, closing a second descriptor for a locked file can release the JVM's first lock.
    private static final Set<Object> LOCAL_OWNERS = new HashSet<>();
    private final Object ownerKey;
    private final FileChannel channel;
    private final FileLock lock;
    private final Connection connection;
    private boolean closed;
    private boolean poisoned;

    private JournalDatabase(Object ownerKey, FileChannel channel, FileLock lock, Connection connection) {
        this.ownerKey = ownerKey;
        this.channel = channel;
        this.lock = lock;
        this.connection = connection;
    }

    public static JournalDatabase acquire(Path directory, boolean create) throws IOException, SQLException {
        if (create) Files.createDirectories(directory);
        Path root = directory.toRealPath();
        Path path = root.resolve("owner.lock");
        var attributes = Files.readAttributes(root, BasicFileAttributes.class);
        if (!attributes.isDirectory()) throw new IOException("Expected local journal directory");
        Object ownerKey = attributes.fileKey() == null ? root : attributes.fileKey();
        Path file = root.resolve("journal.sqlite");
        if (create && Files.exists(file, LinkOption.NOFOLLOW_LINKS)) throw new IOException("Journal already exists");
        synchronized (LOCAL_OWNERS) {
            if (!LOCAL_OWNERS.add(ownerKey)) throw new IOException("Journal already has a local owner");
        }
        FileChannel channel = null;
        Connection db = null;
        try {
            channel = create
                    ? FileChannel.open(path, StandardOpenOption.CREATE, StandardOpenOption.WRITE, LinkOption.NOFOLLOW_LINKS)
                    : FileChannel.open(path, StandardOpenOption.WRITE, LinkOption.NOFOLLOW_LINKS);
            FileLock lock = channel.tryLock();
            if (lock == null) throw new IOException("Journal is owned by another process");
            if (create) Files.createFile(file);
            if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)) throw new IOException("Expected existing journal.sqlite");
            db = DriverManager.getConnection("jdbc:sqlite:" + file.toUri().toASCIIString() + "?mode=rw");
            try (var statement = db.createStatement()) {
                statement.execute("PRAGMA foreign_keys=ON");
                try (var mode = statement.executeQuery(create ? "PRAGMA journal_mode=WAL" : "PRAGMA journal_mode")) {
                    if (!mode.next() || !"wal".equalsIgnoreCase(mode.getString(1)))
                        throw new SQLException("SQLite WAL is required");
                }
                statement.execute("PRAGMA synchronous=FULL");
            }
            db.setAutoCommit(false);
            return new JournalDatabase(ownerKey, channel, lock, db);
        } catch (IOException | SQLException | RuntimeException | Error failure) {
            try { if (db != null) db.close(); } catch (SQLException cleanup) { failure.addSuppressed(cleanup); }
            try { if (channel != null) channel.close(); } catch (IOException cleanup) { failure.addSuppressed(cleanup); }
            synchronized (LOCAL_OWNERS) { LOCAL_OWNERS.remove(ownerKey); }
            throw failure;
        }
    }

    public interface Work<T> { T run() throws SQLException; }
    public interface Row<T> { T read(ResultSet rows) throws SQLException; }

    public synchronized <T> T transaction(Work<T> work) throws SQLException {
        if (closed || poisoned) throw new IllegalStateException("Journal connection unavailable");
        try {
            T result = work.run();
            try { connection.commit(); }
            catch (SQLException uncertain) { poisoned = true; throw uncertain; }
            return result;
        } catch (SQLException | RuntimeException | Error failure) {
            try { connection.rollback(); }
            catch (SQLException rollback) { poisoned = true; failure.addSuppressed(rollback); }
            throw failure;
        }
    }

    private PreparedStatement statement(String sql, Object... args) throws SQLException {
        var query = connection.prepareStatement(sql);
        try {
            for (int i = 0; i < args.length; i++) query.setObject(i + 1, args[i]);
            return query;
        } catch (SQLException error) {
            query.close();
            throw error;
        }
    }

    public void update(String sql, Object... args) throws SQLException {
        try (var query = statement(sql, args)) { query.executeUpdate(); }
    }

    public <T> T first(String sql, Row<T> read, Object... args) throws SQLException {
        try (var query = statement(sql, args); var rows = query.executeQuery()) {
            return rows.next() ? read.read(rows) : null;
        }
    }

    public long count(String sql, Object... args) throws SQLException {
        return first(sql, rows -> rows.getLong(1), args);
    }

    @Override public synchronized void close() throws IOException, SQLException {
        if (closed) return;
        closed = true;
        try { connection.close(); }
        finally {
            try { try { lock.release(); } finally { channel.close(); } }
            finally { synchronized (LOCAL_OWNERS) { LOCAL_OWNERS.remove(ownerKey); } }
        }
    }
}
