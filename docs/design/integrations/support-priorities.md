# Making ZooGlass integrations easier

Accepted comparison, originally based on main `299348c` and the category designs linked below.
Those designs are not merged implementations or verified connectors. This document
compares the work they expose and recommends one bounded first delivery.

**Start with a small Node/TypeScript publication client and one durable-outbox
reference application.** Together they would remove repeated protocol work and
show how a real business transaction survives interrupted delivery. A client alone
would leave the hardest responsibility, durable intent, to an unexplained callback.
The recommendation was accepted. The [publication client](../../../clients/node/README.md)
is delivered; the [durable order outbox](../../../examples/order-outbox/README.md) is
delivered in PR #241. The original comparison below records the scope and
reasons for that choice.

## What the designs have in common

All seven incoming categories need correct publication identity, immutable retry
bytes, receipt correlation and an explicit target-outcome policy. Their upstream
acceptance rules differ. An outbox commits with a business transaction; a webhook
receiver accepts responsibility into an inbox; a broker coordinates its checkpoint;
a batch importer validates a complete plan. One generic acknowledgement callback
would conceal those differences.

| Reviewed foundation                                                                                                                                           | Repeated work worth supplying                                   | Work that remains source/application-specific                                |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------- | ---------------------------------------------------------------------------- |
| [Application producers](https://github.com/sproates/zooglass/blob/8e6a2b06c45a029b50249086a472172cff0aa52d/docs/design/integrations/application-producers.md) | Publication client and durable-outbox example                   | Business transaction, sequence allocation, required target policy            |
| [Brokers/logs](https://github.com/sproates/zooglass/blob/43be55035f0fe8aca1bc25ef6a73aa7e8c352434/docs/design/integrations/brokers-and-logs.md)               | Same client plus journal/checkpoint recipe                      | Partition ownership, logical identity and safe upstream acknowledgement      |
| [Databases](https://github.com/sproates/zooglass/blob/535e3d689c2d3daab332dd24af785886ed8b9460/docs/design/integrations/databases.md)                         | Capture-engine example, assignment journal and bootstrap report | Consistent snapshot/change boundary, schema, source resource limits          |
| [Webhooks](https://github.com/sproates/zooglass/blob/8c72855031482a246c84478aab44bb16176e9821/docs/design/integrations/webhooks.md)                           | Verified receiver/inbox example and client                      | Signed identity/account binding, provider retry and fetch semantics          |
| [APIs](https://github.com/sproates/zooglass/blob/61d7298ffcff8998d68b41eeeff48954aec0ee25/docs/design/integrations/apis.md)                                   | Bounded polling and observation journal                         | Sampling, absence, API revision and request-completion policy                |
| [Telemetry](https://github.com/sproates/zooglass/blob/d54895799874d519b5abae321b64b4fefb2a32c0/docs/design/integrations/telemetry.md)                         | Gateway/envelope recipe and client                              | Device persistence, authenticated acceptance, boot order and loss policy     |
| [Batches](https://github.com/sproates/zooglass/blob/bdf1d02f5aefb35aee41bec86e36630494fc49a9/docs/design/integrations/batches.md)                             | Manifest validator and resumable importer                       | Source completeness, lineage, membership/deletion scope                      |
| [UI consumers](https://github.com/sproates/zooglass/blob/b2e19b823e72216e16a41284fcebadd174229b7c/docs/design/integrations/consumers.md)                      | Package existing baseline/recovery behaviour                    | Rendering and authorised offline-display policy                              |
| Application services, same consumer design                                                                                                                    | Typed read/outcome helper                                       | Business approval, cache access scope, transaction with authoritative system |
| Downstream processors, same consumer design                                                                                                                   | Destination-specific reconciliation example                     | Side-effect idempotency/fencing, purge and every-transition requirements     |

## Compare the candidates

Sizes and PR counts are planning ranges, not delivery promises. They assume one
language, one bounded example and reuse of existing protocol evidence. New provider
constraints can change them. A PR is a coherent review unit, not a target for splitting
otherwise inseparable changes.

| Candidate                                           | Benefit                                                                    | Main cost/risk                                                                            | Initial size / likely PRs            | Position                                                     |
| --------------------------------------------------- | -------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------- | ------------------------------------ | ------------------------------------------------------------ |
| Publication client + outbox example                 | Shared input foundation plus one demonstrable business-to-view integration | Must preserve persistence ownership and avoid overstating duplicate/durability guarantees | Medium, 3–4                          | Recommended first                                            |
| Viewer/read package                                 | Removes repeated generation, baseline and access-state handling            | Browser and HA profiles differ; extraction must preserve current qualification            | Medium, 2–3 for one selected profile | Strong next alternative                                      |
| One webhook receiver                                | Concrete external-system use case and reusable inbox pattern               | Provider authentication/replay semantics; public endpoint and credentials                 | Medium–large, 3–5                    | First external connector candidate after foundation          |
| One broker connector                                | Useful durable feed with clear failure tests                               | Ownership/rebalance and checkpoint semantics exceed a send wrapper                        | Large, 4–6                           | Select when a concrete broker use case exists                |
| API polling helper                                  | Covers periodic refresh and webhook hydration                              | Easy to hide sampling/absence errors or grow into request orchestration                   | Medium, 2–4                          | Follow an explicit API contract                              |
| Batch importer                                      | Useful onboarding/bootstrap with resumable evidence                        | Completeness, expanded plans, lineage and partial visibility                              | Medium–large, 3–5                    | Useful when export-based onboarding is prioritised           |
| Database capture example                            | High-value connection to existing data                                     | Snapshot handover, privileges, log retention and schema evolution                         | Large, 4–6                           | Integrate an established capture engine; avoid a new decoder |
| Telemetry gateway example                           | Shows offline/reboot behaviour and durable acceptance                      | Device/firmware qualification and protocol-specific ack ownership                         | Large, 4–6                           | Needs a chosen device contract                               |
| Downstream reconciler / durable every-change output | Enables destinations or transition-driven processing                       | Different scopes: destination fencing versus new replay/retention runtime contracts       | Large; scope before estimating       | Separate design decision                                     |

The client/outbox pair wins on breadth and demonstrability, not because source
connectors become trivial afterwards. A viewer package is attractive but mostly
packages behaviour already demonstrated by reference clients. The input pair adds
a missing durable business-transaction example without requiring provider accounts,
public ingress, device hardware or new runtime semantics.

## First delivery boundary

Propose Node/TypeScript because Workbench already exercises the protocol and contains
reference producer, transport, exact-JSON and recovery code. Keep the reusable client
outside Workbench scenario orchestration, with an explicit module boundary. Audit
which existing code can be reused or extracted before implementation; do not copy
HA ownership logic into an incompatible standalone protocol.

The first qualified profile is standalone ZooGlass with SQLite and local protected
operator ingress. Memory-mode success must not satisfy its durability requirement.
Reject both `applied/memory` and `duplicate/alreadyApplied` under this durable policy.
Standalone provides no wire incarnation pin equivalent to the HA reference producer.
Retries assume one known continuous ZooGlass store, one continuous application/outbox
history and exclusive ordered dispatch. Replacing or rolling back either database,
or restoring them from mismatched points, requires an operator-controlled pause and
reconciliation before sends resume. A SQLite receipt cannot detect a wrong replacement
store by itself; don't advertise automatic detection or seamless restore recovery.

HA reference behaviour remains under its existing qualification; adding it to this
package is not automatic. Browser publication and remote operator access are excluded.
Public package registry publication is a separate release decision; repository-local
consumption is sufficient for the first delivery.

The client should accept caller-assigned publication identity and immutable bytes,
validate within finite size/protocol bounds, correlate receipts, and provide bounded
transport attempts while retaining unresolved input. It must expose identity admission,
durability and target/field outcomes separately. A `resolved` transport operation is
not synonymous with business success; a definitive rejection still needs the caller's
policy. Nullable legacy outcome evidence must not silently pass a strict target policy.

The application must durably save identity and bytes before the first send. The client
must not allocate sequences, save arbitrary payloads behind an opaque retry callback,
advance a source checkpoint or declare a business transaction complete. Cancellation
stops client work but cannot undo an already applied publication. The caller retains
ambiguous work and retries the same input. Transport defaults, validation and error
classification belong in the client; durable intent and recovery decisions belong in
the application. Pin the exact proposed API and failure states in the first design slice.

Use a separate SQLite application database for the proposed example, containing a
small order table, per-order counters and an outbox. It must not share ZooGlass's
storage file. One application transaction writes the order change, counter and
immutable outbox record. A single dispatcher resolves one record at a time under an
explicit required-view/field policy. The outbox has finite rows/bytes; exhaustion
rejects the business transaction rather than silently losing publication intent.

The dispatcher runs on the operator host and has access to the example's application
transaction/outbox database. The simplest demonstrator colocates that application
and its separate database there. A remote application needs an explicitly designed
local producer/relay arrangement; that is outside this first pair. Firmware and
arbitrary capture engines cannot directly reuse this Node library or inherit the
example's SQLite transaction pattern. The publication contract and failure rules
transfer across categories; language/deployment implementation reuse is narrower.

This choice keeps the example self-contained and demonstrates the transaction
pattern. It does not claim that SQLite represents all customer databases or is the
runtime's recommended production storage for every deployment. Dependency selection,
supported Node version and packaging remain implementation-design choices based on
current repository support, not a new cross-language promise.

## Proposed reviewable slices

1. **Client contract and reuse audit.** Specify public types, bounds, exact-number
   handling, cancellation/retry outcomes, supported deployment and application
   persistence ordering. Map each responsibility to existing code or a justified
   new module. Define the outbox schema and crash boundaries alongside that API.
2. **Bounded publication client.** Implement and test the selected contract against
   real prepared ZooGlass artifacts. Keep Workbench entry points compatible and
   update affected source maps if modules move. No runtime feature is presumed.
3. **Durable-outbox example and guide.** Implement atomic business intent, dispatcher,
   finite storage and operator recovery; verify the combined failure paths below.
4. **Optional extraction/qualification split.** Use a separate PR only if reuse or
   qualification size warrants it. It does not add another feature to the scope.

Stop after the pair works and its guide is verified. Review its usefulness before
selecting the first external connector. Don't build a general journal abstraction
for every category yet: outbox, inbox, capture ledger and batch plan have different
transaction and retention responsibilities.

## Evidence that makes the pair useful

A developer should be able to run the example, change an order, interrupt delivery,
restart it and observe the expected view without reconstructing the recovery rules.
Use prepared JARs; tests must not trigger builds. Assert independent order/outbox
state, immutable identity/content, receipts and HTTP snapshots. Include business
transaction rollback, concurrent changes to one order, crash before send, lost
receipt after commit, crash before outbox resolution, SQLite service restart,
conflicting identity, rejected target, capacity exhaustion and explicit operator
recovery. Prove neither first-application nor duplicate memory responses can pass the durable
policy. Include an operator-controlled store-replacement/mismatched-restore trace:
stop the dispatcher before replacement, retain unresolved evidence, and require an
explicit reconciliation decision before resumption. This checks the documented
operational procedure, not a nonexistent standalone incarnation detector.

Fault injection must hit known boundaries, not rely on timing luck. Inspect adjacent
storage/access/error contracts when extracting code, and preserve the existing HA
and reference-client behaviour with focused checks. An independent test must show
that retrying never assigns a second identity or re-reads a changed business row.
Keep source/epoch/entity retention and outside-window recovery limits visible.

Report measured example results and supported versions before calling the guide
verified. Performance scaling, HA expansion and generic database compatibility are
not acceptance criteria for this first pair. No new campaign or cloud environment
is needed merely to approve this recommendation.

## Gaps requiring their own decisions

The category pass exposes capability limits as well as reusable code: durable
subscriber replay, atomic batch/multi-row visibility, safe automatic connector
fencing, unbounded entity churn, and request-generation completeness are not supplied
by a client library. Record concrete demand before promoting any to runtime work.
Do not disguise these gaps with callbacks or imply that examples prove them solved.

The accepted client/outbox pair is delivered. The selected next design scope is
[Kafka and RabbitMQ upstream adapters](kafka-and-rabbitmq-adapters.md), with separate
contracts and acceptance for replayable logs and acknowledged queues. Neither is
implemented. Downstream adapters and runtime output storage are excluded from this
programme. Public package release remains a separate decision.
