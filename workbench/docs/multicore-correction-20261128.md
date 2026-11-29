# Corrected multicore screening, 28 November 2026

**Gate 1 remains inconclusive.** The approved correction stopped at its screening
gate after the opening calibration and one unprofiled service attempt. Headroom
was 1.692×, below the frozen 2× requirement. No profiled attempt ran, and the
concurrency refactor remains gated.

The [corrected protocol](multicore-measurement-correction.md) ran at producing
checkpoint `adbf764`, using the same prepared service JAR as the original
[diagnostic](multicore-feasibility-20261128.md). The calibration ran in a separate
owned process and both clients used precomputed authored expectations. The full
invocation, including setup and cleanup, completed in 3.109 seconds.

| Observation                      | Opening calibration | Serial service U1 |
| -------------------------------- | ------------------- | ----------------- |
| Measured batch                   | 55.416 ms           | 93.780 ms         |
| Credit-to-next-send p99          | 0.047750 ms         | 0.119875 ms       |
| Verified receipts / live updates | 512 / 512           | 512 / 512         |
| Terminal snapshots               | 16                  | 16                |
| Measured live-frame bytes        | 7,067,853           | 7,067,853         |

The service supplied 512 verified receipts and updates plus 16 terminal snapshots.
The calibration supplied the same counts as a fixture; those are not additional
service observations. Both arms had exactly 508 timed dispatch intervals, excluding
the first send on each of four sockets. Submitted bytes and receipt bytes also
matched, and all expected final sequences were checked.

The cache retained 1,140 authored payload objects, 2,380 arrays and 72,060 array
references in each process, within the frozen limits. It retained no encoded
buffers. This accounting is not a measurement of total process memory.

## Evidence and limits

Independent review checked the manifest, both slot identities, the two seal
checksums and six sealed file hashes. It confirmed the unchanged prepared-JAR
hash and the actual schedule prefix. Both owned PIDs are absent. The evidence
archive was published and downloaded with its [committed checksum](../evidence/multicore-correction-20261128.md).

Sixteen focused tests passed, covering independent expected values, immutable
cache bounds, child cancellation and unexpected exit, exact nested intervals,
clock boundaries, threshold stops and full-frame fixtures. Type checking, lint,
formatting and local document links passed. Tests and execution used prepared
Java artifacts without triggering a build.

The revised nested-tracing path has synthetic negative controls and verified JVM
method descriptors. It was **not exercised against a real recording in this
invocation**, because screening stopped before the first profiled slot. There is
no new evaluation-time, observer-effect, CPU-bottleneck or scaling result.

Five later service slots and the closing calibration were skipped. They are not
failures, replacements or pending work to resume. The original experiment remains
unchanged. These are short shared-host diagnostic observations, so comparing this
run with the original does not establish a performance improvement.

The finite correction is complete with an inconclusive outcome. No extra attempts,
workload changes or runtime refactor follow automatically. A further investigation
would need a new explicit question and decision; this evidence alone cannot
justify the proposed concurrency implementation.
