# Qualify an embedded candidate against frozen evidence

Packaging checks that a release contains the intended bytes. Compatibility checks
whether an existing application and stored state still work with those bytes.
This procedure keeps the baseline separate from the candidate, runs the baseline's
unchanged bytecode, and separately compiles its original source against the candidate.

There is no previous public release yet. Using one candidate on both sides is
reported as `first-release-self-baseline`. Comparing different unpublished candidates
is `candidate-comparison`. Neither is evidence of historical public-release
compatibility, and every report states `publishedReleaseCompatibility: false`.
The final release baseline must come from the actual approved release.

## Prepare explicitly

Start with the two clean candidates in the [packaging guide](release.md). From
`zooglass/`, using the same committed checkout and Java 25 toolchain:

```sh
python3 embedded/prepare_compatibility.py \
  --candidate embedded/target/release-candidate/first \
  --output embedded/target/compatibility
```

This creates a closed SQLite store using the frozen baseline library, compiles its
consumer, records the public API and hashes the exact evidence inventory. It then
compiles that frozen source separately against the candidate. These are explicit
preparation operations; verification never invokes Maven or a compiler.

The output contains `baseline/`, `recompiled/`, `candidate-api.json` and a preparation
manifest. A separate `embedded/target/compatibility-reference.json` records the
baseline, candidate and preparation manifest hashes. Retain that reference
independently. Reading hashes from a potentially altered bundle's own manifest
would not establish which bytes were originally approved.

To use an already frozen baseline, add `--baseline PATH` and `--baseline-sha256 HASH`
to preparation, choose a new output directory, and supply the independently retained
baseline hash. The old candidate's source commit remains unchanged. Verification
of a new candidate still requires its own current clean source revision.

## Run the prepared checks

Use the two pins from the independently retained reference:

```sh
compat_baseline_sha=$(python3 -c 'import json; print(json.load(open("embedded/target/compatibility-reference.json"))["baselineManifestSha256"])')
compat_prepared_sha=$(python3 -c 'import json; print(json.load(open("embedded/target/compatibility-reference.json"))["preparedManifestSha256"])')

python3 embedded/compatibility.py \
  --candidate embedded/target/release-candidate/first \
  --prepared embedded/target/compatibility \
  --baseline-sha256 "$compat_baseline_sha" \
  --prepared-sha256 "$compat_prepared_sha" \
  --report embedded/target/compatibility-report.json

python3 embedded/test_compatibility.py
```

On Windows read the two reference values and pass them as literal arguments using
your shell's syntax. Reports belong outside the frozen candidate and evidence
directories. A failed check exits nonzero; do not treat an earlier report as the
result of that attempt. No report changes the immutable candidate manifest or
constitutes release approval.

## What is checked

The API inventory comes from the actual binary, including nested types, public and
protected declarations, generic types, exceptions, constructors, descriptors,
constants and declaration order. Record accessors and enum constants retain their
order. Exposed types must be supported embedded types or `java.*` types. Other
public packages shipped inside the JAR do not become supported APIs.

The first checker is deliberately conservative: any API inventory difference or
dependency-byte change stops qualification for classification. It does not decide
that every additive change is safe, or provide an override that silently approves
breaking changes. The [accepted policy](../../docs/design/embedded-release.md#version-and-upgrade-policy)
requires compatible patches and migration guidance for breaking minor releases.
Broader dependency changes need explicit requalification before this gate evolves.

The [consumer](compatibility/CompatibilityProbe.java) contains fixed configuration,
inputs and literal expectations. Its baseline combines mapped ordinary data,
tracked source progress, an active fact, a tombstone and retirement floors. Both
the old bytecode and separately recompiled source run against candidate libraries
only, using different copies of the baseline store. They check:

- Recovered version-seven values, exact totals, status and subscription baseline
  before any input can recreate or repair state.
- Original publication and watermark receipts, current-version retirement retries,
  no resurrection, and rejection below the retention floor.
- Tombstones retaining capacity, retirement reclaiming it, retrying the exact
  rejected input and continuing publications/controls through version thirteen.

The original store and all frozen evidence are checked again after execution.
This is directional, orderly SQLite recovery for this finite profile. It adds no
downgrade, arbitrary configuration, power-loss or distributed-transaction promise.
Earlier crash qualification remains in the [qualification report](qualification.md).

Negative checks alter API evidence, hashes, classes, source and store files,
including attempts to reseal local manifests. A semantic negative also runs the
consumer against valid but unexpected continued state and requires the literal
baseline assertion to fail. Hash agreement alone is not semantic verification.

Keep generated class/store bundles out of Git. For the first approved public
release, retain the baseline as a release asset and commit its small manifest/hash
reference as part of the release procedure. Current local references are
qualification evidence, not signed attestations or public compatibility promises.
