package io.zooglass.kafka.journal;

import io.zooglass.adapter.storage.JournalDatabase;
import io.zooglass.adapter.storage.TargetPolicy;
import io.zooglass.client.PreparedPublication;
import io.zooglass.client.Receipt;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.regex.Pattern;

/** Single-owner local proof of admitted intent, target resolution and observed Kafka positions. */
public final class Journal implements AutoCloseable {
    private static final long MAX_POSITION = 9_007_199_254_740_991L;
    private static final Pattern SHA256 = Pattern.compile("[0-9a-f]{64}");
    private static final int REASON_BYTES = 128;
    private static final int PUBLICATION_LIMIT = 16 * 1024 * 1024;

    public record Partition(String topic, int partition) {
        public Partition {
            if (topic == null || topic.isBlank() || partition < 0) throw new IllegalArgumentException("Invalid partition");
        }
    }

    public record Position(long offset, Integer leaderEpoch) {
        public Position {
            if (offset < 0 || offset > MAX_POSITION || leaderEpoch != null && leaderEpoch < 0)
                throw new IllegalArgumentException("Invalid Kafka position");
        }
    }

    public record Limits(int maxRecords, long maxBytes, int receiptBytes, int maxStreams) {
        public Limits {
            if (maxRecords < 1 || maxRecords > 10_000 || maxBytes < 1 || maxBytes > 64L * 1024 * 1024
                    || receiptBytes < 1 || receiptBytes > PUBLICATION_LIMIT || maxStreams < 1)
                throw new IllegalArgumentException("Invalid journal limits");
        }
    }

    public record Input(Partition partition, long offset, Position next, String recordDigest,
                        PreparedPublication publication, List<Receipt.RequiredTarget> required) {
        public Input {
            Objects.requireNonNull(partition);
            Objects.requireNonNull(next);
            requireDigest(recordDigest);
            if (offset < 0 || offset >= MAX_POSITION || next.offset() <= offset
                    || publication.identity().publicationSequence() != offset + 1)
                throw new IllegalArgumentException("Invalid source position or publication sequence");
            required = List.copyOf(required);
            if (required.isEmpty()) throw new IllegalArgumentException("Specify required targets");
        }
    }

    public record Entry(Input input, String state, String receipt, String holdReason) {}

    private final JournalDatabase db;
    private final Limits limits;

    Journal(JournalDatabase db, Limits limits) {
        this.db = db;
        this.limits = limits;
    }

    public static Journal create(Path directory, String configDigest, Map<Partition, Position> starts, Limits limits)
            throws IOException, SQLException {
        return attach(directory, configDigest, starts, limits, true);
    }

    public static Journal open(Path directory, String configDigest, Map<Partition, Position> starts, Limits limits)
            throws IOException, SQLException {
        return attach(directory, configDigest, starts, limits, false);
    }

    private static Journal attach(Path directory, String digest, Map<Partition, Position> starts, Limits limits, boolean create)
            throws SQLException, IOException {
        requireDigest(digest);
        Objects.requireNonNull(limits);
        var inventory = Map.copyOf(starts);
        if (inventory.isEmpty() || inventory.size() > 12
                || inventory.keySet().stream().map(Partition::topic).distinct().count() > 3)
            throw new IllegalArgumentException("Invalid partition inventory");
        var database = JournalDatabase.acquire(directory, create);
        try {
            database.transaction(() -> {
                if (create) JournalSchema.create(database, digest, inventory, limits);
                JournalSchema.verify(database, digest, inventory, limits);
                return null;
            });
            return new Journal(database, limits);
        } catch (SQLException | RuntimeException | Error failure) {
            try { database.close(); } catch (SQLException | IOException cleanup) { failure.addSuppressed(cleanup); }
            throw failure;
        }
    }

    public Optional<Entry> pending() throws SQLException {
        return db.transaction(() -> Optional.ofNullable(unresolved()));
    }

    private Entry unresolved() throws SQLException {
        return db.first("SELECT * FROM entries WHERE state!='resolved'", this::readEntry);
    }

    private Entry entry(Input input) throws SQLException {
        return db.first("SELECT * FROM entries WHERE topic=? AND shard=? AND record_offset=?", this::readEntry,
                input.partition().topic(), input.partition().partition(), input.offset());
    }

    private Entry readEntry(ResultSet row) throws SQLException {
        var partition = new Partition(row.getString("topic"), row.getInt("shard"));
        var input = new Input(partition, row.getLong("record_offset"), position(row, "next"),
                row.getString("digest"), PreparedPublication.prepare(row.getBytes("publication"), PUBLICATION_LIMIT),
                TargetPolicy.decode(row.getBytes("policy")));
        return new Entry(input, row.getString("state"), row.getString("receipt"), row.getString("reason"));
    }

    public Entry admit(Input input) throws SQLException {
        return db.transaction(() -> {
            Entry existing = entry(input);
            if (existing != null) {
                requireSame(existing, input);
                return existing;
            }
            if (db.count("SELECT count(*) FROM entries WHERE state!='resolved'") != 0)
                throw new IllegalStateException("Resolve the pending or held publication first");
            if (db.count("SELECT count(*) FROM partitions WHERE observed_offset IS NULL") != 0
                    || db.count("""
                        SELECT count(*) FROM entries e JOIN partitions p USING(topic,shard)
                        WHERE e.next_offset > p.observed_offset
                        """) != 0)
                throw new IllegalStateException("Observe all proven Kafka checkpoints before fresh intake");
            if (input.offset() < head(input.partition()).offset()) throw new IllegalStateException("Record precedes proven prefix");
            if (db.count("SELECT count(*) FROM entries") >= limits.maxRecords()) throw new IllegalStateException("Journal record capacity reached");

            byte[] publication = input.publication().bytes();
            byte[] policy = TargetPolicy.encode(input.required(), limits.maxBytes());
            long bindingBytes = bind(input);
            long charge = 128L + REASON_BYTES + limits.receiptBytes() + utf8(input.partition().topic())
                    + publication.length + policy.length + bindingBytes;
            if (charge > limits.maxBytes() - db.count("SELECT used_bytes FROM identity WHERE id=1"))
                throw new IllegalStateException("Journal byte capacity reached");

            db.update("""
                    INSERT INTO entries(topic,shard,record_offset,next_offset,next_epoch,digest,publication,policy,state)
                    VALUES(?,?,?,?,?,?,?,?,'pending')
                    """, input.partition().topic(), input.partition().partition(), input.offset(), input.next().offset(),
                    input.next().leaderEpoch(), input.recordDigest(), publication, policy);
            db.update("UPDATE identity SET used_bytes=used_bytes+? WHERE id=1", charge);
            return new Entry(input, "pending", null, null);
        });
    }

    private long bind(Input input) throws SQLException {
        var id = input.publication().identity();
        var prior = db.first("SELECT topic,shard FROM bindings WHERE source=? AND epoch=? AND entity=?",
                row -> new Partition(row.getString(1), row.getInt(2)), id.sourceId(), id.epoch(), id.sourceEntityId());
        if (prior != null) {
            if (!prior.equals(input.partition())) throw new IllegalStateException("Source entity moved between partitions");
            return 0;
        }
        if (db.count("SELECT count(*) FROM bindings") >= limits.maxStreams()) throw new IllegalStateException("Lifetime stream capacity reached");
        db.update("INSERT INTO bindings VALUES(?,?,?,?,?)", id.sourceId(), id.epoch(), id.sourceEntityId(),
                input.partition().topic(), input.partition().partition());
        return 32L + utf8(id.sourceId()) + utf8(id.epoch()) + utf8(id.sourceEntityId()) + utf8(input.partition().topic());
    }

    public void resolve(Input input, Receipt receipt) throws SQLException {
        db.transaction(() -> {
            requirePending(input);
            validateReceipt(input, receipt);
            if (!receipt.durable() || !receipt.assess(input.required()).status().equals("passed"))
                throw new IllegalArgumentException("Durable required-target evidence is missing");
            updateState(input, "resolved", receipt.raw(), null);
            return null;
        });
    }

    public void hold(Input input, String reason) throws SQLException { hold(input, reason, null); }

    public void hold(Input input, String reason, Receipt evidence) throws SQLException {
        if (reason == null || !reason.matches("[A-Za-z0-9._/-]{1,128}")) throw new IllegalArgumentException("Invalid hold reason");
        db.transaction(() -> {
            requirePending(input);
            if (evidence != null) validateReceipt(input, evidence);
            updateState(input, "held", evidence == null ? null : evidence.raw(), reason);
            return null;
        });
    }

    public Entry retryHeld() throws SQLException {
        return db.transaction(() -> {
            Entry existing = unresolved();
            if (existing == null || !existing.state().equals("held")) throw new IllegalStateException("No held publication");
            updateState(existing.input(), "pending", null, null);
            return new Entry(existing.input(), "pending", null, null);
        });
    }

    private void validateReceipt(Input input, Receipt receipt) {
        if (receipt == null || !input.publication().identity().equals(receipt.identity())
                || receipt.raw().length() > limits.receiptBytes() || utf8(receipt.raw()) > limits.receiptBytes())
            throw new IllegalArgumentException("Receipt identity or reserved byte limit differs");
    }

    private void updateState(Input input, String state, String receipt, String reason) throws SQLException {
        db.update("UPDATE entries SET state=?,receipt=?,reason=? WHERE topic=? AND shard=? AND record_offset=?",
                state, receipt, reason, input.partition().topic(), input.partition().partition(), input.offset());
    }

    private void requirePending(Input input) throws SQLException {
        Entry current = entry(input);
        if (current == null || !current.state().equals("pending")) throw new IllegalStateException("Publication is not pending");
        requireSame(current, input);
    }

    private static void requireSame(Entry entry, Input candidate) {
        Input stored = entry.input();
        if (!stored.recordDigest().equals(candidate.recordDigest()) || !stored.next().equals(candidate.next())
                || !stored.publication().text().equals(candidate.publication().text())
                || !stored.required().equals(candidate.required()))
            throw new IllegalStateException("Input differs from the retained record");
    }

    /** Validate broker readback and return the furthest position authorised by durable local evidence. */
    public Position reconcile(Partition partition, Position observed) throws SQLException {
        return db.transaction(() -> {
            validateObservation(partition, observed);
            return head(partition);
        });
    }

    public void observe(Partition partition, Position observed) throws SQLException {
        db.transaction(() -> {
            Position known = validateObservation(partition, observed);
            Integer epoch = observed.leaderEpoch() == null ? known.leaderEpoch() : observed.leaderEpoch();
            db.update("UPDATE partitions SET observed_offset=?,observed_epoch=? WHERE topic=? AND shard=?",
                    observed.offset(), epoch, partition.topic(), partition.partition());
            return null;
        });
    }

    private record Boundaries(Position start, Position observed) {}

    private Boundaries boundaries(Partition partition) throws SQLException {
        var bounds = db.first("SELECT * FROM partitions WHERE topic=? AND shard=?", row ->
                new Boundaries(position(row, "start"), position(row, "observed")), partition.topic(), partition.partition());
        if (bounds == null) throw new IllegalArgumentException("Unknown partition");
        return bounds;
    }

    private Position head(Partition partition) throws SQLException {
        var latest = db.first("""
                SELECT next_offset,next_epoch FROM entries WHERE topic=? AND shard=? AND state='resolved'
                ORDER BY record_offset DESC LIMIT 1
                """, row -> position(row, "next"), partition.topic(), partition.partition());
        return latest != null ? latest : boundaries(partition).start();
    }

    private Position validateObservation(Partition partition, Position actual) throws SQLException {
        if (actual == null) throw new IllegalStateException("Kafka checkpoint is absent");
        var bounds = boundaries(partition);
        Position previous = bounds.observed();
        if (previous != null && actual.offset() < previous.offset()) throw new IllegalStateException("Kafka checkpoint regressed");
        if (previous != null && actual.offset() == previous.offset()) {
            compatible(previous, actual);
            return previous;
        }
        Position known = actual.offset() == bounds.start().offset() ? bounds.start() : db.first("""
                SELECT next_offset,next_epoch FROM entries WHERE topic=? AND shard=? AND next_offset=? AND state='resolved'
                """, row -> position(row, "next"), partition.topic(), partition.partition(), actual.offset());
        if (known == null) throw new IllegalStateException("Kafka checkpoint is outside proven boundaries");
        compatible(known, actual);
        return known;
    }

    private static void compatible(Position known, Position observed) {
        if (known.leaderEpoch() != null && observed.leaderEpoch() != null && !known.leaderEpoch().equals(observed.leaderEpoch()))
            throw new IllegalStateException("Kafka checkpoint leader epoch differs");
    }

    private static Position position(ResultSet row, String prefix) throws SQLException {
        long offset = row.getLong(prefix + "_offset");
        if (row.wasNull()) return null;
        int epoch = row.getInt(prefix + "_epoch");
        return new Position(offset, row.wasNull() ? null : epoch);
    }

    private static int utf8(String value) { return value.getBytes(StandardCharsets.UTF_8).length; }

    private static void requireDigest(String digest) {
        if (digest == null || !SHA256.matcher(digest).matches()) throw new IllegalArgumentException("Expected SHA-256 digest");
    }

    @Override public void close() throws IOException, SQLException { db.close(); }
}
