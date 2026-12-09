# ZooGlass embedded 0.1.2

Documentation patch for `io.zooglass:zooglass-embedded:0.1.2`, for Java 25.
The [Javadoc](https://javadoc.io/doc/io.zooglass/zooglass-embedded/0.1.2/)
introduces the runtime through its purpose, event inputs and supported configuration.
Detailed restrictions are linked separately. The quickstart uses the compatible
released 0.1.1 example.

Every binary JAR entry is byte-identical to 0.1.1. Runtime behaviour, public API,
dependencies and storage format are unchanged. The [0.1.0 supported profile and
upgrade precautions](release-notes-0.1.0.md) still apply.

The [release](https://github.com/sproates/zooglass/releases/tag/embedded-v0.1.2)
and [evidence index](releases/0.1.2.json) retain the signed bundle, qualification
reports and a frozen 0.1.2 baseline for future upgrades. Source commit:
`101f223b2e93a73e93cff1bcddd71f031cc795cc`.

Two clean builds produced identical payloads. Ten consumer checks, fifteen packaging
checks and frozen 0.1.1 binary/source consumer and SQLite upgrade checks passed.
The compatibility checker retains its conservative candidate-comparison label;
the published baseline origin was separately hash-verified.

Staging used the established Portal route: all 24 downloaded deployment files
matched the signed bundle, and isolated resolution and ten consumer checks passed.
That report explicitly remains fixture-passed. Direct public Central downloads matched the signed bundle; isolated Maven
resolution and all ten public consumer checks passed. The signed bundle's pre-publication notes remain unchanged.

The five dependencies are unchanged from the 9 December 2026 review, which found
no matching OSV advisories. This dated check is not a guarantee of vulnerability absence.
