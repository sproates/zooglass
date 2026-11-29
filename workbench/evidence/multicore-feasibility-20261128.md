# Multicore feasibility evidence, 28 November 2026

[Results and limits](../docs/multicore-feasibility-20261128.md): six completed
serial-runtime diagnostic attempts; Gate 1 is inconclusive. No scaling claim.

- Producing driver checkpoint: `6918dfb`.
- Prepared service JAR SHA-256: `297e6a90b183c5265fc6a9573b4c33fcfde5875afd7fc2380cf4543c284723b6`.
- [Evidence release](https://github.com/sproates/zooglass/releases/tag/multicore-feasibility-20261128).
- [Download archive](https://github.com/sproates/zooglass/releases/download/multicore-feasibility-20261128/multicore-feasibility-20261128.tar.gz).
- Archive SHA-256: `71cba73db6ba5883eb4aa9061d3e0edea318b5153793a234f858e19124bd7428`.

The published archive was downloaded and matched the SHA-256 above.

The archive retains the frozen manifest, three source/viewer calibrations, six
attempt inputs/results, raw JFR recordings and JSON printouts, evidence seals,
host-session observations and the final/resumed assessments. Ownership PIDs are
historical evidence; all six services exited. No service JAR or credentials are
included. File ownership metadata is normalised in the archive; evidence bytes
are unchanged. The documentation revision is not a new measured run.

Verify the downloaded archive's SHA-256 before extraction. Per-slot `seal.json`
records seal each retained file hash with the shared journal record checksum;
these are integrity checks, not signatures. Resuming requires the same executable
inputs and host identity. Offline inspection of results/JFR does not launch Java
services or require running the campaign again.
