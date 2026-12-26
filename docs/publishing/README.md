# Versioned documentation inputs

The [checked catalogue](catalogue.json) is a historical preview fixture.
For a new release start from the retained handoff inputs for the last
published edition. The website selects Latest separately during activation.

## Add a browser edition

From 0.1.5 the service guide includes the [browser client](../../zooglass/docs/service/browser-client.md)
as well as the direct WebSocket example. Start with the verified coordinated
candidate and its separate browser transfer. Take the browser manifest SHA-256
from the independently retained release reference. Use the previous edition's
reviewed plan and pin the commit containing the new manuals.

```sh
python3 docs/publishing/browser_edition.py --candidate "$candidate" \
  --browser "$browser" --pin "$browserManifestSha256" \
  --previous-plan "$previousPlan" --guide-commit "$(git rev-parse HEAD)" \
  --output "$work/new"
python3 docs/publishing/prepare.py --catalogue "$work/new/catalogue.json" \
  --version "$version" --candidate "$candidate" --browser "$browser" \
  --output "$work/prepared/$version"
```

Review the generated plan. Append the single new catalogue entry to a copy
of the retained catalogue and save the plan as `plans/<version>.json`.
Update the catalogue hash and append the plan path, hash, prepared directory
and reviewed source references in the handoff request. Preserve all previous
inputs and compare their exported hashes with the published bundles.

Export substitutes `{{version}}` in the new edition's Markdown with its exact
version. Preparation verifies the ZIP and npm tarball. Only their names and
hashes travel in the bundle. Admission checks those hashes against the signed
release. Preview does not publish downloads or move Latest.

## Original preview fixture

The 0.1.4 edition contains service and embedded tutorials, runnable browser/Java
examples, configuration-profile guidance and detailed runtime references. Its
[current-edition qualification record](qualification.md) covers reader paths,
prepared-example execution and independent technical review. Contributor designs
and qualification evidence remain pinned source links.

The original preview used an unpublished 0.1.4 combined candidate. Its Javadoc now receives
and verifies the release version during preparation. The downloaded CI candidate
passed the complete release and fourteen-case HA checks in
[validation run 48579791954](https://github.com/sproates/zooglass/actions/runs/48579791954).
Its CI merge source has the same Git tree as reviewed implementation `f47f876`;
it remains a preview candidate, not a public release.

Published 0.1.0–0.1.3 now have retrospective embedded-only guides, with exact setup
coordinates, shared historical references and a separate 0.1.3 registration chapter.
The [historical audit](historical/qualification.md) records source comparisons,
example execution and known original-Javadoc inconsistencies. The fixture keeps every edition in preview.

## Provenance

The [catalogue](catalogue.json) records the release source commit, profiles,
coordinates, artifact hashes and pinned evidence. Published editions 0.1.0–0.1.3
are embedded-only; none has a service download. The candidate entry has local
prepared-artifact paths instead of public download URLs and cannot become latest.

On 10 December 2026, the four published tags were resolved to their commits. Their
GitHub candidate and public-consumer evidence was downloaded and checked against
GitHub's asset hashes. Each public report names that candidate and its payload.
All sixteen Maven payload files were downloaded from Maven Central and matched
those hashes. Javadoc contains both its index and the embedded package page.

| Edition | Product source | Available distribution |
| --- | --- | --- |
| 0.1.0 | `5ca59abfc7fcdf526a12cb38f3e52994c79b402c` | Embedded |
| 0.1.1 | `48552c7f6f6f0c514adf4b0b6404ead8426d555f` | Embedded |
| 0.1.2 | `101f223b2e93a73e93cff1bcddd71f031cc795cc` | Embedded |
| 0.1.3 | `44dfe50d859958da000d8db57f4e632764468f58` | Embedded |
| 0.1.4 preview candidate | `4c37cc30563a71e771474c00905246740a358a37` | Service and embedded; unpublished |

The original Javadoc JAR is copied without modification. Preparation checks its
inventory, bounded size and paths before it can reach a renderer. The export plan
separately pins the guide source commit and documentation revision. A guide source
that differs from the product source must explicitly be marked retrospective.
Future corrections need a new documentation revision and preserved prior bundle.
Artifact checks establish provenance; they do not replace review of the manuals.

## Prepare, then export offline

From the repository root, prepare a published edition's pinned evidence and Javadoc:

```sh
python3 docs/publishing/prepare.py --version 0.1.3 \
  --output docs/publishing/target/inputs-0.1.3
```

This is the explicit download step. To use files already downloaded from that
release, supply `--cache PATH_TO_VERSION_DIRECTORY`. Cache mode is offline and
fails on a missing or changed file; it never falls back to a download. The directory
must contain `candidate.json`, `public-consumer-report.json` and the original
versioned Javadoc JAR.

For the pinned preview candidate, provide its prepared candidate directory:

```sh
python3 docs/publishing/prepare.py --version 0.1.4 \
  --candidate PATH_TO_MATCHING_PREPARED_CANDIDATE \
  --output docs/publishing/target/inputs-0.1.4
```

This consumes the candidate named in the catalogue; it does not build a new one.
Another candidate needs an explicit, reviewed catalogue update. No command here
builds Java, signs artifacts or publishes anything.

Export the explicit topic and asset list from its pinned Git commit:

```sh
python3 docs/publishing/export.py --plan docs/publishing/plans/0.1.3.json \
  --prepared docs/publishing/target/inputs-0.1.3 \
  --output docs/publishing/target/content-0.1.3
```

The output contains `content.zip`, a readable copy of its manifest and `SHA256SUMS`.
Keep the printed bundle hash independently when handing the bundle to the website.
The same committed inputs produce the same bundle bytes. Export reads Git objects,
so uncommitted working-tree changes cannot alter an edition. Only listed files are
included; symlinks, moving source names and unavailable profiles are rejected.
The referenced commits must be available locally; a shallow clone may need them
fetched during preparation before offline export.

Each topic has a stable ID within its profile. Shared chapters are stored once in
the bundle and can appear in both profile navigation trees. The manifest preserves
the original source paths so the renderer can resolve links deliberately. Missing
exported topics must not silently resolve to current `main` or latest content.

## Content and presentation

`content.zip` is the immutable preview content, including the original Javadoc.
It contains no website header or changing version selector. A website deployment
will separately record its renderer, Javadoc presentation transform and catalogue
revision, then generate current navigation around the pinned historical content.
Adding another version must not change an older content bundle's hash.
Documentation completion and bundle-location metadata stay outside the immutable
product identity, avoiding a bundle that would need to contain its own hash.

The initial schema deliberately accepts only unprepared catalogue entries and
preview export plans. Completion, audited manuals and latest promotion are later
admission steps; they cannot be enabled by changing a single status in this file.
Numbered website routes and a complete preview must be reviewed before publication.

Run the fast, offline contracts with:

```sh
python3 -m unittest discover -s docs/publishing -p 'test_*.py'
```

The required CI selection job runs these checks. Publisher-only changes do not
select Java, browser or broker suites.

## Hand off verified bundles to the website

`handoff.py` exports prepared inputs into one immutable, preview-only handoff. It
never downloads artifacts, builds Java, deploys a site or changes `latestComplete`.
Prepare inputs with the existing procedure first. Keep the request file outside
its output and adjacent state paths. Paths in this request are relative to the
request file, including paths to prepared directories:

```json
{
  "format": 1,
  "catalogue": {"path": "catalogue.json", "sha256": "<catalogue-file-sha256>"},
  "editions": [
    {
      "plan": {"path": "plans/0.1.3.json", "sha256": "<plan-file-sha256>"},
      "prepared": "target/prepared-0.1.3",
      "sourceReferences": ["docs/design/fact-revisions.md"]
    }
  ]
}
```

Use actual lowercase SHA-256 values in place of the placeholders. List every
approved contributor source reference explicitly; each must name an ordinary file
at the plan's pinned guide commit. They are links for the website, not additional
exported content or automatic permission to link any repository file.

```sh
python3 docs/publishing/handoff.py --request /path/to/request.json --output /path/to/handoff
```

The output's parent directory must exist. Success prints only the SHA-256 of
`handoff.json`. Transfer that independently retained pin with the handoff directory.
The result contains only `handoff.json` and
`editions/<version>/{content.zip,manifest.json,SHA256SUMS}`. The manifest identifies
product and guide commits, documentation revisions, original Javadoc hashes and
explicit source references. It is not publication or completed-edition evidence.

Requests accept 1–32 distinct editions and at most 200 references per edition.
`requestSha256` hashes canonical UTF-8 JSON (`sort_keys=True`, two-space indentation,
final newline) containing `catalogueSha256` and numerically ordered `editions`, each
with `version`, `planSha256` and sorted `sourceReferences`. Filesystem locations do
not enter this identity. Moving identical inputs does not require new content.

On an interrupted command, rerun the same request/output. Completed editions are
revalidated against prepared evidence and actual pinned Git blobs, then reused.
An incomplete export in the owned work directory is discarded and retried only
when its inventory contains allowed regular export files. Conflicts, symlinks,
unexpected files and changed inputs fail closed. A completed result is verified
without being overwritten or re-exported. The final directory becomes visible by
one same-filesystem rename after verification and filesystem synchronization.

State lives beside the result in `.<name>.pending`, `.<name>.pending.intent.json`
and, during an export, `.<name>.pending.work`. A process crash can leave
`.<name>.lock`; inspect the previous process and state before removing that lock.
Malformed/torn intent or manifest records require inspection, not automatic repair.
The small intent is retained after completion. Never treat partial state as a website
input. This local handoff does not establish atomic remote hosting activation;
website build, deployment verification, rollback and pointer promotion remain
separate stages.
