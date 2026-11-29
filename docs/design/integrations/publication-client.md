# Publication client and outbox contract

Accepted first implementation design, following the
[support comparison](https://github.com/sproates/zooglass/blob/445e175/docs/design/integrations/support-priorities.md).
The shared JSON/package foundation was delivered in [PR #239](https://github.com/sproates/zooglass/pull/239).
The [publication API](../../../clients/node/README.md) was delivered in
[PR #240](https://github.com/sproates/zooglass/pull/240). The separate
[durable outbox example](../../../examples/order-outbox/README.md) is implemented and
under review. It pins better-sqlite3 13.2.0, retains finite command evidence to
capacity and uses exclusive local application database ownership. Runtime
contract baseline: `299348c`.

Deliver a small Node/TypeScript client for standalone SQLite publication and a
separate application-owned durable-outbox example. The client handles bounded
transport and receipt interpretation. The application owns durable intent, sequence
allocation, target policy and resolution. Neither component makes a business
transaction atomic with ZooGlass or adds HA ownership to the standalone protocol.

## Package and reuse boundary

Propose `clients/node/` for a repository-local ESM package, and
`examples/order-outbox/` for the application. Target the repository's Node 26 line
initially. Export through a deliberate package entry point; no imports from Workbench
scenario modules. Public registry publication and browser support are separate work.

| Existing code                                    | Decision                                                                                                                                                                                                                                                         |
| ------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `workbench/src/execution/publication-receipt.ts` | Keep as a scenario helper. It reserialises events and checks broad statuses; do not export it as a durable SDK.                                                                                                                                                  |
| `workbench/src/service/ha/producer.ts`           | Reuse the immutable-input, bounded-attempt and identity-check patterns. Keep its hello/incarnation/generation/PostgreSQL protocol and public API unchanged.                                                                                                      |
| `workbench/src/service/ha/transport.ts`          | Use its bounded frames, fatal UTF-8 and cleanup tests as references. It negotiates an HA profile, so do not make the standalone client depend on it.                                                                                                             |
| `workbench/src/service/ha/recovery.ts`           | Keep HA behaviour. A small standalone attempt loop owns its own terminal/transient classification; no general recovery framework is needed.                                                                                                                      |
| `workbench/src/json/lossless.ts`                 | Extract the pure bounded exact-JSON implementation once into the client package with an internal export for Workbench. Keep the old Workbench path as a forwarding module so Decimal identity and existing imports survive. Preserve parser semantics and tests. |

Before moving JSON code, check every caller and the build/test dependency graph.
The client package must build before Workbench imports its output; update repository
scripts, lockfiles, CI selection and source maps together. No circular dependency or
duplicated parser class. Its current 64-container and decimal-expansion limits are
stricter than the runtime's envelope limit: document those client limits instead of
claiming support for every service-valid payload. Bound original UTF-8 bytes as well
as canonical parser allocation. Never re-encode input bytes for sending.

## Public surface

The following names define the proposed API contract, not existing exports:

```ts
preparePublication(bytes: string, limits?: PreparationLimits): PreparedPublication;
createProducer(settings: ProducerSettings): Producer;
producer.deliver(publication: PreparedPublication, signal?: AbortSignal): Promise<DeliveryResult>;
producer.close(): void;
assessRequiredTargets(receipt: Receipt, required: readonly RequiredTarget[]): TargetAssessment;
```

`PreparedPublication` is immutable and contains original bytes plus validated identity.
Preparation does no I/O. `PreparationLimits` selects the publication byte budget
within the documented parser limits. Preparation checks original and canonical byte
budgets; deliver rechecks both against its effective settings before I/O. The example
persists its limit configuration and uses it for original and restart preparation.
It validates the ordinary publication envelope, identifiers,
safe positive sequence, payload object and configured byte/parser limits.

The runtime requires an integral JSON token for publication sequence: `1.0` and
`1e0` are rejected even though the shared parser normalises them to Decimal `1`.
Add bounded envelope token inspection to preserve/check the original top-level
sequence token, resolving escaped member names and duplicate-key rejection consistently.
Do not infer token validity from the normalised Decimal or reserialise to repair it.
Facts, progress and retirement commands are outside this first API and are rejected rather
than silently stripped. Caller preparation must complete before its outbox transaction
commits the exact bytes; restart prepares the stored bytes again without rewriting.

`ProducerSettings` contains one explicit loopback operator origin, bearer credential,
publication/receipt byte budgets and attempt limits. Admit only `http://127.0.0.1`
with an explicit valid port and no credentials/path/query/fragment. Derive `/events`
internally, refuse redirects and unsupported subprotocols, and do not send a browser
Origin header. Remote TLS endpoints and discovery are outside this qualified profile.
Use the existing `ws` transport dependency with a maximum payload and one-message
receive bound. Do not expose credentials in result reasons or logs.

Defaults: 64 KiB publication, 1 MiB receipt, three attempts, five-second step timeout,
30-second overall episode and 250/500 ms delays before attempts two/three. All bounds
are finite; callers may narrow time/attempt limits. Byte limits may be configured up
to 16 MiB subject to parser limits. Validate settings before opening a connection.
Elapsed-time budgets use a monotonic clock. Each attempt owns and closes its socket;
late callbacks from a retired attempt cannot resolve another. One `deliver` is active
per producer, with no internal queue; a concurrent call fails before sending.

`close` is idempotent and terminal, aborts active work and closes its socket. Caller
abort or close returns an unresolved outcome if sending may have occurred. No
cancellation or socket close promises rollback. An already-aborted signal or a
producer closed before any send returns `unresolved` with `mayHaveSent:false` and
a cancellation/closed reason; it is not a programmer error. Once any attempt might
have sent, `mayHaveSent` stays true through later attempts and cleanup. Callers retain all unresolved intent
and may retry with a new producer after resolving the cause. The client never saves
state to disk and never automatically delivers another publication.

## Results and receipt policy

`DeliveryResult` is a discriminated union:

- `receipt`: validated, fully correlated receipt evidence with original raw bytes.
  This can be successful admission, a rejection, or memory-only admission. It does
  not mean the application should discard its outbox row.
- `unresolved`: original publication and a safe reason code, attempt count and whether
  any send may have occurred. Optional validated last processing-failure evidence is
  diagnostic, not successful completion.

Preparation/configuration/concurrent-use errors are programmer errors before I/O.
Network failure, timeout and `failed/processingFailure` can retry within the episode.
Malformed/mismatched/oversized responses, access refusal, unsupported protocol and
identity conflict/outside retention stop automatic attempts. Definitive correlated
rejections return their receipt; the application still decides whether they require
reconciliation. Unknown status/reason combinations are protocol failures, never
optimistically successful. Preserve valid `targets:null` and `fields:null` legacy
evidence explicitly.

Decode protocol numbers losslessly. Expose version as an exact decimal string or
null, and sequence as a validated safe integer; do not round a runtime version through
`JSON.parse`. Validate status/reason combinations and their version/target shapes
against current publication contracts, not the permissive scenario-helper interface.
A `committed/sqlite` or `duplicate/alreadyCommitted` proves the receipt's durable
admission only under this deployment contract. `applied/memory` and
`duplicate/alreadyApplied` do not. Receipt targets can be rejected despite durable
admission, and an accepted field need not have changed.

`assessRequiredTargets` is pure and explicit: each required view/entity/field must
have recorded acceptance, otherwise return failed or unknown with the relevant
outcome. Reject an empty requirement list for this strict helper. A nullable/missing
legacy outcome is unknown, not acceptance. Additional unrelated targets do not
implicitly satisfy requirements. The outbox requires both durable admission and a
successful strict target assessment; expose both facts separately for diagnostics.

## Example persistence and state transitions

Use a separate local SQLite application database, never ZooGlass's storage file.
The application and sole dispatcher are colocated with the operator listener for
this first example. The implementation slice must select and pin a supported SQLite
binding with verified transaction/rollback behaviour; no driver is silently presumed
from the presence of SQLite in the Java runtime.

Store five cohesive records:

- `orders`: business order ID and current state.
- `commands`: unique command ID, immutable canonical command content, original result
  and retention metadata, independent of the order's current state.
- `stream_counters`: source/epoch/entity and last allocated sequence, retained across
  deletion/recreation of a business row.
- `outbox`: stable row ID, command ID, immutable publication bytes and identity,
  required-target policy/version, state, bounded receipt evidence and diagnostics.
- `control`: schema/config identity, explicit dispatch-paused state, capacity counters
  and the example's operational continuity record. This is not a server incarnation pin.

One immediate application transaction validates command deduplication, checks finite
outbox rows/bytes, writes the order change, increments its counter and inserts its
prepared envelope. Rollback leaves the transaction unchanged. A matching duplicate command returns its
original recorded result even if the order
has since changed. Reusing an ID with different command content fails atomically.
The command record commits in the same transaction. Define a finite accepted ID
horizon with a retained retirement boundary; requests outside it are rejected for
reconciliation rather than treated as new after command evidence is pruned.
If the chosen ID scheme cannot distinguish retired IDs, keep the evidence and
stop at capacity instead of promising indefinite deduplication. Outbox
capacity failure rejects the business command. Commit before any socket send.

The dispatcher selects the oldest unresolved row, globally serially. It calls deliver,
assesses admission/targets and commits the receipt plus `delivered` state only when
both pass. Transient exhaustion persists `held` with the exhausted episode evidence;
ordinary
polling and process restart cannot start another episode for it. Explicit operator
retry releases that hold for the same bytes. Never-attempted or crash-interrupted
`pending` work may recover with the same bytes, with finite attempts per episode;
this is not a lifetime retry bound across crashes. A definitive policy/protocol failure
records `blocked`. Held and blocked rows stop later rows until an explicit retry or reconciliation.
No permanent `sending` marker may strand a row after crash; a lease is unnecessary
for the single-owner example. Multiple processes are excluded and must fail startup
through an exclusive application ownership mechanism qualified in the implementation.

If receipt arrives but the application crashes before saving it, the row remains
pending and retries the same bytes. A retained duplicate resolves it without another
business update. Delivered rows may be archived/pruned under a declared finite
policy while preserving counters, command-deduplication evidence and unresolved work.
Counters and byte accounting use transactional updates; capacity includes space for
bounded receipt evidence and recovery metadata, not just outgoing payloads.

A blocked row is never skipped automatically. The example exposes read-only inspection
and explicit retry of unchanged intent; destructive reconciliation is documented as
an operator procedure, not a convenient “give it a new sequence” command. No migration
of view mappings or backfill is hidden in retry.

## Storage continuity and the useful proof

Standalone has no wire incarnation pin. Both databases must preserve their histories
and the configured source/epoch. A managed restore/replacement procedure pauses and
quiesces dispatch before changing either store and requires reconciliation before
resuming. The local continuity record helps enforce that procedure but cannot detect
arbitrary external database replacement. Do not claim otherwise. Memory responses
must fail the example's durable policy even when they report a duplicate.

Acceptance tests use prepared service JARs and real protected `/events` and snapshot
interfaces. They must not trigger Java builds. Test the pure parser/policy separately
from transport and the combined transaction example. Use barriers or a controlled
receipt-dropping transport at known commit boundaries, not timing sleeps.

Required cases: integral sequence token parity including rejected decimal/exponent
forms and escaped field names; original/canonical preparation-limit parity on restart;
already-aborted/closed-before-send; two commands racing on one order; command duplicate
after an intervening update, changed-content command conflict and retired command
rejection; transaction
rollback; capacity rejection; malformed/oversized/wrong-identity receipt; target or
field rejection and legacy-null outcomes; memory initial/duplicate responses; lost
receipt after SQLite commit; application crash before receipt save; service restart;
abort after send; deadline exhaustion followed by poll and process restart without
implicit retry, then explicit retry of the same bytes; stale socket callbacks; concurrent deliver;
retained identity conflict/outside-window recovery; and controlled mismatched-store
restore with dispatch paused. Assert exact identities, original bytes, database rows,
receipts and resulting snapshots independently.

Extraction checks must preserve existing JSON, HA and scenario behaviour. Update CI
selection so client/example changes run their checks even though they sit outside
Workbench. The runnable guide must state observed results, prepared artifact/version
requirements, finite bounds and unverified limits. No throughput campaign or cloud
provisioning is needed for this correctness slice.

## Delivery and stop point

Implement client/extraction first, then the outbox example with its failure proof;
split extraction only if cohesive review warrants it. Normal review/fix and authorised
merge rules apply. Do not turn this into a universal journal, SDK family, remote
ingress service or broker adapter. Finish with one working business-to-view recipe,
then use that experience to select the next integration support item.
