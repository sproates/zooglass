# Integrating databases

Design proposal based on ZooGlass main `299348c`. No database connector or combined
snapshot/recovery example has been implemented or verified. This category builds
on the [producer proposal](https://github.com/sproates/zooglass/blob/8e6a2b06c45a029b50249086a472172cff0aa52d/docs/design/integrations/application-producers.md)
and [broker proposal](https://github.com/sproates/zooglass/blob/43be55035f0fe8aca1bc25ef6a73aa7e8c352434/docs/design/integrations/brokers-and-logs.md).

An order database contains current rows and keeps changing while a view is being
built. Copying rows and then starting a change reader can miss updates between
those operations. Starting both without a shared boundary can instead let an older
snapshot overwrite a newer change. The integration must define that boundary.

The database owns committed row state and its change history. The connector owns
capture, translation, ordering and recovery. ZooGlass applies individual publications
to configured views. It does not provide a database replica or an atomic transaction
covering all rows of a source transaction.

## Three useful profiles

| Profile | Promise and requirements |
| --- | --- |
| Consistent snapshot plus change capture | Provider supplies a consistent snapshot and matching committed-change boundary, stable replay identity/order and enough retained history. This is the primary design below. |
| Application outbox table | Application writes business data and publication intent together. Use the producer recipe; consuming the outbox through change capture still needs stable event identity. |
| Polling current rows | Observes sampled state, not every transition. Needs a defined scan, change-detection and deletion policy; it cannot claim CDC guarantees without additional source support. |

PostgreSQL's logical decoding contract illustrates a snapshot paired with a change
stream, and warns that changes can be emitted again following a crash. A replication
slot also retains resources while a reader falls behind. See [logical decoding concepts](https://www.postgresql.org/docs/17/logicaldecoding-explanation.html).
This is evidence of a useful provider capability, not a choice to build a PostgreSQL
connector. The exact provider/version and output format remain implementation decisions.

## Bounded first recipe

Start with one table of orders, a stable primary key, complete replacement row images,
one ordered committed change stream, one connector and ZooGlass SQLite. Exclude
cross-table joins, schema changes during bootstrap, automatic failover and parallel
capture from the first runnable example. Key changes must be represented explicitly
as removal of the old key plus creation of the new one, or rejected by the profile.

Use `sourceId: orders-db`, one fixed epoch and `sourceEntityId` derived losslessly
from the primary key. Define a canonical encoding for composite keys; do not join
components with an ambiguous separator. Publish `order.row` to an `order` field
using `latestBySequence`, with untracked progress. A row representation contains
`present: true` and its data; a delete publishes `present: false`. This exposes
absence explicitly but does not remove the ZooGlass entity or reclaim its capacity.
Consumers must understand this representation. Null column values are ordinary data.

The connector keeps a durable journal with a bootstrap ID, database incarnation,
source boundary, mapping/schema version, staged rows, per-entity sequence counters,
source-change identities, immutable publication bytes and resolved outcomes.
Snapshot row identity is `(bootstrap ID, table, canonical primary key)`.
Sequence allocation and recording the source identity/envelope share one local
transaction. A retry looks up that assignment rather than allocating again.
Preserve counters across delete/recreate and stop at the safe integer limit.

Do not cast a database log position directly to a ZooGlass sequence. A position may
cover multiple row operations or use a different numerical range. The chosen
capture format must supply a stable identity such as incarnation, commit position
and deterministic operation ordinal, including multiple updates to the same row.
That identity must survive replay; an arbitrary ordinal assigned on each network
batch does not. Reject a profile that cannot prove this property, or require stable
producer event IDs. Identity content changes stop capture for investigation.

## Snapshot-to-change handover

```mermaid
flowchart LR
    D[Database snapshot and retained changes] -->|Shared boundary| J[Durable capture journal]
    J -->|Snapshot publications then committed changes| P[Serial publisher]
    P -->|Publications and receipts| Z[ZooGlass SQLite]
    Z -->|Views may be partial during bootstrap| A[Application consumer]
```

1. Establish a provider-supported consistent snapshot S and its matching change
   boundary B. Retain committed changes after B before scanning starts. Record the
   provider's exact inclusive/exclusive boundary rule. Reading a timestamp or a
   maximum ID separately from a table scan is not sufficient.
2. Stage the complete snapshot durably under a new bootstrap ID without publishing
   it. Use one consistent snapshot for all scan pages. Record completion only after
   the entire bounded dataset and its metadata are committed to the journal.
   Keep source changes after B available; bound staging bytes, scan duration and
   source-log retention. Stop with an explicit failed bootstrap when limits are hit.
3. If the snapshot session is lost before staging completes, abandon that unpublished
   attempt and restart with a newly paired snapshot/boundary. Do not merge pages from
   different snapshots. Release the abandoned attempt's retention resources under
   the provider's cleanup procedure so retries cannot orphan slots. If complete
   staging survives a crash while snapshot rows remain unresolved, resume only
   after verifying the same source incarnation and retained history from B.
   After all snapshot rows resolve and checkpoints advance, resume instead from
   the proven durable resolved transaction prefix; B need not remain retained.
4. Publish staged rows with their durable assignments, one outstanding publication
   globally. Resolve every snapshot row before publishing any post-B change. Writes
   can continue in the source while they remain recoverable in its retained log.
5. Consume committed changes after B in the provider's defined order. Discard aborted
   transactions and buffer any uncommitted fragments within a finite transaction
   size limit. Use stored source identity to distinguish replay from new operations.
   Allocate later per-entity sequences and persist each exact envelope before send.
6. Mark bootstrap caught up only after every relevant change through a chosen finite
   committed boundary C is resolved at ZooGlass. Report S/B/C and current lag; this
   does not imply the source stops changing or promise every future event is present.
   Capture must prove it scanned through C, including transactions filtered out
   because they do not affect orders. An idle table, empty poll or timeout cannot
   establish that boundary. Persist scan-through evidence separately from the
   last order publication, and never claim progress for undecoded relevant changes.

For example, S contains order-42 as `packed`. A transaction after B changes it to
`dispatched`. The snapshot receives sequence 1 and the change sequence 2. Losing
the receipt for sequence 2 causes a retry of the same envelope, not sequence 3.
A later delete receives sequence 3 with `present: false`; recreation receives 4.
An order created after S has no snapshot row and begins with its first change.

The example needs a new, empty target view/database with compatible definitions.
Do not replay this bootstrap over an existing populated view: rows missing from
the snapshot would otherwise remain. Rebuilding a live deployment needs a separate
cutover design, not silently changing the epoch or replaying duplicate identities.

## Receipts, checkpoints and interrupted transactions

Use the current [publication](../../../zooglass/docs/publications.md) and
[SQLite](../../../zooglass/docs/sqlite-storage.md) contracts. Require correlated
`committed/sqlite` or `duplicate/alreadyCommitted`, plus the expected view/entity
and field acceptance. Missing/null outcome evidence, malformed receipts and
rejected required targets stop dispatch. Top-level admission alone is insufficient.
Reset ambiguous connections and retry retained bytes under finite backoff; preserve
unresolved work when the budget expires.

Persist resolution before advancing the source acknowledgement/checkpoint. Advance
only a fully resolved committed and scanned prefix, at the provider's supported transaction
boundary. No change from a later transaction may let the checkpoint skip an earlier
unresolved publication. The baseline does not acknowledge merely because input was
journalled; that would move the recovery guarantee onto the journal alone.

A crash after ZooGlass commit but before journal resolution resends the original
publication. A crash after journal resolution but before source acknowledgement
recognises replay and can advance the checkpoint without republishing. Reconcile
source progress against the durable resolved prefix: lagging progress is recoverable;
progress ahead of evidence stops for reconciliation. Preserve compacted checkpoint
proof if resolved journal detail is pruned. Database or journal rollback, loss of
source history and unexpected source incarnation are explicit recovery failures.

A source transaction affecting two orders becomes two ZooGlass publications.
Readers can observe one before the other, including across a crash. Within one
publication ZooGlass's existing atomic boundary applies; there is no multi-row
atomic visibility promise. Applications needing it must supply a different
materialisation contract or wait for a separately designed runtime capability.
Required contributions do not provide a database-wide commit or bootstrap barrier.

During bootstrap consumers may see partial state. An application may withhold access
until the connector reports the finite catch-up boundary resolved, but that is an
application-owned readiness policy, not an atomic ZooGlass view swap. It must not
claim later multi-row transactions are atomic either.

## Polling is a different guarantee

A serial poller can compare durable last-observed row content with a new consistent
scan and emit changed full values. A completed scan can establish deletions only
within its declared complete scope; an interrupted page or filtered query cannot.
Persist the last-observed comparison state, identity assignment and pending
publication atomically, including deletion observations. Alternatively stage a
complete scan generation and a resumable diff with explicit tombstones. A crash
must not record a new comparison value without recording its required publication.
Resume pending publications before beginning another scan. Leaving a query filter
means absence from that projection, not proof of physical deletion; record which
meaning the configured scan implements. Poll-generation plus row identity can
identify retained observations, but cannot reconstruct unobserved source transitions.

An `updated_at` cursor alone can miss equal timestamps, deletions and commits that
become visible behind the cursor. An overlap window is only sufficient with a
proven source bound and stable deduplication. Otherwise use complete consistent
scans for sampled-state semantics, or require a change log/outbox. Polling that
repeatedly sends identical content under fresh sequences also changes receipt-age
meaning: it demonstrates a recent observation, not a new business event.

## Operating boundaries and support candidates

Set finite snapshot/journal/transaction sizes, pending age, retry and catch-up
budgets before implementation. A stalled reader can consume source database disk;
monitor retained-log growth and stop according to an explicit source-protection
policy. Losing history after releasing a slot requires a new bootstrap, not a skip.
No automatic connector takeover is included: quiesce the former publisher before
restarting the sole owner. Broker-based CDC also inherits the broker category's
acknowledgement and ownership requirements.

Bound lifetime entity count against `maxStreams`; delete markers do not free streams.
Handle unavailable large values/partial update images by reconstructing from retained
state under a defined contract, or reject the profile. A fetch of today's row is not
a reconstruction of an earlier change. Table-wide operations without row identities, such as TRUNCATE, are unsupported
by the first profile: stop before acknowledging them and require a rebuild or
explicit mapping design. Never discard an unrecognised relevant operation as if
it were an irrelevant transaction. Schema changes pause capture for a versioned
mapping decision. Store exact pending bytes through that transition. Receipt age
remains distinct from source commit age and capture lag.

Run the connector beside the [protected operator listener](../../../zooglass/docs/protected-deployment.md),
with source database credentials scoped to the selected capture method. Do not
expose the operator port. Keep payloads and credentials out of diagnostics.

The reusable publication client proposed for producers still helps with sending
and receipts. Database-specific support should instead provide a snapshot/change
handover recipe, durable assignment journal, explicit deletion mapping and bootstrap
progress reporting. Prefer integrating an established capture engine when its
contracts fit, rather than implementing another log decoder. A provider-specific
example would need privilege/setup instructions and source resource limits.

A generic “connect any database” API would conceal the difficult parts. Compare
one CDC example with a simpler polling recipe during capability prioritisation.
Multi-row atomic visibility, automatic rebuild cutover and connector fencing remain
gaps, not features implied by this proposal.

## Evidence needed for a verified guide

Use a prepared ZooGlass JAR and a real chosen source database/capture format.
Verify independent source rows, expected views, assigned identities, journal state
and acknowledged boundaries. Test changes during snapshot; aborted and multi-row
transactions; two changes to one row in a transaction; delete/recreate; lost snapshot
session and abandoned resource cleanup; resume after complete staging and after
B is no longer retained but a later safe checkpoint is; catch-up across filtered
transactions and an idle table; crashes around receipt/journal/checkpoint;
replayed source changes; source retention loss; missing row images; schema change;
capacity limits; unsupported TRUNCATE without checkpoint advancement;
source/journal/target rollback; and the documented partial visibility.

Include polling counterexamples for missed intermediate changes and incomplete-scan
deletions, filter exit versus physical deletion, and a crash while saving comparison
state and its pending publication. Use barriers at known capture/commit boundaries, not timing guesses.
The selected provider must demonstrate stable replay identities and exact S/B handover
before the recipe is called verified. No such combined tests have run for this design.
