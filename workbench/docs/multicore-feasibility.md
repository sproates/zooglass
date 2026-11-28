# Initial multicore feasibility diagnostic (v1)

This page records the original runner at producing revision `6918dfb`. The
[current corrected diagnostic](multicore-measurement-correction.md) uses a separate
conditional schedule and evidence format. Use this historical command only in a
checkout of that producing revision.

This is the first gate in the accepted [multicore design](../../docs/design/multicore-execution.md).
It measures the existing serial memory runtime. It does not enable parallel
execution or qualify a throughput ceiling.

## Fixed work

The runner uses one view, 84 cold entities, four connected source sockets and
one viewer. There are 16 active entities in balanced shapes and one in the hot
shape, giving 100 and 85 total resident entities respectively. Each active entity
starts with 32 publications. There are 32 warm-up
publications, followed by 512 measured publications. Payloads contain a predictable
marker and padding to 256 bytes. Identity retention is 64; history capacity is 1000. Each connection has at most one publication outstanding until both its
receipt and viewer update have been checked. Each entity stays on one connection.

| Shape            | Active entities | Field policy      |
| ---------------- | --------------- | ----------------- |
| balanced-history | 16              | historyBySequence |
| hot-history      | 1               | historyBySequence |
| balanced-latest  | 16              | latestBySequence  |

The hot shape leaves three source connections idle. Histories grow to different
lengths across shapes; comparisons are within a shape, not equal-cost comparisons
between shapes. All shapes stay below history capacity and retain the same cold
population. Seeding and warm-up are outside the timer. Timing ends
only after every measured receipt and viewer update; final HTTP snapshots are
verified afterwards, outside that timer.

Each shape has one unprofiled and one profiled attempt, making six attempts. Three
local calibration runs use the same driver and full-sized receipt/history/view
frames against a fixture, not ZooGlass. The fixture and client share one Node
process; that includes fixture costs and is not an isolated generator benchmark.
Calibration must complete at least twice as fast as the unprofiled service to
support a headroom assessment. More than 10% profiling overhead makes attribution
inconclusive. These thresholds are frozen before the diagnostic.

## Running

Use the existing prepared service JAR at `zooglass/target/zooglass.jar` and a Java 25
JDK supporting `jdk.MethodTrace`. The runner never builds Java. From `workbench`:

```sh
node --import tsx src/benchmark/multicore/cli.ts /absolute/evidence/directory \
  "Observed power, thermal state, competing load and storage conditions"
```

Use a path without whitespace, commas or equals signs. Each attempt has a
bounded deadline. The output manifest records executable/dependency hashes,
configuration, JVM, host and the exact attempt schedule. Completed attempts can
be resumed only with identical inputs. Interrupted or failed attempts remain
visible and require review; they aren't silently replaced by a new success.
A `.running` directory prevents concurrent writers. After an unclean process kill,
inspect owned service processes before clearing stale ownership.

Do not commit raw recordings or archives. Retain them outside the source tree;
publish accepted evidence as release assets with committed hashes and download
links. Diagnostic output is evidence to review, not a reason to provision cloud
resources automatically.

## Interpretation

JFR traces the production `BoundView.evaluate` method for the measured cohort.
Exactly 512 invocations must be present. The report keeps method elapsed time
separate from sampled stacks. Nested staging, delivery and serialisation samples
are assigned to one bucket each; sample counts are not elapsed-time percentages
or CPU-seconds.

The illustrative four-worker scenario removes three quarters of measured
`BoundView.evaluate` elapsed time, assuming four independently runnable entities
and no scheduling overhead. It describes that method alone, not a bound on the
whole design: other entity-local work and overlap with commits remain unmeasured.
The hot shape has one active entity, so its cross-entity opportunity is zero.
Neither a low nor a high method-only estimate establishes a conservative result.
Profiling perturbation, clock alignment, generator headroom and short batches
must all be assessed. The runner cannot automatically approve implementation.

Local CPU placement is recorded as unverified. A Mac diagnostic may show where
time goes, but it cannot establish isolated-core scaling. An inconclusive result
stops this run at Gate 1. It is not proof that ZooGlass can never benefit from
multicore execution, nor permission to expand the campaign indefinitely.

The [28 November diagnostic result](multicore-feasibility-20261128.md) completed
all six attempts and stopped at an inconclusive Gate 1.
