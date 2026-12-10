# Choose a runtime profile and its configuration

ZooGlass has one reconciliation model, but the service, embedded library and HA
service do not accept identical deployment configurations. Choose the profile first,
then select the field strategies your application needs. A valid JSON document is
not proof that it can reopen an existing database or run in a timeline simulation.

## Keep the configuration layers separate

| Layer | Purpose | Where it belongs |
| --- | --- | --- |
| Runtime JSON, `contractVersion: 2` | Sources, entities, views, field strategies, storage and bounds | Service configuration file or the string passed to `EmbeddedRuntime.open`. |
| Optional authored JSON, `format: "zooglass-config/v1"` | Reuse local field templates | Offline `config expand` input; explicitly pass its expanded runtime JSON to the consumer. |
| Service startup properties | Files, network listeners, TLS, access, HA ownership and logging | Spring properties/CLI/environment, not runtime JSON. |
| `EmbeddedOptions` | Application-owned memory/SQLite selection and active subscription allowance | Java API; storage must agree with runtime JSON. |
| Workbench scenario and run mode | Generate, schedule and verify inputs | Workbench; this is not another service storage or field mode. |

The [configuration reference](configuration.md) gives exact fields, defaults and
bounds. [Configuration inspection](configuration-inspection.md) validates ordinary
runtime JSON and authored templates without opening storage. It does not certify
SQLite compatibility, HA deployment or timeline eligibility. The
[HA guide](ha-service.md) has its own deployment admission, and the
[timeline guide](../../workbench/docs/timeline-guide.md) states simulation limits.

## Shared behavioural choices

These choices are available in both the ordinary service and embedded memory/SQLite
profiles. Their exact interaction constraints still apply; support for two settings
individually does not make every combination valid.

| Configuration family | Choose it when | Important interaction |
| --- | --- | --- |
| Source `id`, `epoch`; publication identity | Inputs need stable retry identity and ordering | One sequence domain per original source/epoch/entity, across event types. Epoch is not a connection ID. |
| `entities`: `envelopeEntity` / `lookupEntity.keys` | Preserve a common key or map a known fixed correspondence | Mapping is view-local. Two keys from one source cannot map to the same target. Missing mapping can reject one view while another accepts. |
| Field `sourceId`/`type` or `inputs` | Route event types into named fields | Use one form; sources must be declared. Field `mode` is explicit. |
| `arrival` | Arrival order should decide replacement | Delayed arrivals may replace newer source values. No source-priority selection. |
| `latestBySequence` | Source sequence should decide replacement | Compare sequences within a source, not across unrelated sources. |
| `historyBySequence` | Retain ordered payload history | Whole-publication rejection at `maxHistoryEntries`; no automatic truncation. |
| `activeFacts` / `sumActiveFacts` | Individually identified contributions can be corrected or withdrawn | Exactly one input; required fact revision/bounds. Sums require a top-level numeric `property`; collections forbid it. |
| `facts.revision`: `firstFact` / `latestFactRevision` | Keep the first fact or accept later revisions | Birth identity, revision and publication sequence serve different purposes. Retractions retain tombstones until retirement. |
| `conflict`: `independentFields` / `sourcePriority.sources` | Use one source, or rank alternative source candidates | Priority requires `latestBySequence`; every source appears once in the rank. No freshness-based failover. |
| `publication`: `publishPartial` / `requireContributions.fields` | Show partial state or wait for named contributions | Required fields check presence, not freshness or business approval. Bound waiting entities with `maxPendingEntities`. |
| Source `progress`: `untracked` / `contiguousSequence` | Make no completeness claim, or track a valid per-entity sequence promise | Contiguous mode needs `startSequence`, `maxReceivedRanges`, `maxMissingRanges`; broker-wide offsets may not qualify. |
| Field `late`: `acceptLate` / `rejectBehindWatermark` | Accept late input or enforce a declared boundary | Rejection requires tracked progress on every input source. Watermarks do not supply missing values. |
| Field `freshness`: `unspecified` / `receiptAge.staleAfterMillis` | Classify age since a contribution changed | Retries, ignored old values and controls do not refresh age. Stale data is not automatically removed. |
| Root `maxStreams`, `identityWindow`, `maxHistoryEntries` | Bound streams, retained identity sequence range and history entries | Counts are not byte budgets. Progress-only streams also consume stream capacity. |
| `facts.maxRetainedFacts`, `minimumBirthSequence` | Bound retained facts and admit a birth range | Tombstones count. Explicit retirement changes floors; it does not move data identity retention or source progress. |

Ordinary multiple-event-type inputs from one source can share a field. Fact fields
require exactly one input, and source priority is not available for facts. Required
contributions, entity mapping, freshness and late policy can accompany fact fields
subject to the shared validation rules. Explicit `null` is not a universal default;
omit optional settings unless the reference permits it.

For complete examples, use the [service Orders/Sales walkthroughs](service/getting-started.md)
or [embedded quick start](embedded/getting-started.md). The detailed
[progress](source-progress.md) and [fact](fact-collections.md) references explain
observable status, control messages and failure/recovery behaviour.

## Service versus embedded deployment

| Choice | Ordinary service | Embedded library |
| --- | --- | --- |
| Storage | Runtime JSON `memory` or `sqlite`; SQLite path is `zooglass.database` | Same JSON choices, matched by `EmbeddedOptions.memory` or `.sqlite(path, limit)` |
| Live recovery | `freshSnapshot` on each subscription | Current snapshot at opening; application owns reader and reconnection |
| Slow reader policy | `disconnectOnOverflow` or `coalesceLatestState` | `disconnectOnOverflow` only |
| Queued messages | Default 128; 2–2147483647 per connection | Default 128; 2–65536 per handle |
| Queued bytes | Default 1048576; positive signed 64-bit limit per connection | Default 1048576; 1–67108864 per handle |
| Active subscription handles | Service connection/subscription ownership | Explicit `EmbeddedOptions` allowance, 1–1024 |
| Access | `openDemo` or `applicationPolicy` with separate protected listeners | Trusted in-process callers; application supplies authentication and authorisation |
| Dynamic views | `POST /views`; existing valid ID returns 409 | `registerView`; identical definition is `UNCHANGED`, different valid definition is `CONFLICT` |
| Progress and fact retirement | `/progress` and `/facts/retire` control sockets | `advanceProgress` and `retireFacts` calls |
| Health and logs | Service health and operational logger | Host application health, exceptions and receipt/subscription monitoring |

The packaged Orders configuration selects coalescing. To use its behavioural
configuration in an embedded application, change `delivery.slowClient` to
`disconnectOnOverflow`, verify queue limits and supply matching `EmbeddedOptions`.
That is an explicit delivery-policy change, not automatic profile conversion.

Queue budgets do not cap application-held snapshots, payload admission or all
retained state. Source and view capacity are separate. Receipt-age deadlines use
owned runtime resources; the subscription allowance is not a CPU worker count.

## PostgreSQL and HA are an explicit service profile

`storage: postgresql` belongs to `ha-static-v1`, selected through HA deployment
settings. Ordinary service and embedded validation reject it. Current static HA
admits at most three sources, two views, four fields in total and three fields per
view. It uses envelope entity keys, untracked progress, unspecified freshness,
accepted late input and ordinary arrival/latest/history fields. Fact strategies,
lookup mappings and progress/retirement controls are outside that profile.

Source priority and required-contribution policies remain subject to ordinary field
validation within these bounds. HA has its own negotiated client protocol and
ownership/readiness contract; do not point an ordinary standalone client at it and
assume its response semantics are unchanged. Follow the [HA operator guide](ha-operations.md)
for settings, topology and qualified failover scope. This is process failover over
one PostgreSQL primary, not general distributed scaling.

## Check changes before deployment

Validate and explain the runtime document before use. Then check the selected
profile: embedded `open` performs its additional checks before opening resources;
service startup checks deployment settings; HA uses its explicit admission path.
Finally qualify recovery with the existing database and configuration. These checks
answer different questions.

SQLite retains existing source contracts, definitions and bounds. Adding a view
starts it empty; old identity retries do not backfill it. Dynamic registration
requires saving the expanded startup catalogue. Changing delivery limits on restart
is different from changing persisted reconciliation rules. Read
[SQLite recovery](sqlite-storage.md) and [embedded lifecycle](embedded/lifecycle.md)
before treating configuration edits as migrations.
