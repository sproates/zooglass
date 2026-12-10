# Embedded configuration reference

This reference covers the expanded runtime JSON admitted by embedded 0.1.0–0.1.3.
Read the [profile overview](configuration-profiles.md) and the complete [Java tutorial](tutorial.md)
first. Pass the document to `EmbeddedRuntime.open` with matching storage options.
`contractVersion: 2` names the data format, not the library version.

## Build your configuration

1. Declare each source's ID and epoch. Sequence identity belongs to the original
   source/epoch/entity, across all event types in that stream.
2. Define views and fields. Choose how an incoming payload updates each field.
3. Add entity mappings only where source entity keys differ. Add source priority only where
   several sources compete for one field.
4. Decide whether to expose partial data or wait for required field contributions.
5. Add progress, late-event and receipt-age policies only when their semantics
   match the feed contract. Choose storage and limits explicitly.

### Required root settings

| Setting | Accepted value / meaning |
| --- | --- |
| `contractVersion` | Required integer `2`. |
| `storage` | Required `memory` or `sqlite`. There is no JSON-schema storage default; match the Java options. |
| `maxStreams` | Required positive 32-bit integer. Maximum distinct source/epoch/entity streams, including control-only streams. |
| `identityWindow` | Required positive 32-bit integer. Retained sequence range per stream, not a count of the last received messages. |
| `maxHistoryEntries` | Required positive 32-bit integer. Maximum entries in each history field. |
| `sources` | Required array of source definitions; IDs are unique. |
| `views` | Required array of view definitions; IDs are unique and each view has at least one field. |
| `delivery` | Optional object; defaults described below. |

The root capacities must be chosen explicitly; there are no fallback values for
missing properties. If sequence 100 is admitted with `identityWindow: 10`, its floor moves
to at least 91; older publications are rejected even after receipt records are
removed. History overflow rejects the whole publication without truncating history.
Stream/history/fact/pending limits count records or entities, not total bytes.

### Sources, views and entity keys

| Setting | Required, default and constraints |
| --- | --- |
| `sources[].id`, `sources[].epoch` | Required nonblank strings. Publications must match both. |
| `sources[].progress` | Omitted: `{"mode":"untracked"}`. No sequence-gap claim. |
| `progress.mode: contiguousSequence` | Requires `startSequence`, `maxReceivedRanges`, `maxMissingRanges`, each an integer from 1 to 9007199254740991. Use only for a contiguous promise per original entity. |
| `views[].id` | Required nonblank view ID. |
| `views[].fields` | Required nonempty object keyed by nonblank output field names. |
| `views[].entities` | Optional source-ID-to-resolver map; each source must be used by that view. Omitted entries use `envelopeEntity`. |
| `entities.<source>.mode: envelopeEntity` | Preserve the envelope entity ID. Does not accept `keys`. |
| `entities.<source>.mode: lookupEntity` | Requires `keys`, an exact string-to-string map. Nonblank keys/values, unique target per source. No trimming/coercion; a missing mapping rejects that view's contribution. |
| `views[].publication` | Omitted: `{"mode":"publishPartial"}`. Expose fields as they arrive. |
| `publication.mode: requireContributions` | Requires distinct declared `fields` and `maxPendingEntities` in 1–9007199254740991. Hold data until every required field has contributed; status remains visible. |

Different sources can map to the same canonical entity. Two keys of the **same**
source cannot map to one entity, because that would merge independent sequence
domains. A view resolver never changes publication/retry identity.

Required contributions are presence checks, not business approval or a freshness
threshold. An empty payload counts. Pending capacity counts waiting entities with
retained candidates or fact state, including a fact-retirement floor before any
create. Ordinary progress-only status consumes no pending slot. Exceeding capacity
rejects the publication or control atomically.

### Field inputs and strategies

Every field requires `mode` and either `sourceId` plus `type`, or a nonempty `inputs`
array of `{sourceId, type}` objects. Do not mix the forms. Sources must be declared,
types nonblank and source/type pairs unique. The field name is the containing JSON
key; `name` and `update` are not supported properties.

| Field setting | Behaviour and restrictions |
| --- | --- |
| `mode: arrival` | Replace with the last admitted payload in arrival order. |
| `mode: latestBySequence` | Retain the highest envelope publication sequence from each input source. |
| `mode: historyBySequence` | Retain payloads ordered by envelope sequence, bounded by `maxHistoryEntries`. |
| `mode: activeFacts` | Return active fact records ordered by birth sequence. Requires `facts`; forbids `property`. |
| `mode: sumActiveFacts` | Sum the top-level numeric `property` of active facts. Requires `facts` and a nonblank `property` name. |
| `conflict` | Omitted or `independentFields`: one distinct input source. Multiple event types from that source may share an ordinary field. |
| `conflict.mode: sourcePriority` | Requires `latestBySequence` and `sources` listing each input source exactly once, highest priority first. |
| `late` | Omitted: `{"mode":"acceptLate"}`. `rejectBehindWatermark` requires contiguous progress for every input source. |
| `freshness` | Omitted: `{"mode":"unspecified"}`. `receiptAge` requires `staleAfterMillis` in 1–9007199254740991. |
| `facts` | Exactly one input; no source-priority conflict. Requires `revision` (`firstFact` or `latestFactRevision`), `maxRetainedFacts` and `minimumBirthSequence` in 1–9007199254740991. |

`untracked`, `publishPartial`, `independentFields` and `unspecified` do not accept
parameters belonging to their alternative strategies. Facts/property settings on
ordinary update fields are rejected. Fact fields can still use entity mapping,
late-event, receipt-age and required-contribution policies.

Priority selects the highest-ranked **present** candidate, without freshness
fallback. Receipt age measures accepted contribution changes, not source event
time or connection health. Retries, ignored old payloads and watermarks do not
refresh it. Contiguous progress, watermarks, freshness and required contributions
are separate concepts; see [source progress](source-progress.md) for their control
documents and status semantics. See [facts](fact-collections.md) for create/revise/
retract, sums and retirement; a new publication sequence alone is not a correction.
Sum properties are top-level JSON numbers, not strings or JSON paths. Inputs and
totals must fit 38 decimal digits and at most 18 fractional places after trailing
zeros are removed; invalid or out-of-range contributions reject the publication.

### Delivery settings

These bound each pull subscription, independently of retained runtime state.

| `delivery` property | Default | Constraints |
| --- | --- | --- |
| `recovery` | `freshSnapshot` | Only supported value; a new handle starts from current state. |
| `slowClient` | `disconnectOnOverflow` | Only admitted policy in these embedded releases. |
| `maxQueuedMessages` | `128` | Integer from 2 through 65536. |
| `maxQueuedBytes` | `1048576` | Integer from 1 through 67108864; UTF-8 snapshot budget. |

`EmbeddedOptions` separately permits 1–1024 active subscriptions. Overflow and
oversized snapshots terminate handles with explicit reasons, not WebSocket close
codes; see [subscriptions](subscriptions.md).

## Runtime options, not service properties

Use `EmbeddedOptions.memory(limit)` or `.sqlite(path, limit)`. SQLite requires an
existing parent directory and exclusive ownership of its local database. Runtime
JSON `storage` must agree with these options. Network addresses, Spring properties,
service access-policy settings and HA ownership are not embedded configuration.
The library does not read `zooglass.config` or `zooglass.database` properties on behalf
of the application. Keep authentication and application endpoints in the host.

## Validate and change configuration

Opening validates unknown properties, duplicate keys, trailing JSON, unsupported
strategies, invalid references and numeric/string coercion. Integers must be integers,
not numeric strings or fractional values. Omit optional settings unless the reference
permits explicit null; `delivery`, `publication` and `facts` do not accept null.
Authored templates must be explicitly expanded into runtime JSON before opening.

Configuration is supplied when opening; editing a JSON file does not hot-reload a
runtime. Memory restarts start empty. SQLite reopen requires compatible existing
sources, epochs, progress contracts, views and the three root capacity limits.
Reordering definitions or adding startup sources/views is supported. Input order
is normalised; source-priority order remains significant. Delivery settings are
process-local and may change on reopen; they are not durable view definitions.

A newly added startup view begins empty. Retained publication retries do not backfill
it. Use a new view ID for changed mappings or policies, and a separate run/database
for incompatible source or retention changes. Preserve the old database and
configuration until recovery and rollback requirements are understood.

[Publication outcomes](publications.md) explain why top-level acceptance alone does
not prove every required target accepted. [SQLite recovery](sqlite-storage.md)
explains migration and uncertainty; [runtime ownership](lifecycle.md) explains exceptions.
