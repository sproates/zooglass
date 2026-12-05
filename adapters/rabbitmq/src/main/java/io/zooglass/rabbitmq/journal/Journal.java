package io.zooglass.rabbitmq.journal;

import io.zooglass.adapter.storage.JournalDatabase;
import io.zooglass.adapter.storage.TargetPolicy;
import io.zooglass.client.PreparedPublication;
import io.zooglass.client.Receipt;
import io.zooglass.rabbitmq.InputMapping;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.HashSet;
import java.util.List;
import java.util.Objects;
import java.util.Optional;

/** Finite, sole-owner intent/resolution evidence. No delivery tags or presumed broker ack state. */
public final class Journal implements AutoCloseable {
    public record Limits(int maxRecords, long maxBytes, int receiptBytes, int maxStreams) {
        public Limits {
            if (maxRecords < 1 || maxRecords > 10000 || maxBytes < 512 || maxBytes > 64L * 1024 * 1024
                    || receiptBytes < 1 || receiptBytes > 1024 * 1024 || maxStreams < 1 || maxStreams > 10000)
                throw new IllegalArgumentException("Invalid journal limits");
        }
    }

    public record Input(String bodyDigest, PreparedPublication publication, List<Receipt.RequiredTarget> required) {
        public Input {
            digest(bodyDigest);
            Objects.requireNonNull(publication);
            publication.requireByteLimit(InputMapping.PUBLICATION_BYTES);
            if (required == null || required.isEmpty() || required.size() > 128
                    || new HashSet<>(required).size() != required.size())
                throw new IllegalArgumentException("Declare distinct required targets");
            required = List.copyOf(required);
            var utf8 = StandardCharsets.UTF_8.newEncoder();
            for (var target : required) {
                if (!utf8.canEncode(target.viewId()) || !utf8.canEncode(target.entityId()) || !utf8.canEncode(target.field()))
                    throw new IllegalArgumentException("Invalid Unicode in required target");
            }
        }
    }

    public record Entry(Input input, String state, String receipt, String holdReason) {}
    public record IntakeStop(String reason, String bodyDigest) {}
    public record Status(long records, long streams, long reservedBytes, IntakeStop stop, String unresolvedState) {}
    private final JournalDatabase db;
    private final Limits limits;

    private Journal(JournalDatabase db, Limits limits) { this.db = db; this.limits = limits; }

    public static Journal create(Path path, String configDigest, Limits limits) throws IOException, SQLException {
        return attach(path, configDigest, limits, true);
    }

    public static Journal open(Path path, String configDigest, Limits limits) throws IOException, SQLException {
        return attach(path, configDigest, limits, false);
    }

    private static Journal attach(Path path, String configDigest, Limits limits, boolean create)
            throws IOException, SQLException {
        digest(configDigest); Objects.requireNonNull(limits);
        var db = JournalDatabase.acquire(path, create);
        try {
            db.transaction(() -> {
                if (create) JournalSchema.create(db, configDigest, limits);
                JournalSchema.verify(db, configDigest, limits);
                return null;
            });
            return new Journal(db, limits);
        } catch (SQLException | RuntimeException | Error failure) {
            try { db.close(); } catch (Exception cleanup) { failure.addSuppressed(cleanup); }
            throw failure;
        }
    }

    public Status status() throws SQLException {
        return db.transaction(() -> new Status(db.count("SELECT count(*) FROM entries"),
                db.count("SELECT count(*) FROM streams"), db.count("SELECT used_bytes FROM identity"), stopped(),
                db.first("SELECT state FROM entries WHERE state!='resolved'", row -> row.getString(1))));
    }

    public Optional<Entry> pending() throws SQLException {
        return db.transaction(() -> {
            requireRunning();
            return Optional.ofNullable(unresolved());
        });
    }

    /** Compare raw identity before retranslating a redelivery; retained bytes/policy remain authoritative. */
    public Optional<Entry> retained(PreparedPublication.Identity id, String bodyDigest) throws SQLException {
        digest(bodyDigest);
        var result = db.transaction(() -> lookup(id, bodyDigest));
        return Optional.ofNullable(result.checked());
    }

    // A stop commits with the decision. Report refusal only after transaction() has returned.
    private record Lookup(Entry entry, String stopReason) {
        Entry checked() {
            if (stopReason != null) throw new IllegalStateException("Intake stopped: " + stopReason);
            return entry;
        }
    }

    private Lookup lookup(PreparedPublication.Identity id, String bodyDigest) throws SQLException {
        requireRunning();
        Entry existing = find(id);
        if (existing != null && !existing.input().bodyDigest().equals(bodyDigest))
            return stop("conflicting-identity", bodyDigest);
        if (db.count("""
                SELECT count(*) FROM entries WHERE state!='resolved'
                AND NOT (source=? AND epoch=? AND entity=? AND revision=?)
                """, id.sourceId(), id.epoch(), id.sourceEntityId(), id.publicationSequence()) != 0)
            throw new IllegalStateException("Resolve pending or held work before intake");
        return new Lookup(existing, null);
    }

    public Entry admit(Input input) throws SQLException {
        var result = db.transaction(() -> {
            var id = input.publication().identity();
            var existing = lookup(id, input.bodyDigest());
            if (existing.entry() != null || existing.stopReason() != null) return existing;
            if (db.count("SELECT count(*) FROM entries") >= limits.maxRecords())
                return stop("record-capacity", input.bodyDigest());
            boolean newStream = db.count("SELECT count(*) FROM streams WHERE source=? AND epoch=? AND entity=?",
                    id.sourceId(), id.epoch(), id.sourceEntityId()) == 0;
            if (newStream && db.count("SELECT count(*) FROM streams") >= limits.maxStreams())
                return stop("stream-capacity", input.bodyDigest());
            byte[] publication = input.publication().bytes();
            long charge = 256L + limits.receiptBytes() + publication.length
                    + utf8(id.sourceId()) + utf8(id.epoch()) + utf8(id.sourceEntityId());
            if (newStream) charge += 32L + utf8(id.sourceId()) + utf8(id.epoch()) + utf8(id.sourceEntityId());
            long remaining = limits.maxBytes() - db.count("SELECT used_bytes FROM identity") - charge;
            if (remaining <= 0) return stop("byte-capacity", input.bodyDigest());
            byte[] policy;
            try {
                policy = TargetPolicy.encode(input.required(), remaining);
            } catch (IllegalArgumentException oversized) {
                return stop("byte-capacity", input.bodyDigest());
            }
            charge += policy.length;
            if (newStream) db.update("INSERT INTO streams VALUES(?,?,?)", id.sourceId(), id.epoch(), id.sourceEntityId());
            db.update("INSERT INTO entries VALUES(?,?,?,?,?,?,?,'pending',NULL,NULL)",
                    id.sourceId(), id.epoch(), id.sourceEntityId(), id.publicationSequence(),
                    input.bodyDigest(), publication, policy);
            db.update("UPDATE identity SET used_bytes=used_bytes+?", charge);
            return new Lookup(new Entry(input, "pending", null, null), null);
        });
        return result.checked();
    }

    public void resolve(Input input, Receipt receipt) throws SQLException {
        db.transaction(() -> {
            requireRunning(); requirePending(input); validate(input, receipt);
            if (!receipt.durable() || !receipt.assess(input.required()).status().equals("passed"))
                throw new IllegalArgumentException("Missing durable required-target evidence");
            update(input, "resolved", receipt.raw(), null);
            return null;
        });
    }

    public void hold(Input input, String reason, Receipt receipt) throws SQLException {
        reason(reason);
        db.transaction(() -> {
            requireRunning(); requirePending(input);
            if (receipt != null) validate(input, receipt);
            update(input, "held", receipt == null ? null : receipt.raw(), reason);
            return null;
        });
    }

    public Entry retryHeld() throws SQLException {
        return db.transaction(() -> {
            requireRunning();
            Entry entry = unresolved();
            if (entry == null || !entry.state().equals("held")) throw new IllegalStateException("No held input");
            update(entry.input(), "pending", null, null);
            return new Entry(entry.input(), "pending", null, null);
        });
    }

    /** Poison or pre-admission failures must stop later intake even if redelivery order changes. */
    public void stopIntake(String reason, String bodyDigest) throws SQLException {
        reason(reason);
        if (bodyDigest != null) digest(bodyDigest);
        db.transaction(() -> { stop(reason, bodyDigest); return null; });
    }

    public void resumeIntake() throws SQLException {
        db.transaction(() -> { db.update("UPDATE identity SET stop_reason=NULL,stop_digest=NULL"); return null; });
    }

    private Lookup stop(String reason, String digest) throws SQLException {
        db.update("UPDATE identity SET stop_reason=?,stop_digest=? WHERE stop_reason IS NULL", reason, digest);
        return new Lookup(null, reason);
    }
    private IntakeStop stopped() throws SQLException {
        return db.first("SELECT stop_reason,stop_digest FROM identity WHERE stop_reason IS NOT NULL",
                row -> new IntakeStop(row.getString(1), row.getString(2)));
    }
    private void requireRunning() throws SQLException {
        if (stopped() != null) throw new IllegalStateException("Intake stopped; explicit operator resumption required");
    }
    private Entry unresolved() throws SQLException {
        return db.first("SELECT * FROM entries WHERE state!='resolved'", this::read);
    }
    private Entry find(PreparedPublication.Identity id) throws SQLException {
        return db.first("SELECT * FROM entries WHERE source=? AND epoch=? AND entity=? AND revision=?", this::read,
                id.sourceId(), id.epoch(), id.sourceEntityId(), id.publicationSequence());
    }
    private Entry read(ResultSet row) throws SQLException {
        var input = new Input(row.getString("digest"),
                PreparedPublication.prepare(row.getBytes("publication"), InputMapping.PUBLICATION_BYTES),
                TargetPolicy.decode(row.getBytes("policy")));
        return new Entry(input, row.getString("state"), row.getString("receipt"), row.getString("reason"));
    }
    private void requirePending(Input input) throws SQLException {
        Entry stored = find(input.publication().identity());
        if (stored == null || !stored.state().equals("pending")
                || !stored.input().bodyDigest().equals(input.bodyDigest())
                || !stored.input().publication().text().equals(input.publication().text())
                || !stored.input().required().equals(input.required()))
            throw new IllegalStateException("Expected unchanged pending input");
    }
    private void validate(Input input, Receipt receipt) {
        Objects.requireNonNull(receipt);
        if (!receipt.identity().equals(input.publication().identity()) || utf8(receipt.raw()) > limits.receiptBytes())
            throw new IllegalArgumentException("Receipt identity or size differs");
    }
    private void update(Input input, String state, String receipt, String reason) throws SQLException {
        var id = input.publication().identity();
        db.update("UPDATE entries SET state=?,receipt=?,reason=? WHERE source=? AND epoch=? AND entity=? AND revision=?",
                state, receipt, reason, id.sourceId(), id.epoch(), id.sourceEntityId(), id.publicationSequence());
    }
    private static int utf8(String value) { return value.getBytes(StandardCharsets.UTF_8).length; }
    private static void digest(String value) {
        if (value == null || !value.matches("[0-9a-f]{64}")) throw new IllegalArgumentException("Expected SHA-256");
    }
    private static void reason(String value) {
        if (value == null || !value.matches("[A-Za-z0-9._/-]{1,128}")) throw new IllegalArgumentException("Invalid reason");
    }
    @Override public void close() throws IOException, SQLException { db.close(); }
}
