# Versioned documentation inputs

This directory prepares the content that the website will render as numbered
editions. The catalogue identifies published artifacts separately from the state
of their documentation. All editions currently remain incomplete, and
`latestComplete` is deliberately unset.

The 0.1.4 edition contains service and embedded tutorials, runnable browser/Java
examples, configuration-profile guidance and detailed runtime references. Its
[current-edition qualification record](qualification.md) covers reader paths,
prepared-example execution and independent technical review. Contributor designs
and qualification evidence remain pinned source links.

The preview uses an unpublished 0.1.4 combined candidate. Its Javadoc now receives
and verifies the release version during preparation. The downloaded CI candidate
passed the complete release and fourteen-case HA checks in
[validation run 48579791954](https://github.com/sproates/zooglass/actions/runs/48579791954).
Its CI merge source has the same Git tree as reviewed implementation `f47f876`;
it remains a preview candidate, not a public release.

Published 0.1.0–0.1.3 now have retrospective embedded-only guides, with exact setup
coordinates, shared historical references and a separate 0.1.3 registration chapter.
The [historical audit](historical/qualification.md) records source comparisons,
example execution and known original-Javadoc inconsistencies. Public delivery,
activation and final preview approval remain open; no edition is marked complete.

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
