/**
 * A Java 25, framework-free API for one trusted owner of ZooGlass views.
 *
 * <p>Open a runtime with expanded static configuration and matching memory or exclusive local
 * SQLite options. Use try-with-resources to close the runtime and its pull subscriptions.
 * Calls to the runtime are serialised with reconciliation and shutdown. A subscription has
 * one reader; the application supplies that reader's thread and processes snapshots outside
 * the runtime lock. No application callback, executor, network listener or shutdown hook is
 * installed by this API.</p>
 *
 * <p>Publication, progress and retirement return detached, immutable receipts. An overall
 * commit can contain rejected targets: inspect the complete receipt. Processing failure can
 * occur after a commit, so close/reopen and retry the same input before progressing. A runtime
 * transaction is separate from any application transaction. Snapshots are live state, not a
 * durable change log; retirement is not business approval or unlimited audit history.</p>
 *
 * <p>The supported profile includes ordinary and fact fields, untracked or contiguous-sequence
 * sources, memory or exclusive SQLite, and disconnect-on-overflow delivery. PostgreSQL/HA,
 * protected stores, coalescing, dynamic registration, callbacks and JPMS are outside this
 * profile. Other packages physically present in the library are implementation details.
 * The API is experimental while ZooGlass is pre-1.0.</p>
 */
package io.zooglass.embedded;
