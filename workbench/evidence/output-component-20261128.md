# Output component evidence

The single invocation at `07c7007592bf075d357969d7da8b6e332fd80e36` stopped as
**inconclusive**. The first balanced-history inline process completed four warm-up
and 36 measured batches. Measured work totalled **673.382251 ms**, below the frozen
one-second minimum. All 18,432 measured receipts and 18,432 prepared updates passed
validation. The owned JVM exited normally; all six sealed files match their hashes.

No one-worker or four-worker process ran. The remaining 26 slots were not run.
This result cannot compare workers, establish throughput or reject the pipeline.
The fixed invocation cannot resume or add batches. Any revised experiment needs
a separately reviewed protocol. The host was a shared 18-logical-CPU macOS arm64
Mac on AC power with other applications active, without CPU isolation.

- [Evidence release](https://github.com/sproates/zooglass/releases/tag/output-component-evidence-20261128).
- [Download archive](https://github.com/sproates/zooglass/releases/download/output-component-evidence-20261128/output-proof-20261128.tar.gz).
- Archive SHA-256: `b38447c4d706272dc3a1419acafeac3314a104159b0ff019d24a969f324db2c1`.
- Archive size: 3,434 bytes. The downloaded copy matched its checksum.
- Proof JAR SHA-256: `35b97f099941178fc38bcfc9f11a2ec564656c69d169f52916d6da86307681ad`.
- Runtime JAR SHA-256: `ae621b2bfe81f473e939fbbd4ff69128c7a2dbc7c143c2e3707a8a7bcd8b4be7`.

The archive preserves the frozen manifest, slot input/result/process/start records,
logs, seal and terminal assessment. File ownership metadata is normalised; evidence
bytes are unchanged. No executable or archive is committed to Git. Seals are
consistency checks, not signatures. Subsequent documentation commits are not runs.
