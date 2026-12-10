# Prepare an unsigned embedded release candidate

[Embedded 0.1.3](https://github.com/sproates/zooglass/releases/tag/embedded-v0.1.3) is published to Maven Central
as `io.zooglass:zooglass-embedded:0.1.3`. This guide prepares future candidates;
use a new version for a new release. The `0.1.0` commands below retain the first-release example.

Candidate packaging produces a plain library, standalone POM, matching sources
and public API Javadoc. It does not sign, upload or publish anything. The separate
[compatibility procedure](compatibility.md) qualifies frozen consumers and stores;
the [publication procedure](publication.md) covers signing and controlled promotion
under the [accepted release design](../../docs/design/embedded-release.md).

Use Java 25 and the repository's Maven wrapper. Preparation requires a clean,
committed checkout so the result identifies a fixed source revision. Commit your
changes first; generated files belong under the ignored `embedded/target/` directory.
The existing [local proof](README.md#prepare-and-verify) remains available for
ordinary development and does not require a release version.

## Build and compare explicitly

From `zooglass/`, choose a new output directory:

```sh
python3 embedded/prepare_release.py --version 0.1.0 \
  --seed "$HOME/.m2/repository" --output embedded/target/release
```

The command prepares two clean checkouts of the same commit and builds them
serially. It assembles each library from the approved production class inventory,
checks service/classifier byte equality, resolves each application's own POM and
generates Javadoc with documentation checks enabled. It compares the four unsigned
payloads byte for byte. A mismatched version, stale build or differing payload
fails preparation. Preparing a candidate does not publish it or replace an existing
Central version.

Javadoc preparation substitutes the validated release version into the two explicit
`@ZOOGLASS_RELEASE_VERSION@` slots in a temporary copy of `package-info.java`.
The checkout and exact-source archive remain unchanged; historical API statements
such as “since 0.1.3” are not substituted. Candidate verification independently
checks the rendered setup version and Maven coordinates against the manifest,
so recomputing archive hashes cannot admit stale setup instructions. Verification
does not regenerate Javadoc; full documentation content is still reviewed separately.

The seed supplies cached external Maven dependencies. Preparation may resolve
missing dependencies; add `--offline` when the seed is complete and
network access is unwanted. Tests and verification never invoke a build or fetch
missing artifacts on your behalf. A failed preparation should be diagnosed before
retrying in a new output directory.

## Verify the retained outputs

```sh
python3 embedded/release.py embedded/target/release/first \
  --compare embedded/target/release/second

python3 embedded/verify.py --prepared embedded/target/release/first/proof \
  --inputs embedded/target/release/first/inputs

ZOOGLASS_RELEASE_CANDIDATE=embedded/target/release/first \
  python3 embedded/test_release.py
```

On Windows set `ZOOGLASS_RELEASE_CANDIDATE` in your shell before the final command.
Run verification from the same source commit used for preparation. Changing the
source invalidates that candidate's source identity; reprepare after an amendment.
An unsigned manifest is an integrity record, not a cryptographic attestation or
publication approval.

Each candidate retains:

| Path | Purpose |
| --- | --- |
| `payload/` | Versioned binary JAR, POM, sources JAR and Javadoc JAR. These are the unsigned distributable files. |
| `inputs/` | Service and runtime JARs from that clean build, retained for class/dependency parity checks. These are not embedded release payloads. |
| `proof/` | Independently resolved libraries, prepared consumer classes and input fingerprints. Verification runs the orders, progress and facts walkthroughs against these outputs. |
| `manifest.json` | Source identity, input and payload hashes, tool versions, dependency hashes and explicit pending qualification/publication status. |

The parent directory also records the two-build comparison. Only unsigned payload
bytes are expected to match; container hashes of the separate service builds are
retained as provenance and may differ. The supported Javadoc covers
`io.zooglass.embedded`; implementation sources in the sources JAR are not additional
supported APIs. Open the extracted Javadoc's `index.html` to browse it locally.

## What remains before publication

This slice proves candidate assembly and exact consumption, not compatibility
with a previous public version. The [compatibility checks](compatibility.md) establish a first-release self-baseline
and compare frozen consumers and stores. They explicitly distinguish candidate
comparisons from historical release evidence. Publisher namespace access, signing,
manual staging and approval of the exact signed bundle remain separate gates.
No credentials are needed by these commands. Keep candidates outside Git history;
retain selected evidence as release assets only when publication is authorised.
