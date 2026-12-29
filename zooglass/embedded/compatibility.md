# Qualify an embedded candidate against frozen evidence

Packaging checks that a release contains the intended bytes. Compatibility checks
whether an existing application and stored state still work with those bytes.
This procedure keeps the baseline separate from the candidate, runs the baseline's
unchanged bytecode, and separately compiles its original source against the candidate.

Verification reports `published-release-baseline` and `publishedReleaseCompatibility: true`
only when the baseline manifest hash matches exactly one record in
[embedded releases](releases/) or [coordinated baselines](coordinated-baselines/)
and the Maven coordinates and source commit agree. The
[predecessor policy](../releases/published_baseline.py) selects the required release
for each coordinated candidate.

A self-comparison remains `first-release-self-baseline`. Other unrecognised
baselines remain `candidate-comparison`. Neither establishes published compatibility.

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

The checker remains conservative: unclassified API differences and every dependency-byte
change stop qualification. The registration classification permits the 0.1.2-to-0.1.3
addition of `EmbeddedRuntime.registerView(String)` and the complete
`ViewRegistrationResult` enum (`REGISTERED`, `UNCHANGED`, `CONFLICT`, in that order).
It requires the published 0.1.2 baseline pin and candidate version 0.1.3. Removing
precisely those additions must leave every previous declaration unchanged; extra
methods, enum changes or unrelated API changes are refused. This adds a new enum,
not constants to an existing enum that callers may switch over.

For the 0.1.6 candidate against the published 0.1.5 pin, the
[output classifier](output_compatibility.py) checks the [exact added signatures](output-api.json).
Only the three factory/access methods and the complete `EmbeddedOutput` family
are admitted. Removing them must restore the previous API verbatim. This
does not select a release date or publish a library.

These checks apply only to the specified transitions. The old
binary, separately compiled source and SQLite probes still run, and signing repeats
the same verification. The [accepted policy](../../docs/design/embedded-release.md#version-and-upgrade-policy)
requires compatible patches and migration guidance for breaking minor releases.
Broader API or dependency changes need their own explicit assessment.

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

Keep generated class/store bundles out of Git. Retain each released baseline as a
release asset and commit its small manifest/hash reference. Local candidate evidence
alone is not a public release or a signed attestation. Qualification is directional
and limited to the checked contracts; it does not promise arbitrary upgrades.
