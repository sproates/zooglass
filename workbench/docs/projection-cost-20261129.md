# Inline projection cost comparison, 29 November 2026

The direct public projection passed the [fixed component gate](../../docs/design/projection-cost-comparison.md).
Balanced-history elapsed time fell in all three pairs, with an 11.0% median
reduction and 19.7% median reduction in counted allocations. This supports retaining
the copy reduction. It does not demonstrate multicore scaling or service throughput.

The single invocation completed all 18 fresh JVM processes in 269.303 seconds.
All 3,072 measured batches passed independent receipt, live-frame and terminal-view
checks: 1,572,864 receipts and frames each, and 37,632 terminal snapshots. Every
process exceeded the one-second measured-duration floor. No retries, additional
attempts, adaptive counts or resumed slots were used.

## Paired observations

Positive percentages mean a reduction relative to that pair's original runtime;
negative percentages mean a regression. CPU and allocation cover the submitting
and controlled writer threads, not the whole process. Elapsed intervals include
boundary counter reads and complete callback/writer-turn drain. Setup, oracle
checking and teardown are outside those intervals.

| Shape            | Pair | Elapsed reduction | Counted CPU reduction | Counted allocation reduction |
| ---------------- | ---: | ----------------: | --------------------: | ---------------------------: |
| balanced-history |    1 |            16.00% |                13.07% |                       19.72% |
| balanced-history |    2 |            10.85% |                 9.65% |                       19.71% |
| balanced-history |    3 |            10.98% |                 9.82% |                       19.72% |
| hot-history      |    1 |            15.88% |                16.01% |                       20.19% |
| hot-history      |    2 |            16.48% |                16.40% |                       20.20% |
| hot-history      |    3 |            14.70% |                14.62% |                       20.18% |
| balanced-latest  |    1 |             1.31% |                 0.61% |                        1.76% |
| balanced-latest  |    2 |            -4.94% |                -5.37% |                        1.69% |
| balanced-latest  |    3 |             4.47% |                 4.31% |                        1.70% |

Balanced-history meets all three conditions: lower elapsed time and allocation in
every pair, and median elapsed reduction above 5%. Hot-history improved by a median
15.9%. Latest-value was mixed: a 4.94% regression in one pair and reductions in the
other two, giving a 1.31% median reduction. Both controls meet the predefined
maximum 5% median-regression limit. Do not describe latest-value as a consistent
speedup.

## Scope and interpretation

Both arms used the same thin harness, 56 dependency JARs, JVM and fixed 512 MiB heap.
Original source is `a9a1a9c0160857b4cb47ae156bc8969a019f6ea2`; projected source is
`f3f106ad53d2b225496e7235dc05d623c5fd5270`, tree-identical to reviewed `ee7cc87`.
The producing harness is `aab710c22e6884f3dcb8ef5811ff51856182438d`.
The merged integration tree at `6c10f56` is identical to that reviewed harness tree.
Both arms passed full-size untimed correctness checks before measurement.

This was one shared macOS machine on AC power, with other applications active and
no CPU isolation. Three pairs are an engineering decision sample, not statistical
confidence; starting order cannot be perfectly balanced with three pairs. Batches
inside a process are not independent repetitions. The result neither replaces the
separate real-service qualification gate nor changes the earlier negative
parallel-output experiment. Removing repeated work is useful here; it does not
prove that adding workers will help.

The approved invocation is complete. Any further concurrency experiment requires
a new substantive decision, not another attempt at this campaign. Raw process
reports include absolute totals; the assessment also gives allocations per publication.
See the [evidence manifest](../evidence/projection-cost-20261129.md) for downloads,
artifact identities and checksums.
