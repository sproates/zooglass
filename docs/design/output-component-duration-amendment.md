# Output component duration amendment

Status: accepted and executed, 28 November 2026. The single
[complete invocation](../../workbench/evidence/output-component-v2-20261128.md)
found no qualifying candidate. This does not authorise another run, merging or
promoting the implementation.

The [original experiment](../../workbench/evidence/output-component-20261128.md)
completed its first inline process correctly but accumulated only 673.382251 ms
across 36 measured batches. It stopped below the required one second before any
worker comparison. Its evidence and inconclusive outcome remain unchanged.

## One fixed change

Use **128 measured batches per process**, instead of 36. Retain the complete
27-process schedule: three shapes, three arms and three rotated repetitions.
Each batch still uses a fresh runtime and the same 512 authored publications.
Four warm-up batches, workload shapes, credits, queues, heap, oracle and CPU
accounting remain exactly as specified in the
[accepted contract](multicore-delivery-contract.md#component-proof-frozen-before-execution).

Retain the one-second validity minimum, 60-second process deadline, minute-27
work cutoff and 30-minute invocation ceiling. Retain the 20% component gain,
10% control-regression and additional 10% four-versus-one criteria, all paired
direction and useful-CPU requirements, and mandatory cheap/hot controls. There
is no early qualification after balanced-history results alone. The maximum is
3,456 measured batches and 1,769,472 measured publications; buffer limits remain
per batch, with no retained payloads across batches.

The original observed mean gives about 2.39 seconds for 128 inline batches if it
repeats. Scaling the approximately 6.1-second original invocation by the batch
count suggests roughly 20 seconds for a comparable balanced-inline process.
These are planning estimates, not forecasts of worker performance. Hot-history
verification has more history entries and may hit the unchanged 60-second limit.
Faster arms or cheap controls may still miss the one-second floor. Either condition
stops the invocation; neither permits more batches, extra attempts, relaxed
thresholds or a scaling conclusion.

## Evidence boundary

Identify reports and manifests as `output-component-process/v2` and
`output-component-campaign/v2`. Require `Output-Proof-Protocol: v2` in the
prepared JAR manifest before launching a process. Reject v1 reports and any non-128 batch inventory.
Checkpoint the reviewed source and separately prepared proof artifact before
execution; verify its embedded runtime against the supplied production artifact.
Record artifact hashes and host conditions in a new output directory. The runtime
hash may stay unchanged because the amendment changes only the proof harness.

Run all comparators fresh. Never reuse the old inline observation, overwrite its
evidence, resume its skipped slots or combine the two invocations statistically.
The 128 batches contribute one summed elapsed observation per process; the three
paired processes remain the independent repetitions. Preserve all completed and
failed observations and stop at the first failed validity/resource/correctness
condition. No pilot, adaptive sizing, workload search or replacement attempt.

A positive component result still requires separate real-service qualification.
This amendment changes only measurement duration and evidence identity; it does
not change production delivery behaviour or claim a performance gain.
