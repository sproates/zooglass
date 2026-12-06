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

    /** Unknown views return empty; known views have a baseline even before their first input. */
    public Optional<EmbeddedSnapshot> snapshot(String viewId, String entityId) {
        return owner.snapshot(viewId, entityId);
    }

    /** Releases owned resources exactly once. No callback or application-owned executor is involved. */
    @Override
    public void close() { owner.close(); }
}
