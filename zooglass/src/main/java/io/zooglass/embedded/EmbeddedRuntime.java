package io.zooglass.embedded;

import io.zooglass.runtime.EmbeddedRuntimeOwner;
import java.util.Optional;
import java.util.UUID;

/** One trusted in-process owner of the shared runtime. Calls are serialised with shutdown. */
public final class EmbeddedRuntime implements AutoCloseable {
    private final EmbeddedRuntimeOwner owner;

    private EmbeddedRuntime(EmbeddedRuntimeOwner owner) { this.owner = owner; }

    /**
     * Validate the configuration and acquire the owned runtime resources.
     *
     * @param configurationJson expanded contract-version-2 JSON, with startup views
     * @param options non-null storage and active-subscription limits; storage must match the JSON
     * @return a new owner that must be closed
     * @throws EmbeddedConfigurationException for invalid or unsupported configuration
     * @throws IllegalArgumentException for missing options
     * @throws RuntimeUnavailableException if storage or owned resources cannot be opened
     */
    public static EmbeddedRuntime open(String configurationJson, EmbeddedOptions options) {
        return new EmbeddedRuntime(EmbeddedRuntimeOwner.open(configurationJson, options));
    }

    /**
     * Create a new SQLite file recording every public revision of one fixed view.
     * Use untracked sources, envelope entity IDs and independent latestBySequence fields
     * without timers or facts. Save the feed ID from {@link EmbeddedOutput#status()} before publishing.
     * A full feed rejects output-producing publications until drained. An oversized
     * record requires source correction or a new feed. Neither rejection consumes the input.
     * @param configurationJson expanded version-2 configuration with exactly one view
     * @param options SQLite storage pointing to a new path and a subscription allowance
     * @param output consumer and retention limits
     * @return owner of the new feed and runtime
     * @throws IllegalArgumentException for invalid configuration or options
     * @throws RuntimeUnavailableException if creation fails, including an existing path
     */
    public static EmbeddedRuntime createWithOutput(String configurationJson, EmbeddedOptions options,
            EmbeddedOutput.Options output) {
        return new EmbeddedRuntime(EmbeddedRuntimeOwner.createWithOutput(configurationJson, options, output));
    }

    /**
     * Recover an existing output store without creating a replacement.
     * @param configurationJson same expanded configuration as at creation
     * @param options SQLite storage pointing to the existing file and a subscription allowance
     * @param output original consumer and retention limits
     * @param feedId original feed identity
     * @return recovered owner
     * @throws IllegalArgumentException for invalid configuration, options or missing ID
     * @throws RuntimeUnavailableException if recovery fails or the store does not match
     */
    public static EmbeddedRuntime reopenWithOutput(String configurationJson, EmbeddedOptions options,
            EmbeddedOutput.Options output, UUID feedId) {
        return new EmbeddedRuntime(EmbeddedRuntimeOwner.reopenWithOutput(configurationJson, options, output, feedId));
    }

    /**
     * @return access to this owner's durable changes
     * @throws UnsupportedOperationException for ordinary runtimes
     * @throws RuntimeClosedException if closing or closed
     * @throws RuntimeUnavailableException if the owner has failed
     */
    public EmbeddedOutput output() {
        owner.requireOutput();
        return new EmbeddedOutput(owner);
    }

    /**
     * Add one view definition over existing sources, without replaying earlier publications.
     * Valid identical retries return {@link ViewRegistrationResult#UNCHANGED}; different valid
     * definitions with the same identifier return {@link ViewRegistrationResult#CONFLICT}.
     * Equality follows shared normalization, including defaults; source priority remains significant.
     * Invalid definitions leave the runtime usable. Existing source progress and identity rules apply.
     * <p>SQLite restart requires a compatible expanded startup configuration containing registered
     * definitions. Retain the compatible catalogue and pending addition durably before registration.
     * Recovery can complete that intended addition even if this call did not commit. A processing
     * failure may have committed; close and reopen with the expanded configuration before retrying.
     * Applications needing a precise cutover must hold affected inputs until registration completes.
     * See the
     * <a href="https://github.com/sproates/zooglass/blob/main/zooglass/embedded/integration-guide.md#register-a-view-after-startup">registration recovery guide</a>.</p>
     *
     * @throws UnsupportedOperationException for a fixed output view
     * @param definitionJson one expanded view object using the service registration grammar
     * @return installed, identical or conflicting definition; not a publication receipt
     * @throws EmbeddedConfigurationException for null, malformed or invalid definitions
     * @throws RuntimeClosedException if closing or closed
     * @throws RuntimeUnavailableException if the owner has failed or processing fails; outcome may be uncertain
     */
    public ViewRegistrationResult registerView(String definitionJson) { return owner.registerView(definitionJson); }

    /**
     * Apply a publication using the shared identity, strategy and storage contracts.
     * An overall commit does not mean every target or field was accepted. Malformed input,
     * including null, returns a rejected receipt. A retained duplicate never reapplies state.
     * <p>See the
     * <a href="https://github.com/sproates/zooglass/blob/main/zooglass/embedded/integration-guide.md#decide-whether-to-acknowledge">receipt decision guide</a>
     * for durable checkpoints, partial rejection and recovery. Repository guidance follows main.</p>
     *
     * @param publicationJson original publication envelope, including fact metadata when configured
     * @return detached processing evidence, not subscriber acknowledgement
     * @throws RuntimeClosedException if closing or closed
     * @throws RuntimeUnavailableException if processing failed; the operation may have committed
     */
    public PublicationReceipt publish(String publicationJson) { return owner.publish(publicationJson); }

    /**
     * Declare that no new publications through this boundary will arrive for the source stream.
     * Malformed controls return rejected/invalidProgress; processing failures throw
     * {@link RuntimeUnavailableException} and may have committed. Retry the same boundary after recovery.
     * This control does not refresh receipt age or consume a publication sequence.
     *
     * @param controlJson source, epoch, original entity and throughSequence; may be null
     * @return a detached watermark outcome; latest-equal retries retain the original control version
     * @throws RuntimeClosedException if closing or closed
     * @throws RuntimeUnavailableException if the owner is failed or processing fails
     */
    public ProgressReceipt advanceProgress(String controlJson) { return owner.advanceProgress(controlJson); }

    /**
     * Remove births below a floor from the named fact fields atomically.
     * Equal floors report unchanged at the current version, not an original receipt version.
     * Processing failures may have committed; reopen and retry the same control after recovery.
     * Retirement does not refresh receipt age, advance source progress or resurrect old facts.
     *
     * @param controlJson canonical view/entity, field names and minimumBirthSequence; may be null
     * @return a detached outcome; malformed text has null control/version
     * @throws RuntimeClosedException if closing or closed
     * @throws RuntimeUnavailableException if the owner is failed or processing fails
     */
    public FactRetirementReceipt retireFacts(String controlJson) { return owner.retireFacts(controlJson); }

    /**
     * Read a detached public snapshot. Known views have a baseline before their first input.
     *
     * @param viewId configured view identifier
     * @param entityId canonical view entity identifier
     * @return the current snapshot, or empty for an unknown view
     * @throws RuntimeClosedException if closing or closed
     * @throws RuntimeUnavailableException if the runtime has failed
     * @throws SnapshotProjectionException if this read cannot be projected or encoded
     */
    public Optional<EmbeddedSnapshot> snapshot(String viewId, String entityId) {
        return owner.snapshot(viewId, entityId);
    }

    /**
     * Atomically register a subscription with its current baseline, then queue updates in order.
     * Queue limits come from the configuration. Overflow terminates the handle and discards
     * pending updates; open a new subscription for current state. This is not durable replay.
     *
     * @param viewId configured view identifier
     * @param entityId canonical view entity identifier
     * @return an owned single-reader handle, which must be closed
     *
     * @throws IllegalArgumentException for an unknown view or invalid identifier
     * @throws IllegalStateException if the active subscription limit has been reached
     * @throws SubscriptionClosedException if the baseline exceeds the queue byte limit
     * @throws SnapshotProjectionException if the baseline cannot be projected or encoded
     */
    public EmbeddedSubscription subscribe(String viewId, String entityId) {
        return owner.subscribe(viewId, entityId);
    }

    /**
     * Reject new operations, terminate subscriptions and attempt all owned cleanup exactly once.
     * Repeated calls preserve the first cleanup result. The freshness worker is joined outside
     * the state lock with a bounded wait; interrupt status is restored.
     *
     * @throws RuntimeCloseException if cleanup failed
     */
    @Override
    public void close() { owner.close(); }
}
