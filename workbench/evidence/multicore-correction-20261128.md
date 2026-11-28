# Corrected multicore diagnostic evidence

[Result](../docs/multicore-correction-20261128.md): the opening calibration and one
unprofiled service attempt completed, then the headroom gate stopped the invocation.
No JFR recording or scaling claim.

- Producing source: `adbf7648908ed757f8142647f1313b984f2cfdae`.
- Prepared service JAR SHA-256: `297e6a90b183c5265fc6a9573b4c33fcfde5875afd7fc2380cf4543c284723b6`.
- [Evidence release](https://github.com/sproates/zooglass/releases/tag/multicore-correction-evidence-20261128).
- [Download archive](https://github.com/sproates/zooglass/releases/download/multicore-correction-evidence-20261128/multicore-correction-20261128.tar.gz).
- Archive SHA-256: `8851b592c87213cfac3f89ce5e080499712a46858cde3491e8e3714c4ac7b145`.
- Archive size: 3,962 bytes. Downloaded copy matched the checksum.

The archive includes the frozen manifest, start record, two completed slots with
inputs/process/results/seals, and terminal assessment with skipped slots. File
ownership metadata is normalised; evidence bytes are unchanged. No credentials,
service JAR or raw archive is committed to Git. Per-slot seals are consistency
checks, not signatures. Historical process IDs identify exited fixtures.

This conditional invocation cannot resume into additional slots. Inspecting the
JSON evidence requires no service launch, profiling or build. The producing source
hash identifies the measured driver; subsequent documentation is not another run.
