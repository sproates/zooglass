# Integrating files and batch exports

Design proposal based on ZooGlass main `299348c`. No importer or combined batch
recovery example is implemented. This category follows the
[database integration proposal](https://github.com/sproates/zooglass/blob/535e3d689c2d3daab332dd24af785886ed8b9460/docs/design/integrations/databases.md).

A business system exports its order state periodically. An importer validates a
complete export, records durable publication assignments and updates ZooGlass one
publication at a time. The file producer owns the export's identity, scope and
completeness; the importer owns validation, sequencing and recovery. ZooGlass does
not interpret files or atomically replace an entire view from a batch.

## Define the batch meaning first

| Profile | Meaning |
| --- | --- |
| Full snapshot of a declared scope | Contains every current member of that scope at a defined source boundary. Missing prior members can imply absence only after completeness is established. |
| Delta export | Contains explicit updates and removals since a specified predecessor/cursor. Missing rows mean no reported change, not deletion. |
| Independent observations | Each row is an observation. File order and arrival time are not necessarily business order; duplicates need explicit identity. |

The initial recipe is a bounded full snapshot of orders for one fixed scope,
account and tenant in an isolated ZooGlass deployment. Each file contains one row
per canonical order key and a complete replacement value. The producer promises
consistent contents for the declared boundary. The importer can verify structure
and a manifest, but a checksum cannot prove that the producer omitted no orders.
If the source cannot make this promise, use an observation profile without deletion
inference. Online exports without a consistent source boundary inherit the snapshot
limitations of the database category.

## Deliver immutable content with a manifest

Define a manifest containing producer/account, stable batch ID, monotonically ordered
export generation, expected predecessor, scope and schema version, source boundary,
file list, exact byte lengths, cryptographic digests and row counts. A batch ID is
not a filename or upload modification time. The source generation orders snapshots;
wall-clock timestamps alone do not establish that order. Bootstrap explicitly records
that there is no predecessor. Subsequent manifests declare their producer-lineage
predecessor. The importer compares that declaration with its own durable last-completed
batch; the producer's declaration does not prove importer completion.

The producer publishes a completion marker/manifest only after every immutable file
is available under the agreed transfer protocol. The importer must still verify
all listed bytes. A visible filename, quiet directory or successful partial download
is not proof of completion. The selected filesystem/object-transfer implementation
must demonstrate its completion and durability semantics; none is selected here.
For the initial handoff, the producer maintains an ordered retained manifest inventory
that the importer periodically enumerates after its last completed checkpoint.
Notifications are hints, not the only discovery mechanism. Retain immutable manifests
and bytes until matching importer completion, or for an explicitly bounded recovery
horizon. The producer must preserve a detectable retained-range/lineage boundary
when expiring exports. A missing predecessor or expired required content stops
import for reconciliation. A lost completion response is retried against the same
batch ID and the importer's stored completion evidence. If the producer can silently
remove the final export without an inventory boundary, detection/completeness cannot
be promised and that transfer profile is outside this baseline.

Authenticate the producer and bind the manifest to that identity. Checksums protect
content consistency, not provenance; use authenticated transfer/storage or signed
manifests according to the deployment contract.

Copy into an importer-owned staging area with finite byte, file and row bounds.
Reject path traversal, duplicate file names/row keys, unexpected files, unknown
schema and malformed types. The first recipe accepts an explicitly defined text
encoding and format, with no archives or executable content. Keep identifiers and
large numbers lossless during parsing; never silently coerce an ID or truncate data.
Verify the entire batch before publishing any part of it. A validation failure leaves
ZooGlass untouched and records why this batch was rejected.

A repeated batch ID must match the retained manifest and content identity. A changed
file under that ID is a conflict, not a resumed import. Preserve the originally
accepted bytes and state. A correction requires a new ordered batch referencing the
right predecessor; do not overwrite pending work.

## Durable import plan

```mermaid
flowchart LR
    P[Producer export and manifest] -->|Authenticated immutable batch| S[Bounded staging and validation]
    S -->|Complete import plan| J[Durable journal]
    J -->|One retained publication at a time| W[Local importer]
    W -->|Publication and receipt| Z[ZooGlass SQLite]
    Z -->|Mixed state possible during import| V[Application consumer]
```

Use source `orders-batch` with fixed epoch, order key as source entity and
`latestBySequence` for the row field. Preserve one account/tenant scope end to end.
Encode composite keys unambiguously. Use untracked progress; file completeness does
not imply a contiguous per-entity event stream or a ZooGlass watermark.

After complete validation, stage the entire bounded import plan. It contains immutable
publication envelopes, expected view/entity/field outcomes, row operation identities
and any derived absence operations. Operation identity is `(batch ID, canonical
entity key, operation kind)`, not a physical line number. Each affected entity gets
a fresh positive safe-integer sequence from its retained source/entity counter.
Counters span all event types, survive deletion/recreation and stop before exhaustion.
Use a deterministic key order to make the plan inspectable, not to imply cross-entity
business ordering.

Bound the expanded plan, not just the input: two disjoint snapshots of N rows
produce N present publications and N absences. Even an empty snapshot can generate
many absence operations. Before admission, validate total operation count and
encoded-envelope bytes and reserve journal capacity for the entire plan, bounded
per-operation receipts, and final membership/completion records. A receipt exceeding
its admitted bound stops safely with the operation unresolved; it must not consume
unreserved capacity or trigger pruning of pending work. Specify disk headroom and
an operator capacity-recovery path for storage failures rather than promising they
cannot happen.

Persist counter reservations, all assigned envelopes and a plan-complete marker
atomically in the journal before any send. An unfinished plan may be rebuilt only
if none of its assignments escaped that transaction. A restart of a completed plan
uses exactly those assignments, without reparsing mutable inputs or reallocating
sequences. The next batch cannot start until the current one resolves completely.
A plan-limit or reservation failure sends nothing and leaves counters, membership,
completed checkpoint and the previous view unchanged. This bounded design can reject
batches too large to stage in one transaction; a
chunked plan builder requires its own recovery protocol.

For a snapshot, publish each present row as `{present: true, value: ...}`. Compare
its membership with the last completed snapshot of the identical scope. Missing
prior members receive an explicit `{present: false}` publication; this is application
absence, not removal of the ZooGlass entity or reclamation of stream capacity.
A source filter change is a scope change and must not silently delete prior members.
An empty snapshot can imply absence for every prior member only with the same
trusted completeness contract and an explicit allowed-empty policy.

Bootstrap uses a new empty target and records its initial membership baseline.
Do not import over an unrelated populated view, where unknown prior entities would
survive. Delta mode is outside the initial example; it would require explicit remove
operations and a verified predecessor/cursor, not snapshot missing-row inference.

## Publication, completion and crash recovery

Send one retained envelope on `/events` at a time. Require correlated
`committed/sqlite` or `duplicate/alreadyCommitted`, plus the required target/entity
and field acceptance. Empty, rejected or legacy-null target evidence is unresolved
under this policy. Persist each receipt before advancing the plan. Acknowledged
identity admission alone is not sufficient. See [publications](../../../zooglass/docs/publications.md)
and [SQLite storage](../../../zooglass/docs/sqlite-storage.md).

If ZooGlass commits a row and the connection fails, reset it and resend the same
bytes. If a crash follows the receipt but precedes its journal commit, do the same.
A restart resumes unresolved operations from the completed plan, including derived
absence rows. No later batch can overtake them or advance their identity floor.

Once every planned operation has resolved, atomically commit batch-complete status,
the new membership baseline and the next accepted predecessor. Only then report
import completion or move a source checkpoint. A crash before this transaction
recovers the resolved plan and finishes the same transition. A lost completion
response is answered from retained completed-batch evidence without publishing again.
Batch-complete means the planned target outcomes were accepted, not that every
consumer observed every intermediate state.

A permanent target failure stops the batch and retains its plan. Earlier publications
may already be visible: abort is not rollback. Do not mark the batch complete or
advance membership past the failure. Mapping repair can require a newly designed
compensating/rebuild operation; retrying the same identity returns its old outcomes.
A replacement file cannot silently repair the in-progress plan. Operator recovery
must record what happened to already applied operations before accepting later work.

Database replacement/rollback, missing journal history or a conflicting batch lineage
requires reconciliation. `outsideRetention` is not permission to assign new identities.
A new view cannot be populated by retrying retained identities. Epoch changes,
rebuilds and live cutover need explicit design rather than an automatic reset option.

## Visibility, ordering and bounds

Consumers can see a mixture of old and new rows during an import, including during
failure recovery. Required contributions do not create a batch-wide barrier. An
application can hide access while importing, but this is an application-owned policy;
it must also handle existing subscriptions and cached displays. Atomic dataset swap
or snapshot isolation for readers is not supplied by this recipe.

Reject a stale generation, unknown predecessor or overlapping batch. The baseline
requires consecutive declared lineage even for full snapshots; skipping superseded
exports is a separate operator policy with explicit consequences. A duplicate
completed batch returns its recorded result; a higher generation containing the
same values is a distinct observation and may legitimately publish again.

Retain unresolved plans and bytes. Prune completed rows under a documented recovery
horizon while preserving per-entity counters, current membership, completed lineage
and manifest identity needed to recognise retries. If an old batch can no longer
be authenticated as a known retry, stop/reject for reconciliation rather than
reimporting it. Finite evidence cannot promise indefinite exact-content replay checks.
Bound journal growth, pending age, batch bytes, row count and retry duration. Stop
intake when full; never delete unresolved work to make space.

`maxStreams` counts lifetime source/epoch/entity tuples, including absent orders.
Snapshots do not clear it. Continuous operation uses latest fields; enabling history
would accumulate entries until `historyLimit` rejects the entire publication,
including its latest update. Use a finite history run or explicit migration plan.
Receipt-age freshness describes application at ZooGlass, not the export's source
time. Expose export generation/boundary separately, especially for old imports.

Run the importer beside the [protected operator listener](../../../zooglass/docs/protected-deployment.md)
and keep file-transfer credentials separate. Do not expose the operator port.
Prevent overlapping importer ownership. Log manifest IDs, counts, checkpoints and
errors without row content or credentials. Report validation, importing, blocked
and completed states separately from transfer success.

## Support candidates and validation

Useful support would be a manifest validator, bounded staging/import-plan example,
resumable journal, explicit snapshot-membership diff and a completion report. Reuse
the publication client for retained sends and target-policy checks. Keep format,
source completeness and deletion policy explicit in provider recipes. A generic CSV
uploader should not quietly infer identities, scope or absence semantics.

Compare this importer with database bootstrap needs before designing a shared plan
abstraction. Atomic dataset visibility and unbounded entity retirement remain gaps;
the example must not hide them behind a progress bar.

Verification needs a prepared ZooGlass JAR and a controlled real file-transfer/storage
mechanism. Independently check manifests, staged bytes, assigned envelopes, receipts,
views and membership. Cover partial upload, corrupt bytes, forged producer identity,
path traversal, duplicate keys, stale/out-of-order batches, changed content under one
ID, missed notification rediscovery, expired predecessor, lost completion response
at the producer, empty snapshot, disjoint/empty successor exceeding expanded-plan
bounds with no sends or counter/membership/checkpoint changes, scope changes,
delete/recreate, crash during planning, lost row
receipt, crash before completion commit, lost completion response, target failure
after partial application, history/stream/storage limits and journal/target rollback.
Prove no publication occurs before full validation, no later batch bypasses unresolved
work and deletion inference never uses a partial scan. No combined tests have run
for this proposed importer.
