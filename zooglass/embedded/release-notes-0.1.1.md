# ZooGlass embedded 0.1.1

Documentation patch for `io.zooglass:zooglass-embedded:0.1.1`, for Java 25.
The [Javadoc](https://javadoc.io/doc/io.zooglass/zooglass-embedded/0.1.1/)
now links directly to the [integration recipe](integration-guide.md) and receipt
decision guide. These explain configuration, static entity mapping, upstream
acknowledgement, quarantine and recovery.

Runtime behaviour, supported API, dependencies and storage format are unchanged
from [0.1.0](release-notes-0.1.0.md). Its examples remain applicable. The same
supported profile and upgrade precautions apply.

The [GitHub release](https://github.com/sproates/zooglass/releases/tag/embedded-v0.1.1)
and [evidence index](releases/0.1.1.json) retain the signed bundle, qualification
reports and a frozen 0.1.1 baseline for future upgrades. Source commit:
`48552c7f6f6f0c514adf4b0b6404ead8426d555f`.

## Qualification

Two clean builds produced identical unsigned payloads. Ten consumer checks and
fifteen packaging checks passed. Frozen consumer bytecode and separately recompiled
source from the published 0.1.0 baseline both reopened its SQLite store and continued
processing with 0.1.1. Public API signatures, dependencies and changed classes'
executable instructions match 0.1.0. This is a finite, directional upgrade check,
not a guarantee for every application or for downgrades.

The compatibility checker conservatively labels this `candidate-comparison` and
leaves `publishedReleaseCompatibility` false. The baseline's published origin was
verified separately against the 0.1.0 release asset hash and retained in the pins.

As with 0.1.0, the Publisher API returned HTTP 403. All 24 files downloaded from the
specific validated Portal deployment matched the signed bundle. Isolated Maven
resolution and ten checks against those downloads passed; their report remains
`fixture-passed`, not API qualification. After publication, all signed files downloaded directly from public Central
matched, isolated Maven resolution succeeded and all ten consumer checks passed. The signed bundle's original pre-publication notes remain unchanged.

OSV returned no matching advisories for the five unchanged dependencies on
9 December 2026. This dated check is not a guarantee of vulnerability absence.
