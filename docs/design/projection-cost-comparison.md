# Cost of direct public projection

Status: accepted through [PR #224](https://github.com/sproates/zooglass/pull/224),
29 November 2026. This is the finite cost decision following
[direct detached projection](detached-output-projection.md). Accept the protocol
before building and running its measured invocation. No performance gain is
established by the copy-count correctness test.

## Compare the same work

Compare the original integration runtime at `a9a1a9c` with the reviewed projected
runtime at `ee7cc87`. Both use ordinary inline delivery. Use exact full commit IDs
and artifact hashes in the frozen manifest; neither arm uses PR #221's parallel
output implementation. A later squash-merge commit is equivalent only after a
complete tree comparison, recorded before preparation.

Use one identical external harness JAR for both arms, compiled against their
common APIs. Load each separately prepared production runtime classifier on its
own process classpath with the same dependency JARs, JVM and flags. Runtime bytes
are the only arm difference. Check every classpath artifact hash before launch;
reject duplicate runtime classes, conflicting dependencies or a stale classifier.
The harness does not ship in the service JAR or add instrumentation hooks to it.

Reuse the authored inline fixture, independent expected values and controlled
sink from the previous experiment where applicable. Remove worker configuration,
pending-stage metrics and parallelism qualification. The actual coordinator,
standalone broadcaster, Jackson configuration and output queue still execute.
Terminal verification uses the common raw snapshot plus `ViewSnapshot.from`,
outside timing, rather than the changed package-private `ViewUpdate.from` API.
The harness must not implement reconciliation or simulate an expected response.

## Fixed schedule and limits

Use 18 fresh JVM processes: three shapes, two runtime arms and three paired
repetitions. For balanced-history and balanced-latest, use original/projected,
projected/original, original/projected order. Hot-history reverses that order.
The full shape order is balanced-history, hot-history, balanced-latest. Within
each shape execute the three pairs in the order above, two processes per pair.
Three pairs cannot balance starting order perfectly; record that limitation.
Compare pairs only within one shape. Never pool elapsed totals across shapes.

| Shape | Measured batches per process | Publications per batch |
| --- | ---: | ---: |
| Balanced history | 128 | 512 |
| Hot history | 128 | 512 |
| Balanced latest | 256 | 512 |

Each process has four warm-up batches followed by its fixed measured batches.
Every warm-up and measured batch uses a fresh runtime. Preserve
16 active entities for balanced shapes, one for hot, 84 cold entities, 256-byte
payloads, 32 seeded contributions per active entity and 32 warm-up publications,
source identities, authored order, four unsettled credits, state limits and
independent expectations. One viewer subscribes to every active entity; use
FIFO, 128 ready messages and a 1 MiB ready-byte limit. No queue/profile changes.

The latest-value count is fixed higher because previous inline observations took
only about 1.30 seconds at 128 batches. A substantial gain could otherwise fall
below the one-second validity floor. Those observations size this protocol only;
none becomes a comparator or expected result. Both arms and all repetitions use
the same fixed count for their shape. Do not change counts after any new result.

Use a fixed 512 MiB heap, 60-second process deadline and 30-minute invocation
ceiling, with new work stopped at minute 27 and the remainder reserved for cleanup.
The process deadline is the smaller of 60 seconds and remaining work budget.
Require at least four logical CPUs; record power and host contention. A shared Mac
is not an isolated CPU qualification. No cloud provisioning or JVM rebuild in tests.

Maximum measured work is 3,072 batches and 1,572,864 publications per arm-combined
invocation. Bound verification retention to 128 MiB per batch and discard captured
payloads before the next runtime. Cap each process report at 4 MiB, its combined stdout/stderr at 4 MiB, each slot
input at 1 MiB and the campaign manifest/assessment at 1 MiB each. Reject excess
rather than silently truncate required evidence. Preserve the hardened interruption, termination and reap logic.
Tests and the campaign never build Java; artifact preparation is a separate step.

## Boundaries and validity

Prepare inputs, seed the state and drain all opening/setup work before timing.
Measure from the common boundary-counter reads through submission and full output
completion. Full drain includes the controlled writer's completion callback and
idle acknowledgement, not merely a recorded frame count. The prior sink records
arrival before invoking the completion callback, which may enqueue a final writer
turn. A single FIFO marker can overtake that turn. Require the final callback to
return and every accepted driver turn to finish, both after setup and measurement;
use explicit accepted/completed-turn accounting with a negative control delaying
the last callback and its final turn. No following batch may
start while a previous writer is active. Exclude oracle evaluation, canonical
hashing, terminal reads and teardown from the measured interval.

Record elapsed time, per-thread CPU and allocated bytes for both the submitter
and the controlled writer thread, using the same measured boundaries. Include
those boundary reads in elapsed time: wall start, CPU/allocation start reads,
submission and completed drain, CPU/allocation end reads, wall end. Validate this
ordering and use checked or exact integer sums; reject overflow. Keep the writer alive across each interval;
missing/negative counters make evidence invalid. Record process GC counts and
per-batch GC deltas separately; they are not a causal explanation of runtime cost.
These are counted-thread allocations, not total process heap consumption. No
profiler, sampled attribution or subtraction of estimated observer overhead.

Every receipt, sequence, target, version, live value, status and provenance must
match independent authored expectations. Verify terminal snapshots, exact UTF-8
sizes, full drain and cleanup for every batch. Compare canonical semantic digests
across paired arms; keep raw wire hashes for audit, never treat JSON key order as
semantic divergence. Retain start/PID/exit records, inputs, reports, logs and seals.
Reject missing, extra, reordered or inconsistent evidence before qualification.

Require at least one second of accumulated measured work per process. Unsupported
CPU/allocation counters, a short or timed-out process, correctness failure, changed
artifact, breached retention bound or unverified cleanup stops the invocation.
Keep partial evidence and distinguish invalid measurement from a valid regression.
No adaptive batches, replacement attempts, pilot search or resumed skipped slots.
Only a new reviewed decision can authorise another invocation.

## Decision this enables

A demonstrated component win requires all validity/correctness checks, lower
balanced-history elapsed time in all three pairs, median paired reduction of at
least 5%, and lower counted allocation in all three balanced-history pairs. Median elapsed
regression in each latest/hot control must be at most 5%. Use exact arithmetic
at inclusive thresholds and report every pair, CPU result and allocation result.
Each paired reduction is `(original - projected) / original`; a negative value is
a regression relative to that pair's original runtime.

The 5% margin is a proposed engineering decision threshold, not statistical
confidence, a product promise or a relaxation of the separate 20% real-service
qualification gate. The batches within a process are not independent repetitions.
The observation for each process is the sum of its measured intervals; report
allocation both per process and per publication to make its scope clear.

If these criteria fail, report no demonstrated component win and stop. Correctness
and simpler ownership may justify retaining the refactor without a speedup claim,
but do not start another concurrency experiment automatically. If they pass, use
the evidence to decide whether further work reduction or a narrowly identified
parallel stage is worthwhile. Neither outcome alone proves multicore scaling or
service throughput.

## Before measurement

Review the isolated harness and artifact packaging, and run untimed correctness
cases on both exact runtime artifacts. Include negative controls for semantic
mismatch, wrong runtime/dependencies, wrong batch count, short duration, forged
CPU/allocation totals, missing writer completion and interrupted child cleanup.
Checkpoint the reviewed source, fixtures, expected values and hashes before the
single invocation. Keep raw archives in Release assets and their manifest/hash in
Git. This protocol does not authorise merging an implementation or promoting main.

## Completed invocation

The [29 November result](../../workbench/docs/projection-cost-20261129.md) passes
the predefined component gate. The authorised invocation is complete; it does not
authorise additional attempts or establish multicore scaling.
