# Publish the reviewed embedded library

This procedure promotes a fixed signed candidate. It does not rebuild the library.
[Embedded 0.1.3](https://github.com/sproates/zooglass/releases/tag/embedded-v0.1.3) is published to Central as
`io.zooglass:zooglass-embedded:0.1.3`; its [release notes](release-notes-0.1.3.md)
record qualification and publication status. Publisher readiness, staging
and publication need separate approval for each release.

Use the [candidate](release.md) and [compatibility](compatibility.md) procedures first.
Keep their source checkout at the recorded commit throughout qualification. The
supported profile and upgrade policy are in the [release design](../../docs/design/embedded-release.md).

## Establish readiness

Before signing a real release, record:

- Verified Central Portal access to `io.zooglass`, accepted publisher terms and
  availability of the proposed version and `embedded-vVERSION` tag.
- The approved signing key's full primary fingerprint, published public key,
  custody and recovery arrangements. A rehearsal key is never a release identity.
- A dated dependency/security review, disposition of findings, passing source CI,
  independent review and release notes describing the qualified profile and limits.
- Candidate, baseline and preparation manifest hashes obtained independently of
  the evidence being checked. Keep large baselines as release assets, not in Git.

These are maintainer decisions and records, not facts inferred from a successful
script. No publisher account, key or namespace is created by these commands.

Commands below run from `zooglass/`. They require Python 3, Java 25, the repository
Maven wrapper and GnuPG. Local qualification used GnuPG 2.5.24; record and qualify
any different signing tool version. Dependency resolution uses the pinned Maven
Dependency Plugin 3.9.0. There is no publish-on-tag or credential-bearing CI job.

## Freeze and inspect the signed candidate

Set `candidate`, `second`, `compatibility`, `baseline_sha`, `prepared_sha` from
explicit preparation. Set `signing_home` to the approved GPG home and `fingerprint`
to its independently checked full uppercase primary fingerprint. Use a new `bundle`
directory outside those inputs.

```sh
python3 embedded/release_bundle.py freeze \
  --candidate "$candidate" --second-candidate "$second" \
  --prepared "$compatibility" --baseline-sha256 "$baseline_sha" \
  --prepared-sha256 "$prepared_sha" \
  --release-notes embedded/release-notes-0.1.0.md \
  --output "$bundle" --signing-home "$signing_home" \
  --primary-fingerprint "$fingerprint"
```

This repeats candidate, reproducibility and compatibility verification before
signing the exact four JAR/POM payloads. The Maven ZIP contains those payloads,
ASCII signatures and MD5/SHA-1/SHA-256/SHA-512 checksums. The separate final manifest
binds the ZIP, public key, release notes and small qualification reports. No private
key or credentials belong in the bundle. Review its notes, Javadoc, inventory and
source identity, then retain `manifest_sha` and `bundle_sha` independently.

```sh
python3 embedded/release_bundle.py verify --directory "$bundle" \
  --manifest-sha256 "$manifest_sha" --public-keyring "$public_key" \
  --primary-fingerprint "$fingerprint"
```

The public key must match the frozen export. Verification checks real GPG status
and the primary fingerprint, including signatures made by a signing subkey.
Changed bytes, signatures or notes require a new bundle and new approval.

## Stage, then qualify the specific deployment

Only after staging approval, provide a Central user token through
`ZOOGLASS_CENTRAL_TOKEN`. It is the base64 encoding of the Portal token username,
a colon and token password. Supply it through your local secret manager/environment;
do not put it in shell command arguments, Git, screenshots or retained logs.

The HTTP client identifies itself as `ZooGlass-release` on publisher and download
requests. Central can reject requests without a User-Agent before authentication;
a 403 alone does not establish that a token is invalid. Transport-only tooling
updates can send an existing verified bundle without rebuilding or changing its
recorded source. Record the tooling commit separately from the candidate commit.

Use one persistent, new journal directory for this bundle. Retain it across retries.
The common arguments are repeated here so the approval boundary is visible:

```sh
python3 embedded/publish.py --bundle "$bundle" \
  --bundle-manifest-sha256 "$manifest_sha" --keyring "$public_key" \
  --fingerprint "$fingerprint" --journal "$journal" \
  stage --approved-bundle-sha256 "$bundle_sha"
```

Upload is always `USER_MANAGED`. Save the deployment ID. Use the same common
arguments with `status` until the deployment is `VALIDATED`; stop on `FAILED`.
Status polling does not repeat the upload. Download verification always names this
specific deployment, never the aggregate validated-deployments endpoint.

Central may return an empty `purls` list in `PUBLISHING` or `PUBLISHED` status.
The publisher retains that response after checking the deployment ID and name;
wrong nonempty coordinates still fail. Empty coordinates do not permit promotion
from `VALIDATED`. Status alone does not verify released bytes: the signed-bundle
comparison and public downloaded-consumer checks remain required.

```sh
python3 embedded/prepare_remote_consumer.py --candidate "$candidate" \
  --bundle "$bundle" --bundle-manifest-sha256 "$manifest_sha" \
  --keyring "$public_key" --fingerprint "$fingerprint" \
  --phase staged --deployment-id "$deployment_id" \
  --seed "$HOME/.m2/repository" --output "$staged"
```

Preparation downloads every signed bundle entry and requires exact bytes. Maven
resolves the published POM and transitive dependencies into a fresh repository;
the optional seed excludes all `io.zooglass` artifacts. A loopback gateway forwards
only approved release paths to the specific deployment, checks every response and
passes no publisher token to Maven. Other dependencies resolve normally from Central.
The proof records the upstream source; the gateway is not an alternative publisher.

Retain `remote_sha` from the new sibling `-reference.json`, then verify offline:

```sh
python3 embedded/remote_consumer.py --candidate "$candidate" \
  --bundle "$bundle" --bundle-manifest-sha256 "$manifest_sha" \
  --keyring "$public_key" --fingerprint "$fingerprint" \
  --prepared "$staged" --prepared-sha256 "$remote_sha" --report "$staged_report"
```

This runs the ten retained consumer checks against the remotely resolved libraries.
It never builds or downloads. Retain the report hash as `staged_report_sha` for approval.

## Approve and promote

Present the version, commit, final manifest and ZIP hashes, deployment ID, signing
fingerprint, supported profile, release notes and pinned staged report for explicit
publication approval. A merged PR or successful staging is not that approval.

With the same common `publish.py` arguments, run:

```sh
# Append this subcommand to the common arguments shown above.
promote --approved-bundle-sha256 "$bundle_sha" \
  --approved-deployment-id "$deployment_id" \
  --staged-report "$staged_report" --staged-report-sha256 "$staged_report_sha"
```

Promotion requires `VALIDATED`, the matching deployment identity and a real staged
consumer report. Local fixture reports are refused. Nothing is rebuilt or re-signed.

After status reaches `PUBLISHED`, repeat remote preparation with `--phase published`,
no deployment ID and a new output directory, then run offline verification again.
This uses only public Central for the release artifacts and a new isolated Maven
repository. Unset the publisher token; public downloads do not use it.

For propagation delays, allow at most six attempts over 30 minutes, five minutes
apart. Retry only preparation after a confirmed 404, using a new output directory;
retain the failure evidence. Stop on other failures or exhausted attempts. Never
upload or promote again to fix propagation. A failed consumer or byte comparison
stops the announcement and requires investigation.

Only after the published consumer passes, create the approved GitHub Release and
its tag at the recorded source commit. Attach the final manifest, ZIP, public key,
reports and frozen compatibility baseline; commit a small evidence index with
origin commit, SHA-256 and download URLs. Recheck downloaded assets against that
index. This creates the baseline for the next version. Website publication needs
its own approval. Until these steps succeed, report publication as pending.

## Recover without duplicate publication

The journal writes an exclusive intent before each mutation. A timeout or missing
upload response may mean Central accepted it. Do not start another journal to retry.
Find the deployment in the Portal using the recorded full bundle-hash name, then
use `reconcile --deployment-id ID` with the same common arguments. It checks the
name and coordinates before adopting the ID; ambiguity needs manual investigation.

After an interrupted publish or drop, use `status` and the Portal to establish the
outcome. The tool refuses to repeat that mutation automatically. A leftover `.lock`
may be removed only after confirming the original process has stopped and recording
what happened. Retain all intent/result files; never edit them to make a retry pass.

Use `drop` only for a confirmed `VALIDATED` or `FAILED` unpublished deployment,
after approval to discard it. Retain diagnostic evidence first. Published versions
are immutable: correct the notes/recommendation and release a new version instead
of replacing bytes at the same coordinate.

## Rehearse without publisher access

`prepare_signing_fixture.py` explicitly creates disposable signatures for unit
verification. `prepare_publication_rehearsal.py` additionally signs the real prepared
candidate with a temporary test key, serves it locally and resolves separate staged
and public consumer fixtures. It accepts the candidate/second/prepared/pins/notes,
seed and a new output path. The temporary private key is destroyed after signing.

Run `test_release_bundle.py`, `test_central.py`, `test_publish.py`,
`test_remote_consumer.py` and `test_publication_rehearsal.py` against those prepared
outputs. Set `ZOOGLASS_SIGNING_FIXTURE`, `ZOOGLASS_RELEASE_CANDIDATE` and
`ZOOGLASS_PUBLICATION_REHEARSAL` when using non-default locations. Tests never create
keys, build, resolve dependencies or contact Central. Fixture reports explicitly
say `fixture-passed`; they do not establish publisher readiness or qualify promotion.

Protocol references checked 7 December 2026:
[Central requirements](https://central.sonatype.org/publish/requirements/) and
[manual publisher API](https://central.sonatype.org/publish/publish-portal-api/).
