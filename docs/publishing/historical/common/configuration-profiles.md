# Configure the historical embedded profile

This profile applies to embedded 0.1.0–0.1.3. Pass expanded runtime JSON to
`EmbeddedRuntime.open` and choose matching `EmbeddedOptions`. Validation finishes
before storage and timers are acquired. A valid configuration is not proof that it
can reopen an existing SQLite database.

## Storage and capacity

Use `contractVersion: 2`. Select `storage: memory` with `EmbeddedOptions.memory(limit)`,
or `storage: sqlite` with `EmbeddedOptions.sqlite(path, limit)`. The parent directory
must exist; one runtime owns each local SQLite file. Protected stores and
PostgreSQL are not supported by this embedded profile.

| Setting | Meaning |
| --- | --- |
| `maxStreams` | Maximum distinct source/epoch/original-entity streams, including progress-only streams. |
| `identityWindow` | Retained sequence range per stream; not a count of arrival attempts. |
| `maxHistoryEntries` | Maximum entries in each history field; capacity exhaustion rejects the publication. |
| `delivery.maxQueuedMessages` | Default 128; 2–65536 per subscription handle. |
| `delivery.maxQueuedBytes` | Default 1048576; 1–67108864 UTF-8 bytes per handle. |
| `EmbeddedOptions` subscription allowance | 1–1024 active handles, independent of entity/storage limits. |

`delivery.recovery` is `freshSnapshot`; `delivery.slowClient` is
`disconnectOnOverflow`. Omission selects these defaults. Other slow-reader policies
are refused. Queue limits do not bound snapshots retained by application code or
all payload/state memory. See [subscription termination](subscriptions.md).

## Describe sources and views

Declare each source's nonblank `id` and `epoch` once. Fields refer to declared
sources and event types. Sequences belong to the original source/epoch/entity stream,
across event types. Use the same identity and content for retries.

An ordinary field uses either `sourceId` and `type`, or a list of distinct `inputs`.
Choose an explicit mode:

| Mode | Result |
| --- | --- |
| `arrival` | Replace the value on arrival, even when its sequence is older. |
| `latestBySequence` | Select the highest sequence within a source stream. |
| `historyBySequence` | Keep an ordered payload history, without automatic truncation. |
| `activeFacts` | Retain independently identified facts that can be revised or withdrawn. |
| `sumActiveFacts` | Sum a configured top-level numeric `property` from retained active facts. |

Distinct event types from one source may share an ordinary field. Multiple sources
need `latestBySequence` and an explicit `sourcePriority` ordering containing each
source once. Sequence numbers do not compare across unrelated sources. Priority
is not freshness-based failover. Fact fields require exactly one input and their
fact policy; they do not support source priority.

View-local `envelopeEntity` preserves the source key. `lookupEntity.keys` maps a
fixed source key to a canonical view entity. Missing mappings can reject one view
while another accepts; two keys from one source cannot map to the same canonical
entity. Use data entities rather than a definition per order/customer.

## Add explicit policies

| Policy | Supported meaning |
| --- | --- |
| `publication: publishPartial` | Default; expose contributions as they arrive. |
| `requireContributions` | Wait for named fields; `maxPendingEntities` bounds waiting entities with candidates or fact state, including pre-create retirement floors. Presence is not freshness or business approval. |
| Source `progress: untracked` | Default; make no completeness claim. |
| `contiguousSequence` | Require `startSequence`, `maxReceivedRanges` and `maxMissingRanges` for a valid per-entity promise. |
| Field `late: acceptLate` | Default; use the update strategy for late input. |
| `rejectBehindWatermark` | Refuse late contributions; every input source must have tracked progress. |
| Field `freshness: unspecified` | Default; do not classify receipt age. |
| `receiptAge` | Require positive `staleAfterMillis`; stale values remain present. Retries and controls do not refresh age. |
| Fact revision | `firstFact` or `latestFactRevision`, with `maxRetainedFacts` and `minimumBirthSequence`. Tombstones consume capacity. |

These settings interact; individually supported options are not freely combinable.
Unknown properties, unsupported policies and invalid references fail validation.
Explicit null is not a universal default. The [detailed configuration reference](configuration.md)
gives the shared JSON fields and constraints. The restrictions here and the selected release's API are the authority for
embedded admission.

Progress, receipt age, required contributions and facts were already available in
0.1.0. See [progress and facts](controls.md) for their Java controls. No callback or
network endpoint is installed by choosing a configuration policy.

## Change a stored configuration

Configuration is supplied at opening; editing a source JSON file does not change an
open runtime. A compatible SQLite reopen may reorder definitions or add sources and
startup views. Existing definitions, source epochs and persisted capacity rules must
remain compatible. New views start empty; retained retries do not backfill them.
The common instructions do not require a dynamic-configuration API.

Keep the original configuration with a stopped backup before upgrades. The
[ownership and recovery guide](lifecycle.md) explains uncertain outcomes and
rollback limits. Optional authored templates must be expanded before calling `open`;
these releases do not expand them implicitly.
