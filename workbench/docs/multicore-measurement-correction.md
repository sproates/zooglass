# Corrected multicore diagnostic

This implements the accepted [Gate 1 measurement amendment](../../docs/design/multicore-measurement-correction.md).
It measures the current serial runtime. It cannot authorise the concurrency
refactor, establish a capacity ceiling or qualify core scaling.

## What changed

The full-frame calibration fixture runs in an owned child process. Authored
payloads and history prefixes are prepared before any I/O, then reused unchanged
by the driver's full-frame checks. The cache retains at most 4,096 payload objects,
4,096 prefix arrays and 131,072 references. It currently retains no encoded
buffers; the protocol allows at most 64 MiB of such buffers. These representation
bounds are not a whole-process heap promise. Service frames never supply expected
values.

The workload remains balanced history with 16 active and 84 cold entities, one
view, four source connections, one viewer, 256-byte payloads, 32 seed publications
per active entity, 32 warm-up publications and 512 measured publications. Each
connection has one credit, released only after receipt and viewer verification.
Terminal snapshots are checked outside the timer. Java uses the same prepared JAR
and a 512 MiB heap in every attempt.

Tracing starts before seeding and warm-up. Both arms have identical 100 ms quiet
intervals immediately before and after the measured batch. The recording parser
selects exactly 512 complete private-apply calls and their same-thread nested
install/evaluation calls, with explicit clock and boundary checks. It rejects
partial or ambiguous evidence. Nested elapsed time is never added twice.

## Schedule and stopping

One opening calibration and one unprofiled service attempt screen the tool. At
least 2× calibration headroom, at most 1 ms p99 credit-to-next-send delay and all
correctness/byte checks are required. Any failed available threshold stops the
invocation immediately.

Only after screening passes does the fixed schedule continue: **U, P, P, U, U, P**,
where the screening service run is U1. Each pair must agree within 10% elapsed
time. A closing calibration must also supply at least 2× headroom against every
unprofiled attempt. Both calibrations and every service attempt have the same
1 ms dispatch-delay limit; only each socket's first send lacks preceding credit.

The maximum is six service attempts and two calibrations, not an automatic run
of all eight. No fresh slot starts after a failure. An invocation has 19 minutes
for work and one minute reserved for cleanup; each attempt has its own two-minute
limit. A failed or interrupted directory is never resumed into more attempts.
The original diagnostic's resume behaviour remains documented at its producing
revision; it does not apply to this conditional schedule.

## Run and retain

From `workbench`, with Node 26 and a prepared Java 25 service JAR:

```sh
node --import tsx src/benchmark/multicore/cli.ts /absolute/new/output \
  "Observed power, thermal state, competing load and storage conditions"
```

Use a path without whitespace, commas or equals signs. The invocation records
executable hashes, the fixed protocol and host observations. It never builds Java,
changes service strategies or provisions a cloud host.

`manifest.json` freezes the invocation. Opening/closing calibrations and service
slots each retain inputs, process identity, results and an integrity seal. Profiled
slots also retain settings, raw JFR and JSON printouts. An interrupted slot records
failure evidence. `assessment.json` records either an inconclusive stop or a
completed diagnostic, always with the refactor still gated.

Keep archives outside Git. Publish retained evidence with its producing commit,
SHA-256 and download URL, as for the [original diagnostic](multicore-feasibility-20261128.md).
No old result is replaced or relabelled as a success.

## Interpret carefully

Apply-minus-install includes shared admission, map copying and receipt work. It
is a broad ideal opportunity scenario, not independent work already suitable for
workers. The separate evaluation-only scenario has narrower meaning. Neither is
a measured multicore gain. Sample counts locate activity; they are not elapsed
fractions or CPU-seconds.

The shared Mac has no proved service/generator core isolation. Passing the tool's
checks only improves the evidence available for review. A positive implementation
decision still requires a separately frozen conservative model of transferable
work, overhead and skew. If the correction is inconclusive, stop and retain it.

The [28 November result](multicore-correction-20261128.md) stopped after the
opening calibration and U1. The original and corrected evidence remain separate.
