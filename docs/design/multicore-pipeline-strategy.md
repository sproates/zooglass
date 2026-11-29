# Using cores across the publication pipeline

Status: accepted experiment design from [PR #220](https://github.com/sproates/zooglass/pull/220), revising the [multicore strategy](multicore-execution.md),
28 November 2026. The objective remains more useful throughput from one runtime,
one endpoint and one configuration. This proposal prioritises parallel live-frame
encoding before concurrent entity preparation. No performance gain is established.

The two completed diagnostics remain inconclusive. Their results and thresholds
are unchanged. They tested a particular workload and measurement method, not
whether the architecture can benefit from more cores. The next investigation
must distinguish the work done by the runtime from transport and driver costs,
then verify any improvement through the real service.

The [detailed contract and proof protocol](multicore-delivery-contract.md) resolves
one important trade-off: an opt-in pending preparation stage has separate bounds
and therefore changes overload timing. It preserves ordering and access guarantees,
but does not claim identical queue admission to inline execution. Its accepted
contract change superseded the identical-admission objective below for that opt-in
experiment. [PR #221](https://github.com/sproates/zooglass/pull/221) completed the
component experiment correctly but neither worker arm qualified. The
[retained results](https://github.com/sproates/zooglass/blob/7c741d026dc354ce0a9f6b6e1eab44fb4376ab1d/workbench/evidence/output-component-v2-20261128.md)
show regressions in every workload. The implementation remains unmerged; stop
this candidate before real-service qualification. The subsequent
[direct detached public projection](detached-output-projection.md) passed its
[inline cost comparison](../../workbench/docs/projection-cost-20261129.md).
Further parallelism work on this output path is stopped. Historical priorities
below record the experiment, not authority to repeat it.

## What is serial today

The code establishes ownership and call paths, not their measured CPU shares:

| Stage                                                        | Current execution                                    | Opportunity                                                                                   |
| ------------------------------------------------------------ | ---------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| Source parsing                                               | Before `ViewCoordinator.apply`, on source handlers   | Already outside the coordinator monitor; multiple connections can overlap.                    |
| Validation, stream retention and strategy evaluation         | Under the coordinator monitor                        | Entity-local preparation may eventually overlap, subject to shared admission and ordering.    |
| Stream/view map staging and installation                     | Under the coordinator monitor                        | Whole-map copies are avoidable work to investigate; adding workers does not remove that cost. |
| Snapshot status and data copying                             | Under the coordinator monitor                        | A future owned state capture could move some work, but requires a new immutability proof.     |
| Public live-value conversion, JSON encoding and UTF-8 sizing | Synchronous listener callback under the same monitor | Existing detached snapshots offer a narrower boundary for CPU parallelism.                    |
| Socket writes                                                | Separate writer tasks                                | Already asynchronous; moving writes is not a new optimisation.                                |
| Source receipt encoding and sending                          | After `apply` returns                                | Already outside the monitor.                                                                  |

Relevant code: [coordinator](../../zooglass/src/main/java/io/zooglass/runtime/ViewCoordinator.java),
[view staging](../../zooglass/src/main/java/io/zooglass/runtime/ViewTransitions.java),
[ingress](../../zooglass/src/main/java/io/zooglass/runtime/EventIngress.java),
[broadcaster](../../zooglass/src/main/java/io/zooglass/delivery/SnapshotBroadcaster.java),
[public snapshot conversion](../../zooglass/src/main/java/io/zooglass/api/ViewSnapshot.java)
and [socket driver](../../zooglass/src/main/java/io/zooglass/delivery/SocketDeliveryDriver.java).
The original balanced-history batch emitted 7.07 MB of live updates. That makes
encoding a concrete candidate, but output volume alone doesn't establish a CPU
bottleneck. ZooGlass already uses multiple threads; the question is how much useful
CPU work can overlap without weakening its contracts.

## Strategy comparison

| Candidate                                            | Value                                                                             | Main constraint                                                                        | Priority                                                                  |
| ---------------------------------------------------- | --------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------- | ------------------------------------------------------------------------- |
| Ordered commit followed by bounded parallel encoding | Overlap reconciliation with encoding, and encode different snapshots concurrently | Delivery order, exact queue budgets, snapshot ownership and access revocation          | First candidate                                                           |
| Entity preparation followed by ordered commit        | Parallelise independent reconciliation work                                       | Shared limits, mutable inputs, whole-map copies, stale state and head-of-line blocking | Retain as second candidate if preparation is material                     |
| More efficient state updates                         | Reduce work proportional to unrelated resident state                              | Preserve snapshot isolation, atomic install and storage interfaces                     | Diagnose alongside preparation; do not assume an unmeasured rewrite helps |
| Independent entity partitions behind one endpoint    | Potentially remove the global commit bottleneck                                   | Changes global versions, cross-entity operations and aggregate limits                  | Separate architecture decision, not a transparent implementation detail   |
| More source/socket threads                           | Feed independent work and avoid blocked transport                                 | Threads alone do not shorten the coordinator's critical section                        | Supporting mechanism, not the strategy                                    |

Keep the total order where it defines visible state. Move work which only formats
an already committed result outside that order's critical section. If this proves
useful, the same pipeline can later accept concurrently prepared entity deltas.
Do not introduce both changes in the first implementation: their benefits and
failure modes must remain separately attributable.

## First candidate: ordered capture, parallel encoding, ordered handoff

The coordinator continues to validate, reconcile and install state serially.
During the existing listener callback, the broadcaster captures the detached
snapshot, intended recipients, subscription generations and access leases, and
reserves a bounded delivery operation. It then returns without encoding JSON.
A bounded CPU executor converts the detached snapshot into public values,
publication sequences and provenance, encodes JSON and computes its exact UTF-8
size. This includes `ViewSnapshot.from`, not just Jackson encoding: the conversion
walks histories and copies payloads again. It processes each resource update once,
sharing the resulting
frame between recipients. Each session releases completed operations in its
reserved order to its existing single writer. An early slow encoding must not
allow a later update or protocol reply to overtake it.

```mermaid
flowchart LR
    A[Source handlers] -->|decoded publications| B[Ordered coordinator]
    B -->|committed detached snapshot| C[Bounded capture and order reservation]
    C -->|owned encoding jobs| D[Parallel JSON encoders]
    D -->|completed frames| E[Per-session ordered handoff]
    E -->|FIFO or configured coalescing| F[Existing socket writers]
```

This starts from the already detached snapshot. Do not pass a live `StateImage`
or mutable JSON owned by a caller to an encoder. Ordinary embedded listeners and
HTTP snapshot behaviour remain synchronous. The broadcaster's snapshot must be
exclusively owned or demonstrably immutable; a read-only map does not make its
JSON values immutable. No shared mutable frame builder is permitted.

The first profile is opt-in standalone memory with static envelope-entity views,
using the original multicore profile's strategy restrictions. It does not extend
HA, persistence, facts, freshness, mappings or dynamic configuration. Source
handling remains synchronous per connection; the proof fixture fixes its
connection count. This does not claim an existing runtime-wide connection bound.
The pipeline must bound its own admitted work. Serial remains the
default and the semantic reference. Configuration belongs to standalone delivery,
separate from the still-gated `multicore-static-v1` entity scheduler. Its exact
setting names and startup validation are part of the next design slice. Existing deterministic timeline execution
remains controlled; it must not acquire a native executor implicitly.

### Contracts to resolve before production code

The following are design obligations, not details to discover after adding a pool:

- **Session order:** reserve openings, updates, errors and unsubscribe responses
  in the same session sequence. Subscription acknowledgement and baseline remain
  an indivisible opening operation. Pin the snapshot to its committed version;
  an encoder must never reread a newer runtime state.
- **Membership and access:** capture the exact recipient generation and grant
  lease at reservation. An unsubscribe/resubscribe or grant replacement must not
  make an old completion eligible for the new membership. Preserve existing
  grant checks at transport handoff and revocation behaviour.
- **Queue semantics:** preserve the configured FIFO/coalescing policy and the
  distinction between protected replies and replaceable updates. Encoding finish
  order must not determine coalescing or overwrite a newer pending update.
- **Count and byte limits:** pending snapshots, running encoders, completed frames
  awaiting an earlier result, fan-out references and socket-owned frames all need
  explicit bounds. The existing queue charges exact encoded bytes; delaying that
  knowledge cannot create an unbounded staging queue. Freeze a reservation and
  reconciliation algorithm, including oversized output and saturation behaviour.
  Under controlled writer turns, preserve the [delivery contract](client-delivery.md):
  a single frame or indivisible opening batch exceeding the byte limit closes
  with 1009; overflow of the available waiting budget closes with 1013. Opening
  acknowledgement and baseline occupy two protected slots, admitted together.
  One socket-owned frame is outside the waiting budget. Coalescing removes the
  previous waiting update and appends its replacement after intervening keys.
  Staging and writer queues cannot each reset the same allowance. Cover exact,
  below-limit and over-limit sizes. If unknown-size reservations cannot preserve
  these outcomes, stop this candidate or seek a separate contract-change decision;
  conservative early closure is not silently equivalent.
- **No coordinator waits:** neither an encoder nor its completion can require the
  coordinator to wait for pool capacity or a socket. Saturation must have a
  bounded documented outcome. A slow viewer must not retain unlimited snapshots
  or stop other sessions making progress. Freeze global staging saturation and
  fair per-session reservation rules; do not close an unrelated healthy recipient
  merely because its callback was the next one to encounter a shared full pool.
- **Failure and shutdown:** an encoding failure after commit cannot become an
  uncommitted publication. Define affected-session closure, reservation release,
  cancellation and worker joins. Late completions must not send to a retired
  session or mutate a closed runtime. Failure of the executor must be observable.

If these contracts cannot be kept simple and bounded, reject this candidate
before production changes. Merely submitting the current callback to an executor
would not satisfy them.

## Evidence that answers the right question

Separate architectural evidence from customer-facing performance evidence.
The earlier 2× full-wire calibration remains a condition of its own completed
protocol. An internal CPU experiment can answer a different question without
pretending that the old condition passed. It cannot establish service throughput.

Compare three implementations of the same work: the current synchronous encoder,
a pipeline with one encoder, and the same pipeline with several encoders. This
separates commit/encoding overlap from scaling within the encoding stage. Keep
JSON content, recipient sharing, delivery semantics, source concurrency and
correctness checks identical. Count completed verified output, not just committed
publications: returning receipts earlier while output accumulates is not a gain.

Use the real coordinator, strategy modules and serializer. A controlled sink may
isolate CPU work but must be labelled as such. Start the next protocol from the existing balanced-history authored event set
and one direct JVM component experiment, without sockets or a Node oracle. Keep
one fixed four-publication in-flight window across all arms, use a controlled sink,
and compare output contents, sizes and digests after full drain. Verification may
be outside timing but must reject every invalid run. Freeze warm-ups/repetitions
before running. Predeclare cheap latest-update and hot-entity controls; do not
search shapes for a winner. A hot entity cannot use concurrent entity preparation,
but output from successive commits can overlap. The old hot fixture's receipt-plus-
viewer credit on one source connection itself limits that overlap. No extra views, artificial
CPU loops, omitted status fields or reduced validation to favour the proposal.
Describe entity counts, history depths, resident state and output bytes plainly.

Measure coordinator occupancy, encoding CPU and elapsed time, queue delay,
allocation/GC and peak retained work, alongside completion throughput and latency.
Use sufficiently long, bounded steady measurement windows and a frozen warm-up;
sub-100 ms batches cannot support strong conclusions about sustained throughput.
Record JVM, CPU availability and host contention. Do not confuse waiting time or
sample counts with CPU time. Vary available cores as well as worker count for a
scaling claim, rather than treating a configured pool size as proof of core use.

Before execution, freeze the fixture, artifacts, controls, number of repetitions,
time and memory budgets, failure criteria and interpretation. Those details
belong to the next reviewed protocol, not a succession of adaptive retries.
Tests consume prepared Java artifacts and never trigger builds. Prototype classes
and artifacts, if needed, are prepared separately before the frozen invocation. No cloud resource
or spend is implied. A local exploratory result is not isolated-core qualification.

Retain the original goal of at least 20% lower end-to-end completion time on the
representative workload to justify a production performance change, not merely before making claims. The earlier proposed
10% four-worker versus one-worker requirement applies to a claim of scaling
within the worker stage. A one-encoder pipeline can exploit an additional core
through stage overlap; report that separately, not as four-worker scaling.
Retain the 10% median regression cap on cheap/hot controls and directional
improvement in all three paired representative repetitions. A one-encoder mode
may qualify on its own; four encoders are not selected in advance.
A final service comparison must include the actual ingress, live delivery and
independent validating clients, with demonstrated client capacity and drain.

## Bounded delivery and decisions

1. **Resolve the delivery contract.** Specify ownership, ordering, queue accounting,
   configuration and controlled scheduling seams. Produce a reviewable protocol
   for comparing synchronous, one-encoder and multi-encoder execution. This is
   the next design slice; it runs no benchmark and changes no production behaviour.
2. **Build one bounded proof if that design is accepted.** Reuse production
   reconciliation and encoding. Demonstrate deterministic adverse completion
   orders, budget boundaries, revocation, encoder failure and cleanup before
   collecting the frozen CPU evidence. Keep it on integration and preserve a
   synchronous reference. If safe ownership/bounds or useful overlap fail, stop
   this candidate and report why; do not tune until a threshold passes.
3. **Qualify the useful strategy through the service.** Only after the proof
   supports it, compare completed output and latency at equal core/resource
   budgets, including a one-core control. Document cheap-workload regressions,
   memory costs and supported profiles. Review the full diff before any promotion.

An unhelpful encoding result redirects architecture review to the identified
cost, such as state copying or preparation. It does not automatically authorise
another experiment, independent partitions or a wider rewrite. The aim is useful
performance with understandable ownership, not maximum CPU utilisation for its
own sake. Some small or dependency-bound workloads will still favour serial work.

The first design slice is now drafted in the linked contract. Acceptance of this
strategy alone does not accept the new overload policy; explicit acceptance of
that contract and its finite proof protocol is required before implementation. The original
entity-preparation implementation remains gated; this proposal neither certifies
it nor silently starts it. Implementation/proof execution, slice merges and final
promotion retain their explicit decisions. Main stays stable throughout.
