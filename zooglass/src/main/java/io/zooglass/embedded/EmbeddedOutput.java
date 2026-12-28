package io.zooglass.embedded;

import io.zooglass.runtime.EmbeddedRuntimeOwner;
import java.util.Optional;
import java.util.UUID;

/**
 * Durable revisions of one fixed view across all entities. Use one serial worker.
 * Read the head, commit its delivery key and work together at the destination, then
 * acknowledge it. Closing the runtime closes access to this feed. Reads do not lease
 * a record or prevent another caller from reading it.
 */
public final class EmbeddedOutput {
    private final EmbeddedRuntimeOwner owner;

    EmbeddedOutput(EmbeddedRuntimeOwner owner) {
        this.owner = owner;
    }

    /**
     * Fixed identity and logical budgets. The runtime checks these before opening storage.
     * @param consumer nonblank name without outer whitespace, at most 256 UTF-16 units
     * @param maxRecords positive number of unacknowledged records
     * @param maxBytes positive total UTF-8 envelope budget
     * @param maxRecordBytes positive single-envelope budget no larger than maxBytes
     */
    public record Options(String consumer, int maxRecords, long maxBytes, int maxRecordBytes) {}

    /**
     * Immutable delivery. The pair of feed ID and offset identifies the revision.
     * @param feedId persistent identity of the originating store
     * @param offset positive position in local commit order
     * @param json original UTF-8 envelope as text, including format, feedId, consumer, offset and snapshot
     */
    public record Change(UUID feedId, long offset, String json) {}

    /**
     * Point-in-time accounting. Refusal counters cover this open owner only.
     * @param feedId save this value durably before admitting the first publication
     * @param options consumer and configured limits
     * @param head oldest pending offset, null if empty
     * @param tail highest offset ever committed, initially zero
     * @param acknowledged highest offset pruned, initially zero
     * @param pendingRecords number of retained envelopes
     * @param pendingBytes total encoded envelope bytes, excluding database overhead
     * @param fullRefusals publications refused for insufficient remaining capacity
     * @param oversizedRefusals publications exceeding the individual envelope limit
     */
    public record Status(UUID feedId, Options options, Long head, long tail, long acknowledged,
            long pendingRecords, long pendingBytes, long fullRefusals, long oversizedRefusals) {}

    /**
     * Read without consuming. Repeated reads return the same content until acknowledgement.
     * @return the oldest pending change, or empty if caught up
     * @throws RuntimeClosedException if closing or closed
     * @throws RuntimeUnavailableException if the owner has failed or storage fails
     */
    public Optional<Change> peek() { return owner.peekOutput(); }

    /**
     * Remove only the current head. A retry of an already acknowledged offset succeeds.
     * On an uncertain outcome reopen the same feed and inspect its position before proceeding.
     * @param feedId expected feed identity
     * @param offset positive offset already committed by the destination
     * @throws IllegalArgumentException for another feed, a nonpositive offset or an offset past the head
     * @throws RuntimeClosedException if closing or closed
     * @throws RuntimeUnavailableException if the owner fails, possibly after commit
     */
    public void acknowledge(UUID feedId, long offset) { owner.acknowledgeOutput(feedId, offset); }

    /**
     * @return the feed identity, cursor, budgets and current backlog
     * @throws RuntimeClosedException if closing or closed
     * @throws RuntimeUnavailableException if the owner has failed
     */
    public Status status() { return owner.outputStatus(); }
}
