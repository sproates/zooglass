# Inline projection cost evidence

[Result](../docs/projection-cost-20261129.md): the single 18-process invocation
passed the predefined component gate. This is not multicore or service-throughput
qualification.

- Producing harness source: `aab710c22e6884f3dcb8ef5811ff51856182438d`.
- Original runtime source: `a9a1a9c0160857b4cb47ae156bc8969a019f6ea2`.
- Projected runtime source: `f3f106ad53d2b225496e7235dc05d623c5fd5270`.
- Harness JAR SHA-256: `b144eb1a55afd8cd9880c72e494460dc0b7c72070667a99d2d39a9f1940cc32e`.
- Original runtime JAR SHA-256: `bfbae198aae3f399e6f55e2b315403df30ffd015ece05e97ab18b37178431b45`.
- Projected runtime JAR SHA-256: `c5ef399e8c8f7f5f5a62fec7bed07a1fec7452d016cb66584802266a729a8144`.
- [Evidence release](https://github.com/sproates/zooglass/releases/tag/projection-cost-evidence-20261129).
- [Download archive](https://github.com/sproates/zooglass/releases/download/projection-cost-evidence-20261129/projection-cost-20261129.tar.gz).
- Archive SHA-256: `fdd82606bc08b72ed4ed9eee8894c8524b90feaf4881fc47b801e5d36ae86fef`.
- Archive size: 301,845 bytes; 132 evidence files, 2,740,617 uncompressed bytes.
- The downloaded Release asset matched the checksum and passed inventory verification.

The archive includes the frozen manifest, all 18 slots' inputs, start/exit records,
reports, logs and seals, terminal assessment, prepared artifact identities and both
untimed correctness proofs. It excludes executable JARs. Absolute paths identify
the original local environment; they are historical references, not portable
launch instructions. The original artifacts remain local.

Every measured process exited. Per-slot and archive hashes establish consistency,
not signatures. Inspecting the evidence requires no Java build or new invocation.
The generic archive verifier checks inventory and hashes; it does not repeat the
component decision or execute the harness.

```sh
python3 scripts/evidence-archive.py verify /path/to/projection-cost-20261129.tar.gz
```

Run that command from `workbench/` after checking the archive checksum above.
