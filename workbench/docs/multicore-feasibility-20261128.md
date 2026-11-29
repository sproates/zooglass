# Multicore feasibility result, 28 November 2026

**Gate 1: inconclusive. Do not start the concurrency refactor on this evidence.**
The balanced-history workload failed the frozen calibration-headroom and profiling
perturbation checks. This is a diagnostic of the current serial memory runtime,
not a multicore implementation or a throughput-capacity result.

## Observed results

All six fixed attempts completed at driver checkpoint `6918dfb`, using the prepared
service JAR identified in the [evidence manifest](../evidence/multicore-feasibility-20261128.md).
The [protocol](multicore-feasibility.md) fixes workload sizes, source connections,
credit, history bounds, timing boundaries and checks. No Java build was triggered.

| Workload               | Unprofiled batch | Profiled batch | Calibration headroom | Elapsed change under profiling |
| ---------------------- | ---------------- | -------------- | -------------------- | ------------------------------ |
| Balanced history       | 90.675 ms        | 105.058 ms     | 1.249×               | +15.86%                        |
| One hot history entity | 556.011 ms       | 565.940 ms     | 2.509×               | +1.79%                         |
| Balanced latest        | 61.117 ms        | 74.101 ms      | 2.094×               | +21.24%                        |

The headroom requirement is at least 2×. Profiled/unprofiled elapsed time must
agree within 10%. These are one pair per shape, short batches on a shared Mac,
not a statistically qualified scaling comparison. CPU placement wasn't isolated;
thermal state and competing host activity weren't controlled. The hot case passes
these two diagnostic checks but has only one entity and cannot establish useful
cross-entity parallelism.

The driver verified **3,072 receipts, 3,072 required live updates and 66 terminal
snapshots**. Each of the three recordings contains exactly 512 measured calls to
the intended `BoundView.evaluate` overload. Calibration and real-service live
frame byte totals match for each shape. All six owned service processes exited.

For balanced history, that method accounted for 10.755 ms of the 105.058 ms
profiled batch. Dividing only that time ideally across four workers gives a
hypothetical 7.68% elapsed reduction. It is not a measured gain or a ceiling for
all entity preparation. Status projection, other local preparation, pipeline
behaviour and future scheduling cost remain unquantified. Sampled stacks include
serialisation, staging/map copying and delivery, but their counts are not elapsed
fractions and cannot fill that evidence gap.

## Evidence checks

Independent review verified 33 retained file hashes across nine seals, slot and
manifest identities, and the current prepared-JAR hash. It independently counted
the 512 method calls and summed durations from each retained JFR JSON printout;
it did not repeat the live runs. The binary recordings are retained alongside
those printouts for further inspection.

The runner resumed the completed output without starting another service attempt.
A modified copy of a result was rejected on resume before any attempt reran.
Eight focused tests cover the fixed workload, full-frame calibration, corrupted
history/status/provenance, method signature/counts, clock drift and sample-window
exclusion. Type checking, lint and formatting passed. Two earlier compatibility
smokes validated the prepared service and JDK recording format; they are tooling
checks, not additional campaign observations.

## Decision

Keep the accepted architecture as a proposal to qualify. This run does not supply
the conservative evidence required to begin its preparation refactor. In
particular, the representative workload's driver headroom and observer effects
prevent a defensible positive decision.

A later decision can authorise a bounded measurement correction: longer steady
batches within the history limit, independent generator headroom and measurement
of the remaining entity-local work. That needs an amended frozen protocol before
execution. No extra attempts, concurrency implementation, cloud allocation or
broader performance campaign follow automatically from this result.

A [proposed measurement correction](../../docs/design/multicore-measurement-correction.md)
specifies a conditional follow-up. It is separate from this completed diagnostic.
