package io.zooglass.embedded;

import io.zooglass.runtime.EmbeddedRuntimeOwner;
import java.util.Optional;

/** One trusted in-process owner of the shared runtime. Calls are serialised with shutdown. */
public final class EmbeddedRuntime implements AutoCloseable {
    private final EmbeddedRuntimeOwner owner;

    private EmbeddedRuntime(EmbeddedRuntimeOwner owner) { this.owner = owner; }

    public static EmbeddedRuntime open(String configurationJson, EmbeddedOptions options) {
        return new EmbeddedRuntime(EmbeddedRuntimeOwner.open(configurationJson, options));
    }

    /** Returns all target outcomes; an overall commit does not mean every field was accepted. */
    public PublicationReceipt publish(String publicationJson) { return owner.publish(publicationJson); }

    /**
     * Declare that no new publications through this boundary will arrive for the source stream.
     * Malformed controls return rejected/invalidProgress; processing failures throw
     * RuntimeUnavailableException and may have committed. Retry the same boundary after recovery.
     */
    public ProgressReceipt advanceProgress(String controlJson) { return owner.advanceProgress(controlJson); }

    /**
     * Remove births below a floor from the named fact fields atomically.
     * Equal floors report unchanged at the current version, not an original receipt version.
     * Processing failures may have committed; reopen and retry the same control after recovery.
     */
    public FactRetirementReceipt retireFacts(String controlJson) { return owner.retireFacts(controlJson); }

    /** Unknown views return empty; known views have a baseline even before their first input. */
    public Optional<EmbeddedSnapshot> snapshot(String viewId, String entityId) {
        return owner.snapshot(viewId, entityId);
    }

    /**
     * Start with the current snapshot and queue matching updates in order.
     *
     * @throws IllegalArgumentException for an unknown view or invalid identifier
     * @throws IllegalStateException if the active subscription limit has been reached
     * @throws SubscriptionClosedException if the baseline exceeds the queue byte limit
     * @throws SnapshotProjectionException if the baseline cannot be projected or encoded
     */
    public EmbeddedSubscription subscribe(String viewId, String entityId) {
        return owner.subscribe(viewId, entityId);
    }

    /** Releases owned resources exactly once. No callback or application-owned executor is involved. */
    @Override
    public void close() { owner.close(); }
}
