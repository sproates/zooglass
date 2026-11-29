# Integrating request/response APIs

Design proposal based on ZooGlass main `299348c`. No API adapter, request coordinator
or combined example is implemented. Related proposals cover
[database polling](https://github.com/sproates/zooglass/blob/535e3d689c2d3daab332dd24af785886ed8b9460/docs/design/integrations/databases.md)
and [webhook-triggered fetching](https://github.com/sproates/zooglass/blob/8c72855/docs/design/integrations/webhooks.md).

An application may fetch order, payment and courier information from independent
services. It can keep a shared view updated in the background, or fetch those
services to answer one request. Those are different contracts. ZooGlass can maintain
a view of published contributions; it does not schedule remote calls or establish
that their results belong to the same request or source transaction.

## Choose the integration contract

| Profile | Meaning |
| --- | --- |
| Background refresh | Publish sampled service state for a bounded set of entities. Consumers can read the last known values with explicit age and availability information. |
| Demand-triggered shared refresh | A request triggers refresh of a shared view. The application decides whether to return cached state, partial progress or wait; old contributions may still be present. |
| Request-scoped aggregation | Results must belong to one request generation and satisfy its deadline/completion policy. The application owns correlation, cancellation and completion; this is not supplied by existing required-contribution settings. |
| API with a documented change cursor | Can offer stronger incremental capture only under that API's retention, ordering and replay contract. Treat it as a source-specific change feed, not ordinary polling. |

The first runnable candidate is background refresh for a fixed, bounded list of
order IDs from two configured read APIs. Each service owns a different field,
using a separate ZooGlass source. One trusted account/tenant uses an isolated
ZooGlass deployment; another account cannot share bare entity keys. API credentials,
returned resource identity and view access must bind to that same scope.

## Background refresh recipe

```mermaid
flowchart LR
    S[Bounded refresh scheduler] --> A[Configured read APIs]
    A -->|Validated observations| J[Durable observation journal]
    J -->|Retained publications| W[Local publisher]
    W --> Z[ZooGlass SQLite]
    Z -->|Values and explicit status| U[Application consumer]
```

Use one scheduler/worker with no overlapping refreshes in the baseline. Resolve
pending journal work before fetching again. Sources `orders-api` and `payments-api`
map entity `order-42` to their respective fields using `latestBySequence` and
untracked progress. A whole refresh across sources is not atomic; readers may see
one new field alongside another old field.

1. Select the next configured entity/source using a bounded schedule. Read only from
   configured API origins with appropriate credentials and TLS verification. Validate
   entity/account, schema, response size and deadline. Callback-supplied URLs or
   pagination links must not redirect credentials to untrusted hosts.
2. Classify the result under the provider contract. A timeout or access failure is
   unavailable, not deletion. A 404 establishes absence only where documented.
   A successful response may still be cached or eventually consistent; don't infer
   a business revision from its arrival time.
3. In one journal transaction, record the observation identity, fetched representation,
   comparison state, any cache validator and the entire ordered publication set
   for that attempt. Successful fetch, not-modified or confirmed absence reserves
   data then success-status envelopes; failure reserves a status envelope only.
   Store both with the same attempt ID before sending either.
   Allocate a distinct sequence per envelope from the retained source/entity counter,
   across event types. The shared attempt ID is not a shared publication identity.
   Counters are positive safe integers, survive restart/delete/recreate and stop at
   exhaustion. Local sequence orders observations, not source business changes.
4. Send stored bytes on `/events`. Require a correlated `committed/sqlite` or retained
   `duplicate/alreadyCommitted`, and the expected target/entity/field acceptance.
   Track and persist each envelope's receipt independently; resolve the attempt
   only when its whole ordered set resolves. Resume any remaining envelope before
   fetching again. Record receipts and resolution together.
   Rejected or ambiguous outcomes stop dispatch; finite retry exhaustion leaves work
   pending and alerts. See [publications](../../../zooglass/docs/publications.md).

A crash before observation persistence can refetch a newer response because no
publication was assigned. A crash after persistence resends the original envelope.
Never fetch again under an already assigned publication identity. A lost receipt
after ZooGlass commit is recovered by resetting the connection and retrying the
same bytes. Database rollback or replacement requires reconciliation of journal
and target history; changing the epoch or assigning a fresh sequence is not a
repair for an ambiguous retry.

If the provider supplies an ordered revision, a separate mapping may use it, but
must define its range, scope and deletion behaviour. Do not mix local observations
and provider revisions in one sequence domain. ETags are equality validators, not
sortable revisions. HTTP conditional requests and response semantics are defined
in [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html); a provider recipe must
still establish what resource, representation and credentials a validator covers.

## Values, unchanged observations and failed refreshes

For this recipe each data field contains an observation wrapper:
`{attemptId, present, value, observedAt}`. Successful fetches publish a new observation even
when the business value is unchanged. `observedAt` is connector observation time,
not source event time. A provider-confirmed absence uses `present: false`; it does
not delete the ZooGlass entity or reclaim stream capacity.

A conditional not-modified result can reuse only the retained representation bound
to the same resource, request variant and credentials. A not-modified result
revalidates that representation under the provider's validator semantics, which may
be weak; it proves neither byte equality nor source-change time. Commit its updated observation
and publication atomically. If that representation is missing, fetch unconditionally;
never publish an empty value or infer absence. Keeping validators but losing the
associated representation is an invalid recovery state.

Expose acquisition status as a separate field, for example `lastAttempt` and
`outcome`, with an explicitly configured event type. A failed fetch updates that
status while retaining the last good data observation. Allocate its publication
from the same source/entity counter across types. This is application observation
metadata, not ZooGlass's built-in delivery or freshness status. Persist attempt
outcomes before publication just like values; do not claim to reconstruct attempts
lost before their journal commit.

Data and acquisition status are separate publications reserved in the same attempt
transaction. Both carry its attempt ID. They can temporarily
disagree, so correlate them with observation/attempt IDs and do not infer an atomic
refresh result. If the worker crashes after the data receipt but before the status
receipt, recover the same attempt and finish its retained status envelope before
another fetch. A new status assignment must never depend on the data send completing.
Status traffic and repeated unchanged observations advance the
identity floor and consume capacity. Baseline serial dispatch prevents it from
overtaking an unresolved publication.

Receipt-age freshness means when ZooGlass selected a changed contribution. A new
observation wrapper can refresh it without a business change. A deduplicated or
ignored publication does not. If a future adapter suppresses unchanged values,
receipt age alone no longer means recent successful polling; the observation policy
must say so. See [freshness and required fields](../../../zooglass/docs/source-progress.md).

## Lists and pagination need an additional contract

The fixed-entity recipe avoids pretending a paged list is a consistent snapshot.
If enumeration is required, define page bounds, cursor expiry, stable ordering and
whether pages share a source snapshot. A failed/partial scan cannot establish
absence. Persist a completed scan generation and its resumable diff before using
missing entries to publish absence. Leaving a filter means leaving that projection,
not necessarily deletion from the source system.

A provider without a consistent enumeration contract may yield omissions or repeats
while pages change. A seen-ID set can suppress repeats but cannot prove that nothing
was omitted. Do not promise complete membership or deletion detection in that mode.
Likewise an `updated_since` timestamp requires explicit tie, visibility and deletion
rules. Use a proper change cursor or reconciliation recipe where those matter.

## Request-time aggregation remains application-owned

For one user request, the application coordinator needs an immutable request/generation
ID, expected service set, deadline and completion policy. It associates each response
with that generation, ignores late responses from cancelled/superseded work, and
reports each service as pending, successful, unavailable or timed out. It must decide
whether partial display is useful and whether “complete” requires success or merely
terminal outcomes. Cancelling the coordinator does not undo a remote request.

A shared ZooGlass entity can already contain older contributions. `requireContributions`
checks configured field presence, not that each service has answered this generation.
Publishing request ID in payloads does not make ZooGlass reject wrong-generation
responses. The coordinator must enforce correlation before publication and consumers
must enforce the agreed display/completion contract. It cannot infer completion
merely because the view is no longer waiting.

Creating a new entity for each request avoids mixing generations but consumes
retained stream/entity capacity without a general retirement API. This is unsuitable
as an unbounded request cache. Reusing bounded keys needs a proven reset/generation
protocol; ordinary field replacement and freshness do not supply one. For now,
keep request-scoped fan-out and its transient result in the application, optionally
publishing independently useful shared state under the background-view contract.
A reusable fan-out coordinator would be an additional product responsibility, not
something hidden inside an ingestion helper.

## Bounds and support candidates

Choose finite entity count, response/journal bytes, refresh period, per-call deadline,
retry duration and rate budget. Respect provider retry guidance without infinite
waiting. The serial baseline globally stalls on unresolved publication; a fair
per-source scheduler would be separate work. Keep lifetime entities within
`maxStreams`: it counts source/epoch/entity tuples, so two sources monitoring N
orders use 2N streams for a fixed epoch, including formerly monitored orders.
Retire resolved envelopes under an explicit recovery/diagnostic retention policy,
while preserving per-stream counters, needed representations/validators and attempt
completion evidence. Never prune unresolved work to make room; a full journal stops
new fetches until resolved history can safely be retired or capacity is addressed.
Fetch errors should not silently
remove old values. Finite monitoring membership and explicit removal semantics are
part of configuration, not automatic eviction.

Run the publisher beside the [protected operator listener](../../../zooglass/docs/protected-deployment.md),
never expose that port, and prevent overlapping worker ownership. Credentials stay
outside payloads and diagnostics. Report last successful observation, pending age,
API failure/rate-limit counts and target publication failures separately.

Candidate support is a bounded polling scheduler, durable observation/publication
journal, typed result classifier and provider-specific fetch/mapping examples.
Reuse the proposed publication client for immutable retries and receipt checks.
A configuration recipe should make absence, unchanged observations, status fields
and source freshness explicit rather than silently choosing them.

The direct user benefit is a maintained view that can show useful data without
waiting for every remote call each time. It does not make independent services
transactionally consistent or eliminate their failures. Compare these helpers with
webhook fetch and database polling needs before selecting an implementation.

## Verification required

Use prepared ZooGlass artifacts and controlled real HTTP endpoints for the adapter
contract, then a selected provider's sandbox where available. Check independent
expected requests, observations, journal identities, receipts and views. Include
unchanged data, conditional responses without cached content, wrong entity/account,
stale source responses, timeout versus absence, rate limits, pagination interruption,
missed list entries, crashes before/after assignment, lost receipt, failed target,
sequence retention limits, journal exhaustion and resolved-history pruning,
source-count capacity, data/status partial visibility and a crash between their
receipts with the remaining status recovered before any new fetch.

Demonstrate that an older shared contribution cannot prove a new request complete,
and that late results are not accepted into another request generation. These are
contract examples, not a claim of an implemented fan-out coordinator. No combined
API integration tests have run for this proposal.
