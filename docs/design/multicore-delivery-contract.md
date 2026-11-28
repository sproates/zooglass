# Bounded parallel output preparation

Status: accepted contract and component proof, delivered through [PR #220](https://github.com/sproates/zooglass/pull/220), for the
[pipeline strategy](multicore-pipeline-strategy.md), 28 November 2026.
This is a **new opt-in delivery contract**, not a transparent optimisation of the
existing queue. Implementation is reviewed in [PR #221](https://github.com/sproates/zooglass/pull/221) against integration.
The [single component invocation](../../workbench/evidence/output-component-20261128.md)
stopped below its minimum accumulated duration before any worker comparison.
The original protocol below is retained unchanged. The separately accepted
[duration amendment](output-component-duration-amendment.md) completed with
[no qualifying candidate](../../workbench/evidence/output-component-v2-20261128.md).

## The decision

Keep serial state installation and move detached live-response conversion,
JSON encoding and UTF-8 sizing to a bounded pool. Separate a pending preparation
queue from the existing ready-to-send queue. Preserve versions, session order,
subscription generations, receipt semantics and transport access checks.

Accept a visible change in overload behaviour only when this new mode is selected.
The ordinary delivery mode remains unchanged. If that change is unacceptable,
reject this candidate; do not replace it with a complicated speculative accounting
scheme. Fully prepared immutable wire fragments could preserve exact admission
at commit, but would require a separate representation design and are not part
of this proposal.

The reason is concrete. With 100 bytes free, an unencoded frame may need 100 or
101 bytes. With 90 bytes waiting, the next may need 10 or 11. The existing queue
must distinguish exact fit, individually oversized output and overflow. A count
reservation cannot determine those outcomes. Encoding completion order must not
become message order, and coalescing must not hide an earlier required rejection.

## Proposed settings and initial scope

Add `delivery.execution` with two strictly validated forms:

```json
{ "mode": "inline" }
```

```json
{
  "mode": "parallelOutput",
  "workers": 4,
  "maxSessions": 16,
  "pendingMessagesPerSession": 8,
  "maxSnapshotNodes": 32768,
  "maxSnapshotUtf16Units": 262144,
  "maxPreparedBytes": 1048576
}
```

Omitting `execution` means inline. In inline mode reject the other settings.
In parallel mode require every limit explicitly, with no adaptive tuning.
Workers must be 1–32, sessions 1–256, pending messages 2–128, snapshot nodes
1–1,000,000, UTF-16 units 1–16,777,216 and prepared bytes 1–16,777,216.
Validate products with checked arithmetic and reject a configured worst-case
sum of pending prepared-byte capacities above 256 MiB. These are representation
budgets, not a guarantee of total JVM heap use. Also reject checked products of
`maxSessions * pendingMessagesPerSession * maxSnapshotNodes` above 4,194,304,
and the corresponding UTF-16-unit product above 33,554,432. Parallel mode caps
each session's ready-byte allowance at 16 MiB and their configured sum at 256 MiB.
Its configured ready-message sum must not exceed 32,768. Account separately for
at most one socket-owned frame per session, bounded by maxPreparedBytes.
These aggregate limits include retiring quotas; they do not grant a fresh budget
to orphan jobs or executing workers. Configuration authoring, expansion,
offline validation and startup agree on the integration implementation. This
experimental schema is not yet promoted to main or performance-qualified.

Initial profile: standalone memory, static envelope entities, the strategy
restrictions of the original multicore proposal, and no native executor in
controlled timeline execution. Both FIFO and coalescing are included, and protected
viewer access must retain its current transport checks. This setting is independent
of the unimplemented entity-preparation scheduler. Do not accept unsupported
storage/profile combinations or silently fall back to inline.

## Ownership and admission

A session receives a fixed pending quota when it opens. At most `maxSessions`
sessions may own quotas, including retiring sessions whose work has not finished.
A new session without a quota receives 1013; no existing viewer is evicted for it.
The quota covers all subscriptions on that session. It is not borrowed by another
viewer. The server retains the finite admission count independently of sockets.

Under the coordinator monitor, capture the already detached snapshot, recipient
membership generations and access leases. Do not hand a live state image to a
worker. The broadcaster exclusively owns the detached data; another embedded
listener receives its own snapshot as today. Status/provenance must also be
immutable or detached before publication to workers. The first snapshot detach
and status projection stay under the monitor.

Before retaining a capture asynchronously, walk a typed owned representation of its retained snapshot and metadata.
Charge one node unit per unique JSON/container/scalar object and one additional
unit per containment edge, including repeated references to shared null/scalar
objects. Bound string and field-name UTF-16 units and all owned metadata for the
operation. An identity-aware traversal prevents cycles/revisits but must still
charge every containment entry. Do not traverse the session, executor or grant
implementation graph: these are opaque references, bounded by the admitted
session/recipient counts, rather than owned snapshot data. Stop the
walk at the first exceeded limit. Do not treat a shallow map copy as immutable,
or claim that string count is heap byte count. Numeric nodes must also have bounded retained content: reject asynchronous
capture of integers above 4096 bits, or decimal values with precision above 1024
or absolute scale above 1024. Check numeric representation before rendering it
as text. Count metadata strings, map keys and numeric nodes as well as payloads.
Limit the sum of numeric magnitude bits per capture to 16,384 and disallow binary,
POJO or other non-JSON node carriers. Include control/opening metadata in these
same limits. These fixed numeric bounds are additional limits of this opt-in profile.
Limit breaches close affected
sessions with 1013 and retain no new asynchronous capture. The transient original
snapshot allocation is an existing synchronous cost, not an async retention claim.

Reserve one pending position for an update/control reply, two for an opening
acknowledgement and baseline, atomically. Every session operation has increasing
local order and a captured session incarnation. No pending coalescing: even an
update later replaced in the ready queue must pass encoding and admission.
No later reply, baseline or update can bypass an unfinished predecessor.
Encode opening pairs and small controls synchronously with the same bounded
production encoder, then store them as already-ready pending operations. Recheck
the grant after baseline encoding before admitting membership, as today. Their
quota reservation and local order still prevent bypassing earlier pending work.

A shared resource update uses one owned job and one immutable prepared result,
with bounded per-recipient references. Charge its full capture/output allowance
to each recipient quota even where the physical object is shared. This deliberately
overcounts shared data and avoids one slow recipient borrowing another's budget.
Limit the fan-out reference count to the admitted session count. Do not create a
job when no recipient successfully reserves it.

The pending quota includes running jobs and completed results still waiting for
an earlier operation. It is released only on transfer to the ready queue or final
disposal. Cancellation does not release global ownership until the job has actually
stopped and its references are gone. Retiring-session quotas remain charged, so
rapid disconnect/reconnect cannot accumulate abandoned jobs.

## Workers and ordered transfer

Use a fixed CPU pool with a bounded FIFO job queue. Session quotas and the
bounded admitted population cap queued and running work. A shared job is enqueued
once, with bounded recipient references. Workers perform no socket waits. A FIFO
queue with bounded work prevents later submissions from perpetually overtaking
an admitted job; it does not promise equal CPU time or latency across sessions.
The global job capacity must cover the sum of admitted pending quotas, so a
recipient with its reserved capacity cannot encounter an unexpectedly full pool.
Remove queued orphan jobs when all recipients leave; running orphan jobs keep
their quota ownership until they actually exit.

Workers perform production `ViewSnapshot.from`, `ViewUpdate` serialization and
UTF-8 sizing. They do not read coordinator state, change membership, allocate
versions or write to sockets. Use bounded output construction that stops before
retaining more than `maxPreparedBytes` of encoded output; account for any string
representation and temporary conversion structures in the ownership model.
At most `workers` jobs
may have additional conversion/encoder scratch structures: charge each against
one captured node/string/numeric bound and a capped output construction allowance.
Any duplicated converted graph must fit the same per-job representation bounds.
Additionally charge one inline scratch workspace per coordinator for synchronous
controls/openings while all workers are busy, including both completed opening
frames during pair construction. Count simultaneous text/byte representations.
Queued jobs retain their capture only; completed jobs retain their output only.
String conversion and UTF-8 buffers may transiently coexist; bound their sum,
not just the final buffer. No unbounded `StringWriter` followed by a length check. The implementation must
reuse production Jackson configuration and cannot substitute handcrafted JSON.

Completion takes only the session delivery lock, never the coordinator monitor.
Represent worker success, oversize and encoding failure as ordered completion
results. Apply a terminal result only when it reaches that recipient's head.
Recheck session incarnation and operation ownership before attaching any result;
a cancelled recipient or replacement session cannot be closed by an old job.
Then transfer the contiguous successful prefix to the existing
writer queue in reservation order. Opening pairs transfer atomically. Only this
ordered transfer calls the ordinary exact-byte admission and coalescing functions.
A lock-order table must be covered by controlled tests: coordinator may enter
session delivery state; completion may enter writer state; no completion/writer
path waits on the coordinator while holding either lock. Queue wakes and close
requests run outside these locks where callbacks could otherwise re-enter them.

The writer still owns at most one in-flight frame. Grant validity is checked at
actual transport handoff. Captured leases and membership incarnations never get
upgraded to a later subscription. Unsubscribe reserves its reply after earlier
operations; resubscribe creates a new generation. Revoke/discard superseded access
work using the existing grant rules, without relabelling old data as new access.

## Changed and unchanged overload outcomes

| Condition                                                                      | Result in parallelOutput                                                                              |
| ------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------- |
| Pending quota or capture representation limit exhausted                        | Close only affected session(s) with 1013; no change to installed state or source receipt.             |
| No session quota available                                                     | Refuse the new viewer with 1013; existing sessions retain their reservations.                         |
| Encoding exceeds maxPreparedBytes                                              | Close affected session(s) with 1013: pipeline resource limit, not a claim about ready-queue fit.      |
| Completed individual frame or opening pair exceeds maxQueuedBytes              | Existing 1009 rule at ordered transfer.                                                               |
| Completed work fits an empty ready queue but exceeds its remaining count/bytes | Existing 1013 rule at ordered transfer.                                                               |
| Encoding throws unexpectedly                                                   | Close affected sessions with 1011, record a payload-free operational failure and release work safely. |

The existing [delivery contract](client-delivery.md) applies to the ready queue:
exact UTF-8 sizes, two protected opening slots, coalescing removal then tail append,
and one socket-owned frame outside the waiting budget. Pending work adds a separate
bounded retention allowance. The two queues do **not** share one budget. A fast socket can still exhaust its
own pending quota behind expensive conversion, or its ready quota after a burst
of completions. Capacity isolation does not promise that every 1013 identifies a
slow client. Record pending-full, capture-limit, prepared-limit and ready-full as
distinct payload-free diagnostic reasons.

Consequently this mode is not identical under the same writer timing: pending
exhaustion can close a session while its ready queue is empty; 1013 can occur before
encoding reveals an eventual 1009; different readiness times can change coalescing.
Do not advertise unchanged total retained-byte limits or identical overflow timing.
It still guarantees no output overtaking, no post-unsubscribe-generation update
after its acknowledgement, and no weakened access or committed-state semantics.

Pending-quota/capture-limit failures and terminal executor failure are explicit
immediate-close exceptions: earlier pending output may be lost with the connection.
Mark the session retiring atomically before scheduling membership cleanup under
the coordinator; do not invoke that cleanup while holding a delivery lock.
Detach recipient references on retirement. Failure of a shared job affects only
its still-owned operations; other recipients can already have retired independently.

No source publication is rolled back because its output could not be prepared.
Workers never convert an installed publication into a rejection. Pool shutdown
stops admissions, invalidates session incarnations and interrupts owned work.
A bounded shutdown joins workers; failure to stop is an infrastructure failure,
not a successful cleanup. Late callbacks cannot send or revive quotas. Scope
executor failure to this delivery mode; fail closed for its viewers and report it.

## Component proof, frozen before execution

Owner acceptance authorises building the proof. Before running, checkpoint the proof
implementation, prepared artifacts, expected outputs and manifest. Use one finite
invocation, no replacement attempts or workload search. A failed correctness or
resource check stops the invocation. Keep all observations, including failures.

Use a direct JVM harness with the real coordinator, production response conversion
and serializer, plus controlled recipients/writers. No sockets or Node driver in
the timed component path. This isolates CPU opportunity; it cannot qualify service
throughput or claim that the original wire calibration passed.

Fix the three existing authored shapes: balanced history, hot history and balanced
latest. Keep original active/cold counts, payloads, source identities, 512 measured
publications per batch, seed/warm-up definitions, state limits and expected results.
For this component experiment only, use four admitted publication credits across
all arms. Use one harness submitter to call the real coordinator in the fixed authored
publication order, with at most four credits outstanding. Release a credit after its receipt and required prepared output are
recorded by the sink. This deliberately differs from the old hot single-connection
wire schedule. Log that difference and never compare their elapsed times as a gain.

Compare inline, one encoder and four encoders. Each process uses a fresh runtime
per batch: four untimed warm-up batches, then 36 measured batches. Seed and warm-up
publication setup occur outside each measured interval. The interval starts with
submission of measured work and ends at full prepared-output drain. Report these
as repeated bounded batches, not one uninterrupted steady-state run. Reject timing
evidence with less than one second of accumulated measured work per process.
The first failed validity condition ends the invocation as inconclusive.
No adaptive increase in batch count or history depth follows rejection.

Run three repetitions per shape and arm, 27 fresh processes total. For each shape,
rotate arm order: inline/one/four, one/four/inline, four/inline/one. Process deadline
60 seconds; invocation deadline 30 minutes with the final three reserved for
cleanup. At minute 27 cancel all work and begin cleanup. Each process deadline is the
smaller of 60 seconds and the remaining work budget; no new process starts after
that cutoff. Use a fixed 512 MiB heap and the same
prepared artifacts and JVM flags. Use the example pipeline limits above (changing
only workers to 1 or 4), one viewer subscribed to all active entities, FIFO
delivery with 128 ready messages and 1 MiB ready bytes. Drain subscription
openings and all setup output before each measured interval. Require at least four available logical CPUs;
record host contention and actual CPU evidence, not just pool configuration.
No cloud provisioning. Tests never build Java; prepare proof artifacts separately.

Validate every receipt, target, view, status, provenance, sequence and version
against independent authored expectations. Check actual UTF-8 sizes and canonical digests of decoded semantic content,
not raw JSON object key order, which is not a contract and can vary between JVMs.
Raw wire hashes are retained audit identities only. Check
ordered completion, full drain and zero leaks after every batch. Retained results
and verification buffers are capped at 128 MiB per batch and discarded after
validation; do not retain all process payloads. Count simultaneous retained string,
UTF-8 and expected-value representations within that allowance. Reuse immutable
expectations only within the fixed bound and release per-batch output before
creating the next runtime. Exceeding the bound fails the run.
Warm-up and validation outside timing remain mandatory and can fail the run.

Record component elapsed time, per-thread CPU deltas, peak encoder overlap,
coordinator occupancy, queue delays, allocation/GC evidence, pending maxima and
inline fallback count (must be zero). Encoding includes conversion and sizing.
Use controlled negative tests for out-of-order completion and broken ownership;
profiler instrumentation must have declared overhead, never be assumed free.
For useful multicore evidence, read each relevant thread's CPU counter at the
same measured-batch wall boundaries; workers start before and stop after those
boundaries. Accumulate CPU deltas and matching wall durations across the 36
measured intervals in each process, excluding seed, verification and warm-up.
For every balanced four-encoder process, require total encoder CPU above 1.10
times the accumulated measured wall time before claiming useful encoder
parallelism. For every balanced one-encoder process, apply that criterion to the
coordinator plus encoder pair before claiming useful stage overlap. Do not select
an especially favourable interval or include intervening setup. Active-task
counters alone are insufficient. Unsupported CPU clocks or missing boundary
evidence make the relevant claim inconclusive. A shared Mac does not establish
CPU isolation or physical-core qualification.

A component candidate warrants real-service qualification only if all correctness
and bound checks pass, it improves balanced completion in all three paired
repetitions, median reduction is at least 20%, and median regression in cheap/hot
controls is at most 10%. A four-encoder recommendation additionally requires at
least 10% median improvement over one encoder with directional agreement in all
three balanced pairs and evidence of overlapping useful encoder CPU work.
Otherwise select one encoder if it qualifies, or report no qualifying candidate.
Each process contributes one elapsed observation: the sum of its 36 measured
intervals. Report the median of three paired process percentage reductions and
all individual pair results. The 36 batches are not independent repetitions.
Do not select whichever repetition happens to look best.

These are component decision criteria, not a replacement for the retained real-
service 20% gate. Full service qualification still needs a separately frozen
protocol, independent clients with demonstrated capacity, equal resource budgets,
one-core controls and complete delivered output. Do not infer an end-to-end gain
by subtracting calibration timings or extrapolating component CPU fractions.

## Required correctness cases and delivery boundary

Before the measured invocation, controlled tests must cover:

- Reversed encoder completions across entities and subscriptions; protected opening
  pairs; unsubscribe/resubscribe; no stale generation delivery; exact multibyte
  ready-queue fits, oversized pairs, 1009/1013 distinctions and coalescing order.
- Pending quota and capture/output limits, fair dispatch with one held viewer,
  admission at maxSessions, repeated session churn, shared jobs and cancellation
  of one recipient without cancelling work still owned by another.
- Mutation attempts against captured input, old-version snapshots while later
  commits proceed, access revocation during encoding and immediately before send.
- Encoder failure, executor rejection, shutdown at each ownership transition,
  ignored interruption, late completion, duplicate completion and no retained work
  after successful cleanup. A hanging encoder must not make a false cleanup pass.

Deliver the bounded implementation and controls on integration only after explicit
acceptance of this changed contract and proof protocol. Review the exact revision
before execution. A failing design, test or measurement stops this candidate for
assessment. No automatic entity refactor, resource expansion or main promotion.
