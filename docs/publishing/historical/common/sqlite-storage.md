# Embedded SQLite storage and recovery

These storage contracts apply to embedded 0.1.0–0.1.3. Use `storage: sqlite` in
runtime JSON and `EmbeddedOptions.sqlite(path, limit)` when opening. The application
supplies its configuration string and closes the owner; no service command is needed.

The parent directory must exist. A missing database is created; an existing one is
validated and recovered. Use a local filesystem and one runtime per file. A second
owner fails to open. Do not remove or copy WAL files while the owner is running.
For a stopped backup and rollback procedure, read [runtime ownership](lifecycle.md).

Protected/tenant-bound databases are refused. Tenant adoption and service access
policy are not supported by these embedded releases. Do not modify ownership rows
to bypass that boundary.

## What survives a restart

One transaction saves the publication identity, retained sequence floor, affected
source-local candidates (including hidden updates), selected view values, field
provenance, original target/field outcomes, source progress ranges, watermark
retry versions, violation flags and commit version. Source contracts and view
definitions are also stored. ZooGlass restores and validates them before accepting requests.

- New publications return `status: committed`, `reason: sqlite`.
- Retained retries return `status: duplicate`, `reason: alreadyCommitted`,
  with the original commit version and target outcomes.
- Conflicts, expired identities and capacity limits retain the rejection rules.
- A lost acknowledgement does not undo a commit. Resend the same publication.

Startup configuration may reorder definitions or add sources and views. Existing
definitions, source epochs and capacity limits must remain unchanged. Removing or
changing them fails startup. A new view starts empty; retrying old publications
does not backfill it.

## Schema migration

All four historical embedded releases support data schemas 4–6. Earlier schemas
belong to development/service history, not earlier public embedded releases.
Schema 4 includes progress and field outcomes. Schema-1, schema-2 and schema-3 databases
migrate transactionally before readiness. Existing field values, publication
identities, retention floors, target outcomes and versions are preserved. Each
old single-source value seeds its candidate without replay; schema 1 also gains
provenance from its envelope-based definitions.

Old receipts return `targets: null`: schema 1 did not record those outcomes.
New receipts store an array. Migration failure leaves the original schema and
rows intact and stops startup. Unknown schemas are rejected. Legacy binaries that predate these formats cannot
reopen them; this is not an automatic downgrade path.

Equivalent single-input shorthand/expanded field forms and explicit/default
envelope resolvers normalise before configuration comparison. Lookup mappings
remain immutable for each view ID. Recovery checks every candidate against its configured resolver and retained
source stream, recomputes the selected winner to validate data/provenance, and
validates recorded target outcomes before serving requests. Input ordering is
normalised; source-priority ordering remains significant.

Existing sources normalise to untracked progress: retained receipts cannot establish
an earlier contiguous promise. Historical target records gain `fields: null`, while
schema-1 receipts still have `targets: null`. Migration preserves versions and data.
A control-only stream may have no data receipts; its watermark receipt and range
state are retained. Recovery validates ranges, source contracts and field outcomes.

## Storage failures

An unavailable database, unknown schema, incompatible configuration or invalid
recovered state prevents startup. ZooGlass never silently switches to memory.

A write or commit failure stops reads and writes and makes the runtime
unavailable. The Java operation throws `RuntimeUnavailableException`;
it does not return a committed receipt. Resolve the storage problem and restart to recover the database's
actual committed state, then retry.

This deliberately treats even a successfully rolled-back write failure as requiring
restart. It avoids continuing when the commit result could be uncertain.

## Implementation and verification

The store uses SQLite WAL with `synchronous=FULL` and exclusive connection
ownership. Automatic checkpoints run at 1000 WAL pages; unused WAL space is
limited to 4 MiB when reset. Stream and history admission limits bound retained
entry counts, not total bytes. Changed streams and views are written separately,
so each event does not rewrite every entity.

The pinned [Xerial JDBC driver 3.54.1.0](https://github.com/xerial/sqlite-jdbc/releases/tag/3.54.1.0)
bundles SQLite 3.54.1. SQLite documents its
[synchronisation settings](https://sqlite.org/pragma.html#pragma_synchronous)
and [local-host WAL requirements](https://sqlite.org/wal.html).

The shared storage implementation has restart, retained identity, exclusive-owner,
corruption and transaction-failure tests. Historical release reports qualify the
published library's consumers and directional upgrades. This reference does not
claim that every later service test was run against every historical library.
Storage guarantees depend on functioning filesystem sync; they are not a guarantee
against power loss or defective hardware.

Required-field views retain their candidates and exposed data in the existing
schema-4 view row. Recovery checks that waiting rows expose no data or provenance,
recomputes required-field presence and validates the configured pending limit.
Required contributions were already supported in embedded 0.1.0. These schema
rules are feature-dependent encodings, not a chronology of the four public patch
versions. Retain a stopped backup before a version or configuration upgrade.

## Receipt age and restart

Selecting receipt age upgrades storage to schema 5 in a startup transaction.
Configurations using only unspecified freshness continue to write schema 4.
Keep a pre-upgrade backup to return to a previous binary after opting in.

Each timed candidate retains its own receipt evidence. Data, controls and expiry
commits record the greatest wall time observed. While running, ZooGlass measures
elapsed time on a monotonic clock. At startup it accounts for downtime and
reconciles due fields before serving snapshots. If the wall clock has gone
backwards, previously timed candidates become age-unknown until replaced.
A retry retains its original receipt and version across an expiry commit.

ZooGlass compares wall time with monotonic elapsed time at commits. This detects
a backwards adjustment even when the new wall reading exceeds the previous one.
If the readings establish a backwards step, ZooGlass marks earlier receipts
in that same transaction. Their running deadlines still use monotonic time.
On restart those receipts become age-unknown even if wall time has caught up.
Schema upgrade, configuration and startup age reconciliation commit together.
If the initial clock write fails, the previous configuration can reopen the database.

## Retained facts

[Fact-enabled configurations](fact-collections.md) use schema 6. Field records,
tombstones, retirement floors, projections and fact metadata in publication
receipts commit together. A floor may survive without a present contribution.
Recovery validates records and recalculates projections before readiness.
Non-fact configurations retain their schema-4/5 encoding.
