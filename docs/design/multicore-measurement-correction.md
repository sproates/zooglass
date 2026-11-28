# Multicore measurement correction

Status: accepted amendment to Gate 1, 28 November 2026, merged through
[PR #218](https://github.com/sproates/zooglass/pull/218). The owner requested
continuation after the [first diagnostic](../../workbench/docs/multicore-feasibility-20261128.md).
The tooling correction and conditional schedule are authorised. The concurrency
refactor remains gated. See the [runner guide](../../workbench/docs/multicore-measurement-correction.md)
for execution and evidence boundaries. The [corrected screening result](../../workbench/docs/multicore-correction-20261128.md)
is inconclusive; the invocation stopped after its first service attempt.

## What needs correcting

The representative balanced-history batch had 1.249× calibration headroom against
2× required, and a 15.86% profiled/unprofiled difference against a 10% tolerance.
Those observations do not distinguish service limitations from the measuring tool.
The calibration fixture constructed complete history frames on the same Node event
loop that generated traffic and verified results. Expected histories were also
reconstructed for every frame. Tracing was enabled after warm-up, immediately
before measurement, which can disturb compilation and execution.

Correct these measurement boundaries once. Retain the original observations and
result unchanged. Don't add views, invent CPU work or change the service to make
parallelism look more attractive. An embedded-runtime benchmark would answer a
different question and cannot establish the end-to-end benefit sought here.

## Fixed workload and tooling changes

Use only the balanced-history shape: one view, 16 active and 84 cold entities,
four producer connections, one viewer, 256-byte payloads, 32 seed publications
per active entity, 32 warm-up publications and 512 measured publications. Keep
history capacity 1000, identity window 64 and the 512 MiB JVM heap. Each source
connection retains one credit, released after its receipt and required update.
Use the same prepared JAR in every arm. No storage, strategy or runtime changes.

Run the existing full-frame calibration handler in one owned child process.
Precompute immutable authored payloads and expected history prefixes outside the
timer. Bound the sum of retained encoded-buffer byte lengths to 64 MiB per
process, plus at most 4,096 authored payload objects, 4,096 prefix arrays and
131,072 array references. These are explicit representation bounds, not a claim
that the whole JavaScript heap fits in 64 MiB. Never derive expected values from
returned service frames or use calibration replies as the service oracle. Keep full per-frame
semantic verification, final snapshots and byte-count comparisons. Nothing becomes
an unchecked timing-only run. Preserve identical work and limits between service
and calibration; retained input hashes identify the revised driver separately.

Start the profiled recording before seed and warm-up. Filter the recording to the
measured interval afterwards. Keep a fixed 100 ms quiet interval between warm-up
completion and the first measured publication, and between final measured delivery
and stopping the recording. Both arms use the same intervals. This gives the
millisecond-resolution host anchors a clear boundary; it is not an adaptive
settling or warm-up search. Reject missing, extra, partial or ambiguous timed calls,
clock drift above 5 ms, and incomplete evidence. A quiet interval does not prove
JIT stability, so the repeated control comparisons below remain necessary.

Trace the exact private coordinator `apply(Publication, PublicationExplanation)`
overload, its nested `install`, and `BoundView.evaluate`. Match exactly 512 complete
successful calls to each expected method for the measured batch. Associate each
nested interval with its containing call on the same thread, and compute
apply-minus-install once per call. Normalise both broad and evaluation-only
scenarios to the profiled batch elapsed time, alongside its paired unprofiled
comparison. Even removing all broad time assumes external work and arrival
patterns remain unchanged; it is an ideal scenario, not an achievable forecast. Retain raw
intervals, thread identities and exclusive timing checks; subtract nested install
only from its containing apply interval, never from an unrelated call. Don't sum
nested durations. Sampled stacks can locate map copying, status projection,
serialisation and delivery, but cannot substitute for elapsed-time attribution.

Apply-minus-install still includes shared admission, map copying and receipt work.
It is a deliberately broad opportunity estimate, not demonstrably independent
work. Label evaluation-only and broad estimates separately. Neither is a measured
four-core gain. A positive implementation decision still needs a conservative
argument about transferable work, serial costs, skew and scheduler overhead; the
amendment does not relax that requirement.

## One conditional schedule

Freeze the protocol, executable hashes, budgets and expected outputs before any
new service attempt. Use a new output directory and distinct evidence identity.
No old slot is replaced or counted as a revised success.

1. Run one calibration and one unprofiled service screening attempt. Require at
   least 2× calibration headroom, valid complete observations, identical measured
   live-frame bytes and credit-to-next-send p99 no greater than 1 ms. Otherwise
   stop after this one service attempt and report an inconclusive result.
2. If screening passes, use that unprofiled attempt as the first control in three
   fixed pairs. The six service slots are **U, P, P, U, U, P**. No replacement,
   retries, extra warm-up or parameter changes are allowed. Start each slot with a
   fresh service and state; keep all unsuccessful observations.
3. Run one final calibration. Require at least 2× headroom against every unprofiled
   attempt, from both bracketing calibrations. Require each pair's elapsed times
   to agree within 10%; report every ratio and the median, not just the best pair.
   Repeat the dispatch-delay and complete-observation checks for every slot.
   The 1 ms p99 dispatch limit applies to both calibrations and all service slots;
   exclude only the first send on each socket, which has no preceding credit.
   Measure from receipt/update arrival to next send so validation and scheduling
   cost remain included. Stop as soon as an available pair or slot fails a frozen
   threshold; do not finish further slots merely to collect a favourable median.

This is at most **six additional service attempts and two calibrations**. It is a
measurement amendment, not part of the original six-attempt result. Each service
attempt retains the two-minute deadline; the complete invocation has a 20-minute
hard deadline. Reserve its final minute for cancellation and owned-process
cleanup: no new work or session after 19 minutes, and terminate remaining owned
children within that cleanup budget. An interrupted
or failed slot stops the run for review. No automatic replacement or additional
campaign follows. The hot and latest controls are not repeated because the current
question is whether the representative workload can be measured reliably.

CPU isolation remains unverified on the shared Mac. These runs can diagnose
measurement quality and the serial runtime's work; they cannot qualify core
scaling. This amendment neither provisions cloud resources nor assumes a later
cloud run is required.

## Decision and delivery

This amendment answers evidence quality and opportunity triage only. It cannot
authorise the preparation refactor, even if every measurement check passes. A
subsequent positive design decision must freeze a conservative model of
transferable work, overhead and skew before any confirming experiment. This
keeps interpretation from becoming a threshold chosen after seeing results.

Keep the original 20% end-to-end improvement target. If headroom, observer agreement,
clock/cohort checks or attribution remain inconclusive, stop the feasibility investigation and retain that
outcome. Do not start the preparation refactor or redesign the workload again
without another explicit decision. If the corrected observations are usable,
independent review must assess what they actually support before Gate 1 can close.
A method-only percentage cannot close it.

Implementation should reuse the existing runner, oracle, process ownership and
journal code. Add focused tests for worker cancellation/cleanup, retained-data
bounds, unchanged full-frame verification, interval nesting and warm-up exclusion.
Demonstrate negative controls before collecting evidence. Prepare Java separately
only if needed; the runner and tests must never trigger a build.

Acceptance authorises those tooling corrections and the conditional schedule.
It does not authorise a concurrency refactor, merge to main, cloud spending or a
change to the original retained result.
