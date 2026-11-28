# Output component v2 results and evidence

The accepted 128-batch experiment completed all 27 processes at
`941bc6493a23b5d925a32dd49ce5118e43d4cc7e`. **Neither worker arm qualifies.**
All correctness and duration checks passed. The invocation took 710.259 seconds.

| Workload         | One encoder versus inline | Four encoders versus inline |
| ---------------- | ------------------------: | --------------------------: |
| Balanced history |             31.67% slower |               33.89% slower |
| Hot history      |             47.61% slower |               48.27% slower |
| Balanced latest  |             11.97% slower |               12.52% slower |

Values are the median of three paired process percentage changes, each process
summing its 128 measured intervals. All three balanced pairs regressed for both
arms. Four encoders were also 1.64% slower than one at the paired median.
The one-encoder coordinator-plus-worker CPU ratios were 1.804–1.815, demonstrating
stage overlap without a completion benefit. Four-encoder CPU ratios were
0.823–0.834, below the required 1.10 for useful encoder parallelism.

The run verified 1,769,472 measured receipts, 1,769,472 live frames and 38,016 final
snapshots. Every process exited normally, all 162 sealed files match, and all
27 owned JVMs are absent. There were no replacement attempts or changed limits.

This result rejects qualification of this candidate on the authored workloads.
It does not establish a production throughput figure, identify a measured
bottleneck or show that other multicore architectures cannot improve ZooGlass.
The shared 18-logical-CPU macOS arm64 host was on AC power with other applications
active, without CPU isolation. Real-service qualification remains gated; do not
promote this mode on a claim of better performance.

## Retained evidence

- [Release](https://github.com/sproates/zooglass/releases/tag/output-component-v2-evidence-20261128).
- [Download archive](https://github.com/sproates/zooglass/releases/download/output-component-v2-evidence-20261128/output-proof-v2-20261128.tar.gz).
- Archive SHA-256: `74dd00844541658babd053a2edeb6afeee5727c0bd5904fcc03e0b995d83f1e0`.
- Archive size: 208,118 bytes. The downloaded copy matched its checksum.
- Proof JAR SHA-256: `45a4b6cf52444f638e03956cd68a76672904510f44cbe81748a070a4ee78f9b9`.
- Runtime JAR SHA-256: `ae621b2bfe81f473e939fbbd4ff69128c7a2dbc7c143c2e3707a8a7bcd8b4be7`.

The archive contains the frozen manifest, all 27 slots with inputs, results,
process/start records, logs and seals, and the terminal assessment. Ownership
metadata is normalised; evidence bytes are unchanged. No executable or archive
is committed to Git. Seals are consistency checks, not signatures.

The [original 36-batch invocation](output-component-20261128.md) remains separate
and inconclusive. None of its observations was reused in this experiment.
The [duration amendment](../../docs/design/output-component-duration-amendment.md)
retains the accepted design and thresholds. Later documentation is not another run.
