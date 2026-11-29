# Multicore execution within one runtime

Status: accepted design, 28 November 2026, delivered in [PR #217](https://github.com/sproates/zooglass/pull/217).
The first [feasibility diagnostic](../../workbench/docs/multicore-feasibility.md)
completed its six local attempts with an [inconclusive result](../../workbench/docs/multicore-feasibility-20261128.md).
The concurrency refactor remains gated. No multicore execution capability or scaling result is delivered.

The subsequent [pipeline experiment](multicore-pipeline-strategy.md) found no
qualifying parallel-output candidate. Its worker implementation remains unmerged,
and that output-path investigation is closed. A separate [direct projection change](detached-output-projection.md)
passed its [inline component comparison](../../workbench/docs/projection-cost-20261129.md)
and is retained without a concurrency claim. The entity-preparation design below
remains unimplemented and gated; neither result authorises its implementation or
another performance campaign.

## Outcome

A busy ZooGlass workload should use several CPU cores to process more independent
entities, through one service endpoint and one runtime configuration. Applications
shouldn't have to divide vehicles or orders between separate ZooGlass instances.
Ordering, reconciliation, retries and atomic publication must remain understandable.

The proposed approach prepares changes for different entities concurrently, then
commits them in admission order. It retains a serial commit boundary. Eight cores
will not imply eight times the throughput, and a single busy entity remains serial.

The first delivery is deliberately narrower than the goal: an opt-in standalone
memory profile with static views and envelope entity identifiers. Full Fleet,
Order and Sports configurations, persistence and HA are subsequent decisions.
The first result must demonstrate useful parallelism for one view with many
entities and concurrent source connections, without manufacturing extra views to
create work.

## What the current implementation tells us

[`ViewCoordinator`](../../zooglass/src/main/java/io/zooglass/runtime/ViewCoordinator.java)
serialises admission, staging, installation and snapshot reads. One publication
can affect several views; it receives one global version and one retained receipt.
[`ViewTransitions`](../../zooglass/src/main/java/io/zooglass/runtime/ViewTransitions.java)
stages a whole view map. It also updates status for bindings whose value fields
don't match the publication. Stream observation and retention-floor changes matter
even when progress is untracked.

The [measured baseline](../../workbench/docs/performance-baseline-20261125.md)
qualified 100 publications/s, with one source and one view. The memory service
used about 6.4% of one vCPU. That is not evidence of a CPU bottleneck or a capacity
ceiling. The [coverage report](../../workbench/docs/performance-coverage-20261128.md)
also records generator limitations. Measurement must precede a concurrency rewrite.

| Approach                                                 | Decision                                                                     |
| -------------------------------------------------------- | ---------------------------------------------------------------------------- |
| Separate processes for independent workloads             | Already possible; doesn't accelerate one logical runtime.                    |
| Evaluate several views for one event concurrently        | Possible narrower optimisation, but of little use to a single-view workload. |
| Prepare different entities concurrently; commit in order | Proposed first approach. Preserves one version and retry namespace.          |
| Independently commit partitions                          | Defer. Changes global ordering, limits and multi-view publication semantics. |

## First profile and configuration

Proposed profile name: `multicore-static-v1`. Serial execution remains the default.
An explicit execution setting selects the profile, worker count and total admitted
publication limit. Configuration authoring, offline validation and startup must
agree; the exact JSON contract is a prerequisite of the implementation slice.

Admit standalone memory storage, fixed sources/epochs and static views with
envelope entity mapping, arrival/latest/history updates, source priority,
`publishPartial`, unspecified freshness and untracked progress. Several sources
may contribute to the same entity. Preserve the runtime-wide stream cap, per-stream identity window and
per-candidate history limit. Shared settings do not make these budgets pooled.

Reject unsupported combinations at startup, rather than silently selecting serial
execution: lookup mappings, required-contribution exposure, facts, tracked progress,
freshness, dynamic view registration, SQLite and PostgreSQL HA. Unsupported control
operations must also fail without changing state. No new implementation of the
update or selection strategies is permitted; both execution modes use the same
production strategy modules.

This is not complete Order or Fleet support. Required contributions introduce a
global pending-view capacity check, and mappings can make apparently different
source entities refer to the same view entity. Those need an explicit extension.
The existing serial runtime continues to support its existing configurations.

## Admission, preparation and commit

1. **Admission owns order.** Assign each accepted-to-execute operation an internal
   increasing ticket. This is not a publication version or an acknowledgement.
   Preserve source connection message order. Concurrent connections have the
   order chosen at this boundary; network arrival doesn't establish a global order.
2. **Entity ownership spans sources and views.** The isolation key is the envelope
   entity ID within this runtime. Only one unpublished operation for that entity
   may prepare at once. Its successor starts from committed state after the first
   settles, including rejection. Worker assignment is an implementation detail.
3. **Capture an entity-local input.** Include its stream rows across configured
   sources/epochs, all relevant view rows and immutable configuration. Process
   every resolvable binding, including status-only changes on unmatched types.
   JSON nodes are mutable: shallow immutable maps alone are insufficient. Prove
   read-only ownership or copy mutable inputs before handing them to workers.
4. **Workers return deltas.** Prepare stream/view changes, target outcomes, hidden
   candidate changes and rejection evidence. Never return a replacement global
   `StateImage`. Workers cannot install state, allocate visible versions, send
   receipts, notify listeners, read clocks or perform storage/network operations.
5. **Commit consumes tickets in order.** Recheck runtime-wide admission limits
   against the current committed image, preserving existing error precedence.
   Merge entity deltas onto that image. Allocate a global version only where the
   serial path would; stamp changed visible rows and the retained receipt.
   Preserve old public versions on hidden-only changes. Install once before
   notifying listeners or acknowledging the publication.
6. **Complete the entity's operation.** Release its next queued ticket only after
   the preceding operation settles. A duplicate returns its original receipt
   version and targets. A rejection uses the then-current runtime version and
   cannot partially install stream state or view changes.

Global `maxStreams` can reject an otherwise valid prepared operation for a new
stream. Existing streams must still receive their normal duplicate, identity,
retention or history outcomes when the runtime is full. Preserve earlier source,
epoch and unsupported-fact checks. Preparation cannot decide that the entire runtime is
unchanged merely because this entity is unchanged. Conversely, rejecting every
delta whose captured global version differs would discard useful parallel work.

The implementation must separate pure preparation from finalisation explicitly.
Use a named immutable delta type, one bounded scheduler and one commit owner.
Do not spread parallel-mode checks throughout strategy implementations. Preparation and caller waits must release the coordinator monitor. No worker
may wait for another entity, its commit turn or a predecessor ticket. Dispatch
only ready entities; reserve result capacity at admission so completion cannot
deadlock on a full queue. The commit owner releases contiguous completed tickets,
then makes their same-entity successors eligible.

## Reads, failures and resource limits

Snapshots and subscription baselines read the currently installed image. They may
precede an overlapping publication that is still preparing, but never expose a
partial publication. Listener registration plus baseline capture remains atomic
relative to installation and update enqueueing under the existing coordinator
monitor, also used by `SnapshotBroadcaster`;
existing FIFO/coalescing delivery contracts remain unchanged. Access checks and
network writes retain their current boundaries. A worker completion never writes
directly to a client. Existing synchronous source handling is retained: parallelism
initially requires multiple source connections with independent entities. One
source connection alone cannot fill several workers. Use identical connection
counts in serial and parallel comparisons; asynchronous single-connection ingress
is a separate extension, not an implied benefit of this profile.

Explained publications are explicitly unsupported on the first multicore profile
and rejected before mutation. Existing explained and ordinary timeline execution
stay serial. Serial execution is an oracle for semantic results, not evidence
that host thread scheduling is deterministic. Controlled scheduler tests separately
exercise completion orders. No legacy mutation entry point may bypass ticket
ownership on a multicore-enabled runtime.

Bound workers, admitted tickets, per-entity queues and completed-but-uncommitted
results. The total admission limit includes running, queued and completed work;
reserve result capacity when accepting a ticket. This is a work-count bound, not
by itself a process-memory bound: embedded callers, decoded payloads, copied
histories and output deltas need separate accounting. Before implementation,
freeze the explicit input-size limit for all entry points, overflow validation,
and the maximum retained-work estimate for the qualified fixtures.

When no admission slot is available, refuse before creating a ticket with an
explicit retryable overload outcome and no state change. Do not keep a second
unbounded producer queue. An admitted operation is never silently dropped or
relabelled as pre-admission overload. A retry of refused work uses the same
identity; normal duplicate handling resolves earlier ambiguous attempts. The
exact API/wire outcome and retry guidance are reviewed before implementation.

Slow early tickets can hold up later commits. This head-of-line blocking is the
cost of preserving global order. Queue depth and wait time should make it visible.
Expected semantic rejection settles a ticket normally. Unexpected worker failure
must fail the runtime closed, stop admission and prevent later commits; it must
not become a successful receipt or a synthetic semantic rejection. Fail health
and refuse new reads, subscriptions and mutations until that runtime is closed;
do not serve a misleadingly healthy prefix. Connection
loss does not cancel an admitted publication: its retry must remain meaningful.
Shutdown stops admission, drains within a bound, then fails outstanding requests.
An installed publication whose acknowledgement was lost is unknown to its caller;
never report it as definitely uncommitted. Prevent further commits after fail-stop
and classify any unsettled suffix without inventing success. Stop/join workers and prove no late mutation or
thread leak. A wall-time watchdog is an infrastructure failure, not a semantic
outcome. No persisted recovery guarantee is claimed for memory execution.

## Finite measurement and decision gates

**Gate 1: find useful work before changing the runtime.** Use prepared artifacts
and fixed, reproducible inputs. Freeze three shapes: a representative balanced
many-entity history workload with one view; the same publication count concentrated
on one hot entity; and cheap latest-only updates across many entities. Choose
finite history limits and batch lengths that fit even the hot entity, including
preseed and warm-up, and reset state between attempts. Record the different history
depths honestly; shapes are separate controls, not throughput-equivalent work. Record evaluation, whole-image copying, serialisation, commit,
delivery and generator costs. Keep cold untouched resident entities constant: whole
map-copy cost depends on them as well as active entities. Keep input size, entity count, history length,
in-flight limits and expected results in the fixture manifest.

Limit discovery to three shapes and two attempts each. Capture CPU profiles and
elapsed time. If entity evaluation is too small, report the actual bottleneck and
stop for a revised decision. Do not expand this into a general capacity campaign
or optimise SQLite. Gate 1 must publish a conservative speedup estimate including
serial work, map copies, delivery, generator limits and hot-entity skew. Proceed
only if it supports at least 20% lower balanced-batch completion time (1.25 times
the throughput); inconclusive profiling or generator headroom is a no-go. Freeze
exact inputs, seeds, connections, work counts and budgets before the next slice.

**Gate 2: prove correctness and useful gain.** Compare the original serial
baseline, the new scheduler with one worker, and four workers. Use identical fixed
work, service heap/CPU allocation, connections, per-stream order and in-flight
limits. Add a two-worker arm only for the balanced shape. Three repetitions across
the three main shapes give 27 attempts, plus three two-worker attempts: 30 total.
Pin the original serial revision; do not substitute the historical 100/s result.
Warm up outside the timer, then time the same fixed batch in each arm. Interleave
arms, reset state and record versions, artifact hashes, JVM flags,
hardware, CPU affinity and generator placement. Cap an attempt at two minutes;
timeouts are inconclusive failures, not completed samples. Use a resumable runner with persisted per-attempt status. Cloud provisioning/spending requires separate authorisation.

Keep generators off service cores and demonstrate their headroom with a source/
viewer calibration and observed dispatch delays. If hardware isolation or generator
headroom cannot be demonstrated, label the result unqualified. Measure service
CPU overlap as well as elapsed completion time. More busy threads alone is not
success. Complete all receipts and expected viewer observations, with correct
snapshots, before ending a timed batch. Closed-loop batch completion establishes
comparative batch throughput, not sustainable open-loop arrival capacity.

Proposed acceptance threshold: at least 20% lower median completion time for the
balanced representative workload with four workers, improvement in all three
paired repetitions. Also require at least 10% lower median completion time with
four workers than one worker on the same candidate artifact, improving in all
three pairs, so a serial refactor alone cannot pass. Allow no more than 10% median
regression for the cheap/hot controls against the original serial runtime. Publish p99 receipt/delivery latency, peak memory,
backlog and correctness for every arm. These are engineering acceptance targets,
not predicted results. Fix fixture sizes and latency/memory budgets in the Gate 1
manifest before comparing candidates; don't tune them after seeing the results.
If gains require artificial CPU work or duplicated views, fail the gate.

## Correctness qualification

Compare serial and parallel execution under the same explicit admission order.
Use independent expected receipts, versions and snapshots as well as differential
checks; a shared bug in the two paths must not define the expected answer.

- Force reversed completions and overlapping preparation across distinct entities;
  prove their deltas both survive. A deliberate stale-whole-image mutant must fail.
- Interleave sources for one entity, repeated identities, conflicting retries,
  retention changes and source-priority hidden updates. Prove one entity never
  prepares against uncommitted state and original duplicate receipts survive.
- Cover status-only changes for unmatched publication types and multi-view atomic
  installation. Preserve target and notification order, including rejection paths.
- Race two new streams for the last global slot: the earlier admitted valid one
  succeeds, the other receives `streamLimit` with no partial changes. At full
  capacity, existing streams still produce their normal duplicate, conflict,
  retention and history outcomes. Verify source/epoch/fact rejection precedence.
- Interleave snapshot/subscription reads with tickets; exercise
  reconnect, protected access and FIFO/coalescing delivery through real sockets.
- Saturate bounded admission, pause an early ticket, interrupt a worker and close
  the runtime. Check deterministic test barriers, resource bounds, refused work,
  ambiguous disconnect retries and clean teardown. No sleep-based race assertions.
- Reject every excluded configuration family and control operation. Re-run the
  affected serial and timeline contracts to prove default behaviour is unchanged.

The qualification manifest fixes cases and repetitions before execution. Reuse
prepared service/host JARs; test entry points must never trigger builds. Thread
fault hooks belong in test infrastructure, not the service artifact.

## Delivery and stopping point

| Slice                   | Deliverable and exit                                                                                                                                                       |
| ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1. Feasibility          | Six bounded profiling attempts, pinned fixtures, generator check and Gate 1 decision. Stop if parallel entity work isn't the justified next change.                        |
| 2. Preparation boundary | Pure entity delta/finalisation separation under serial execution. Independent contract tests and unchanged existing behaviour. No concurrency advertised.                  |
| 3. Bounded execution    | Opt-in scheduler, configuration admission, service ordering, atomic reads and lifecycle, with controlled concurrency tests.                                                |
| 4. Qualification        | Fixed semantic checks and the 30-attempt comparison; retained evidence, user guide, limitations, configuration examples and updated source maps. Gate 2 decides promotion. |

Propose one integration branch, `integration/multicore-execution`, with four reviewed
slice PRs and one final promotion PR. The feasibility result is a genuine stop/go
point; integration does not imply promotion. Main retains its current stable
behaviour until the complete qualified capability is accepted. Review and merge
authorisation are required at the usual boundaries. No branch is created by this
design document.

After this programme, stop and assess. SQLite, HA, mapped entities, required
contributions, facts and time-dependent strategies need their own dependency and
recovery analysis. Retaining one ordered commit point makes later persistence
integration plausible, but does not prove its performance or correctness. An
eight-core result needs measurement on eight service cores; four-core evidence
must not be presented as that result.
