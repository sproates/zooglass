# Copy public output once

Status: accepted through [PR #222](https://github.com/sproates/zooglass/pull/222),
29 November 2026. This design follows the completed
[output component experiment](https://github.com/sproates/zooglass/blob/7c741d026dc354ce0a9f6b6e1eab44fb4376ab1d/workbench/evidence/output-component-v2-20261128.md).
The synchronous implementation and its [completed cost comparison](../../workbench/docs/projection-cost-20261129.md)
are merged into the integration branch. The component gate passed; this is not
a multicore-scaling or end-to-end service-throughput result.

## What the experiment changed

The parallel output candidate completed correctly but failed its performance gate.
Balanced-history completion regressed by 31.67% with one encoder and 33.89% with
four. One encoder achieved CPU overlap while increasing total work. This does
not show that serial execution is optimal; it shows that moving this work to a
pool, with additional capture and ownership checks, did not help these workloads.

Do not promote that candidate or start its real-service qualification. Preserve
PR #221 and its evidence without merging its runtime changes into this design.
Implementation starts from `integration/multicore-execution`, whose runtime still
uses ordinary inline output. The proposed change removes a specific redundant
copy already present there, rather than tuning the failed pool.

## The proposed change

The current WebSocket path detaches retained contribution envelopes in
`ViewCoordinator.snapshotOf`, then `ViewSnapshot.from` copies their public payloads
again. Both operations run under the coordinator monitor for live updates and
subscription openings. History output additionally constructs a second set of
containers. The first detached envelope is unnecessary if the public response is
created directly while the installed state is protected.

Add a projected snapshot read and an interested projected listener to the
coordinator. Each produces a fresh `ViewSnapshot` directly from the installed row
and status, using the existing defensive `ViewSnapshot.from` conversion without
first calling `snapshotOf`. A temporary retained Snapshot wrapper is strictly
internal to this operation. Only the detached public result may escape.

Keep `ViewSnapshot.from` defensive. Removing its deep copies globally would be
unsafe: callers such as publication explanation projection can wrap installed
state directly. A Snapshot record, an unmodifiable map or a package name is not
proof of exclusive ownership.

The broadcaster consumes this projected result, wraps it in `ViewUpdate` or the
opening snapshot message, and uses the same ObjectMapper and inline frame encoder.
Do not convert it back into retained envelopes or run another public conversion.
Continue encoding one update per resource and sharing its immutable frame across
recipients. No new cache, executor, configuration mode or pending stage is needed.

```mermaid
flowchart LR
    C[ViewCoordinator installed row] -->|under monitor: copy public payloads once| P[Detached ViewSnapshot]
    P -->|live update or opening pair| B[SnapshotBroadcaster]
    B -->|existing Jackson encoding and exact byte size| Q[Existing OutboundQueue]
    Q -->|existing grant check and writer| S[Socket delivery]
    C -->|unchanged defensive raw snapshot| E[Existing embedded listeners]
```

## Ownership and ordering

- Every projected callback receives its own public DTO, with fresh mutable JSON
  trees. It cannot mutate storage, another listener's response or a future read.
  History arrays, payload subtrees, fact subtrees and sequence containers are
  detached as required by their mutability. Audit status and provenance sharing
  against their actual immutable types rather than assuming records are deep immutable.
- Keep one ordered listener registry for raw and projected registrations. Preserve
  interested-predicate evaluation, registration order, notification membership
  snapshotting, cancellation, reentrant callback behaviour and failure isolation.
  Do not introduce separate lists that reorder callbacks by projection type.
- Pin the same installed state image, resource version, status and provenance as
  the current raw notification. Preserve touched-resource order and unchanged-view
  suppression. A reentrant callback must not make a later callback describe a
  newer version than the notification being delivered. Use the supplied `after`
  image, never `storage.current()` or an expiring public read for that callback.
  Preserve existing recursive notification behaviour; do not promise global FIFO
  between outer and reentrant publications.
- The projected read follows the existing snapshot read's expiry behaviour and
  empty/unknown-view distinctions. Subscription admission remains under the same
  coordinator monitor: permission check, snapshot, opening encoding, grant recheck,
  membership and writer admission retain their current ordering.
- The legacy `snapshot`, `installedSnapshot`, raw `listen`, HTTP admission and
  explanation paths retain their current ownership and timing. In particular,
  HTTP currently performs public conversion after its raw snapshot read; moving
  that work under the monitor is outside this slice.
- Keep exact UTF-8 queue accounting, opening-pair atomicity, FIFO/coalescing order,
  1009/1013/1011 handling, access revocation and writer lifecycle unchanged. A
  projection or listener failure after installation cannot reject committed input.

Projection failure needs an explicit delivery route. Today `ViewUpdate.from` runs
inside the broadcaster's conversion/encoding error boundary, which closes affected
recipients. Moving projection upstream must not turn that into a logged but silently
missing update. A projected listener registration includes a resource-keyed failure
callback; the broadcaster applies its existing update-failure cleanup and 1011 close
to affected current recipients. Invoke it only for projection/conversion failures,
not interest-predicate or consumer exceptions, whose existing policy stays intact.
Invoke it under the same notification boundary,
without exposing the retained wrapper or letting a failure escape into commit.
Keep the raw-listener error policy unchanged. For openings, projected read and
encoding must share the broadcaster's admission error boundary: failure removes
the entire viewer session, including existing subscriptions, and emits neither
opening frame. Tests must inject projection failures for both
live output and openings. No retained-state supplier may escape the call.

Public projected APIs expose detached values, never a storage-backed object or a
borrowed-lifetime callback. Prefer cohesive named operations over a public boolean
that changes whether payloads are copied. Reuse the existing conversion semantics;
do not create a second implementation of facts, histories or publication identity.
The runtime already uses public projection for explanations; keep that dependency
explicit in the source map rather than introducing a new layering scheme here.

## Scope and alternatives

| Option | Decision |
| --- | --- |
| Direct detached public projection | First change: removes a known duplicate copy with ordinary ownership. |
| Whole-map staging replacement | Separate design: affects atomic installation, persistence and more strategies. |
| Shared immutable or encoded fragments | Defer: needs a new representation, lifetime and serializer-equivalence proof. |
| Retry the parallel output pool | Stop: it did not qualify; no new measurement is authorised. |
| Entity preparation or partitions | Remain separate candidates; this change does not clear their design gates. |

The affected broadcaster is standalone delivery, including its controlled timeline
adapter. HA uses `OwnedRuntime` with its own leases and fencing; leave that path
unchanged alongside HTTP, raw snapshots and explanations. The affected standalone
path supports multiple view strategies, so it cannot silently limit facts,
freshness or mappings merely to make a copy optimisation easier. If a
case cannot retain its contract through the same projection, stop and resolve the
design before broadening or introducing an undocumented fallback.

## Delivery and acceptance

First deliver the projection and broadcaster integration as one reviewed PR against
the integration branch, with source maps and focused tests. Tests use separately
prepared Java artifacts. Keep main and the unsuccessful experiment branch intact.

Required correctness evidence includes:

- Independent expected public JSON for latest values, multi-source histories,
  facts whose values are arrays, missing fields, provenance, publication sequences,
  empty snapshots and retained positive versions after clearing data.
- A projected callback mutates every reachable mutable value; subsequent reads,
  another projected callback and raw callbacks remain unaffected. An input caller
  mutates its publication after apply; delivered values stay unchanged.
- Mixed raw/projected registration order, interest filtering, cancellation,
  reentrant publications and throwing callbacks. Check captured versions/status,
  not just payload equality.
- Real broadcaster opening and live output, protected access/grant revocation,
  exact multibyte queue boundaries, coalescing, ordering and writer failure. Decode
  and compare output to independent expectations and unchanged baseline behaviour.
- Relevant facts, freshness, configuration and timeline cases. Projection must
  not sample host time or add native work to controlled timeline execution.

Second, review a finite cost comparison before running it. Compare unchanged
inline delivery against projected inline delivery with identical reconciliation,
output, credits and limits; do not compare against the unsuccessful worker arms.
Freeze process count, duration validity, deadlines and independent expectations
before execution. Record allocation, CPU and completed-output elapsed time for
history, latest and hot controls. Retain all results, including regressions.
A code-level copy removal alone is not a measured speedup, and lower allocation
alone is not sufficient for a performance claim.

These are two bounded deliverables: a correctness-reviewed implementation and a
separately accepted cost experiment. Stop for assessment after that result. A
subsequent multicore proposal must identify useful independent work whose cost
exceeds capture, dispatch and ordering overhead. If there is no such evidence,
report that limitation rather than start another worker campaign automatically.
The existing real-service qualification gate remains separate and unchanged.

The [accepted finite cost protocol](projection-cost-comparison.md) specifies the
completed original/projected comparison. No further invocation is authorised.
