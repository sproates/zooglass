# Own the runtime and resolve publication outcomes

Keep one application owner for each embedded runtime. It opens the configuration,
admits work, owns any consumer threads and closes the runtime when that work ends.
Public API calls are serialised with reconciliation and shutdown. Calling them from
many threads does not create parallel reconciliation workers.

Use try-with-resources as in the [quick start](getting-started.md). Memory loses views
and duplicate evidence when closed. SQLite retains committed state in a local file
with exclusive ownership. The application supplies its own authentication, input
limits and business transactions; embedding treats its callers as trusted.

## Preserve identity before publishing

A publication identity consists of source, epoch, original source entity and
publication sequence. Persist that identity with the original content before a
crash could cause the application to assign something different to the same work.
Do not reset a source epoch on each JVM restart or allocate a new sequence because
a call's outcome was uncertain.

A retry with the same identity and content returns the retained result. Conflicting
content is rejected. Duplicate retention is bounded by `identityWindow`, which is a
sequence range, not simply the last N arrivals. Inputs outside that floor require
application reconciliation; ZooGlass cannot recreate an evicted receipt.

## Decide whether to acknowledge upstream

`publish` returns an immutable `PublicationReceipt`. Check the top-level outcome
and every view/entity/field your application requires. A durable identity commit
may include rejected targets or no matching target. Accepted input can also leave
the selected value unchanged or the view waiting for other contributions.

| Result | Application decision |
| --- | --- |
| `committed`, or `duplicate` / `alreadyCommitted`, with all required target/field evidence accepted | May acknowledge under the application's durable processing contract. Save the receipt and checkpoint decision in your own recovery workflow. |
| `applied`, or a memory duplicate | Accepted in memory only; no durable restart guarantee. |
| Rejected required target or field | Resolve under an explicit policy, such as durable quarantine. Retrying an admitted identity returns its original outcomes. |
| Whole-publication capacity rejection | Retain input, resolve the limit and retry; do not busy-loop. |
| Invalid input, unknown source/epoch, identity conflict or outside retention | Stop or quarantine and investigate the contract. Do not change identity just to get acceptance. |
| Missing historical target/field evidence | Outcome detail is unknown; do not interpret a missing list as success. |

Target entities can be null when mapping failed. Historical `targets` and `fields`
can be null when the old store did not record those details. Match the expected
canonical entity, view ID and field names explicitly. A non-empty `changedFields`
list is not required for acceptance, and it is not a substitute for checking status.

ZooGlass's SQLite transaction is separate from your application database or broker.
A crash after ZooGlass commits but before your checkpoint is saved can cause redelivery.
Retry the original publication within the retained identity window. Quarantine also
needs a durable application workflow before you advance an upstream checkpoint;
returning an enum from a handler does not save that work.

## Distinguish rejection from runtime failure

Malformed publications, including null input, return `rejected/invalidEnvelope`.
Ordinary domain rejection leaves the runtime usable. Embedded processing failures
throw exceptions rather than returning the service protocol's `failed` receipt.

| Exception | Meaning and response |
| --- | --- |
| `EmbeddedConfigurationException` | Invalid or unsupported startup/registration configuration. Correct the definition; a rejected registration does not disable an otherwise healthy runtime. |
| `RuntimeUnavailableException` | Opening or processing failed. A processing operation may have committed. Stop admission, close the failed owner and recover the same store before retrying the original input. |
| `RuntimeClosedException` | This handle is closing or closed. Let its application owner decide whether to reopen or stop. |
| `SnapshotProjectionException` | A snapshot could not be projected. A direct snapshot/baseline failure does not itself fail the whole runtime. |
| `RuntimeCloseException` | Cleanup failed. All owned cleanup was attempted; repeated close reports the same failure. Investigate before reopening. |

Preserve the uncertain input while recovering. Reopen SQLite with compatible
configuration, inspect recovered state, then retry the original identity and content.
Memory cannot provide durable evidence after its state has been lost.

## Reopen and upgrade SQLite

Use an application-owned local directory and one runtime per database. The parent
directory must exist. Keep state outside a replaceable application installation.
Stop and close the runtime before taking a filesystem backup, preserve remaining
sidecar files, and save the matching configuration and library version. Test restoring
a copy before relying on the backup.

Reopen with compatible definitions, source epochs and bounds. New sources or views
can be added, but existing definitions cannot be freely changed or removed. A new
view starts without backfill. If the application registered views dynamically, the
startup catalogue must include those additions; see [registration recovery](controls.md#register-a-view).

Receipt-age fields account for downtime on restart. A backwards wall-clock change
can make previous receipt ages unknown until replacement; it does not establish
freshness. Schema upgrades can prevent an older library from reopening the store.
Retain a pre-upgrade backup and source replay plan for rollback. The
[SQLite reference](../sqlite-storage.md) explains these shared storage contracts;
service command-line options are not embedded API calls. Protected stores and
PostgreSQL/HA are outside this embedded profile.

## Monitor the host application

Record open/close failures, publication rejection categories, unresolved inputs,
subscription terminations and upstream checkpoint backlog in your application.
Inspect view readiness/freshness when deciding whether a displayed value is usable.
There is no embedded HTTP health endpoint: the application exposes its own health
based on admission and recovery state.

The service's structured operational logger is not automatically installed for an
embedded owner. A logging provider can capture library/vendor diagnostics, but
receipts and exceptions remain the evidence for processing decisions. Avoid logging
payloads, tokens or full snapshots merely to count failures. Use your application's
usual access and retention policy for diagnostics.
