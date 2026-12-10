# Versioned website documentation

Status: accepted in [PR #317](https://github.com/sproates/zooglass/pull/317),
9 December 2026. The [catalogue/export foundation](../publishing/README.md) is being
implemented. This design does not change the live website.

## Purpose

Someone adopting ZooGlass should be able to choose their version and find everything
needed to run the service or embed the library. They should not have to assemble an
operating guide from design papers, repository examples and API comments.

Add Documentation to the website navigation. Keep the existing product pages and
integration introductions, linking them to detailed, version-specific guides.
Host Javadoc on zooglass.io alongside the embedded guides; retain javadoc.io links
as an alternative. Publishing documentation becomes part of completing a release.

## Versions and provenance

The published tags currently identify embedded releases, from `embedded-v0.1.0`
to `embedded-v0.1.3`. There is no equivalent standalone release tag series. Calling
the service “0.1.3” would therefore imply a packaging contract we have not established.

New releases use one ZooGlass version and source commit for both the service and
embedded library, following the [coordinated release process](service-releases.md).
Establish that release machinery before implementing the documentation catalogue.
The first combined version is provisionally 0.1.4, subject to compatibility review.

A committed catalogue is keyed by release version. It records release date, available
distributions, artifact identities and SHA-256, common source commit, guide source
revision, documentation revision and documentation content bundle digest. Embedded
metadata includes Maven coordinates and the published Javadoc URL/hash; service
metadata includes the GitHub executable JAR download. Builds resolve pinned inputs,
never a moving `main` branch. One latest-complete pointer selects the combined edition.

Backfill embedded 0.1.0–0.1.3 from their release source and published Javadoc. Mark
these editions embedded-only. Newly written historical guides must be checked against
that version and identified as retrospective documentation. Service documentation
starts at the first combined release; historical editions explain that no service
release exists and offer an explicitly labelled link to the current service guide.
Do not silently switch versions or invent historical service artifacts.

A combined edition is complete only when both sections and references are audited.
Historical embedded-only editions are complete when their embedded material is
audited. Before the first combined edition is ready, the overview can show these
historical editions and label the latest embedded-only edition clearly; it must not
present it as a completed combined release. First-launch preview includes the first
combined edition before any new official latest promotion.

## Reader experience

Proposed routes:

```text
/documentation/                         choose latest or a numbered release
/documentation/0.1.4/                    edition overview and distribution choice
/documentation/0.1.4/service/            service manual and download
/documentation/0.1.4/embedded/           embedded guide
/documentation/0.1.4/embedded/api/       hosted Javadoc
/documentation/latest/                  latest complete combined edition
/documentation/0.1.3/                    historical embedded-only edition
```

A visible header shows the resolved version, service/embedded profile and version
selector on every guide page, including mobile. Numbered URLs remain shareable.
Latest is a navigation alias, not a second set of content with ambiguous provenance.
It advances only to a stable, verified, completely deployed edition. Use numbered
canonical URLs and keep preview pages out of indexing.

Switching versions preserves the topic when it exists. Otherwise show the selected
edition's overview with a clear “this topic is unavailable in this version” notice.
Never silently return the reader to latest. Use stable topic IDs rather than matching
titles. Old editions have a modest notice and a link to latest, without suggesting
that every previous release has a maintenance commitment.

Guides use a sidebar, breadcrumbs, page contents and previous/next links. Navigation
works without JavaScript; enhanced switching and search can use small scripts.
Search is scoped to the selected edition and labels every result with its profile.
Code samples fit narrow screens with horizontal scrolling. Keyboard navigation,
visible focus, sensible heading order and labelled controls are acceptance criteria.

Javadoc retains its generated navigation, search and relative links. Serve it as
ordinary pages on our site, not a remote iframe. Add a small, deterministic website
header with version/profile switching and a return-to-guide link to each rendered
API HTML page. Preserve the original Javadoc JAR unchanged and record the rendering
transform separately. Validate deep API links, member anchors, search, styles and
scripts after transformation; injection must understand the generated HTML structure.
Do not add third-party analytics from javadoc.io.

## Historical content and current navigation

An edition preserves its technical content, examples, original Javadoc artifact and
source provenance. Its content bundle hash identifies those inputs. The website
navigation is generated separately from the current release catalogue.
When a release is added, rebuild the lightweight navigation and status labels on
older guide and API pages so readers can immediately select it. Render those controls
as ordinary HTML links, including the no-JavaScript path; do not require a remote
lookup or client script to discover newer editions.

Changing version choices or an older-version notice is not a correction to historical
product documentation. Keep the content bundles unchanged and record the renderer,
Javadoc presentation transform and catalogue revision in the website deployment.
Final rendered-page hashes identify that deployment, not the immutable edition
content. This permits updated navigation while preserving verifiable historical
instructions and the original Javadoc JAR. Factual changes to an edition's content
still require the dated correction process below.

Test this distinction by adding a newer release and rebuilding: old guide/API pages
must offer the new version with JavaScript disabled, while their historical content,
examples and original Javadoc hashes remain unchanged. Separately test a missing-topic
switch and a recorded content correction. Compare content independently of generated
navigation; do not exempt arbitrary page changes from validation.

## Documentation contents

The service and embedded sections share explanations where their contracts match.
Their examples and lifecycle instructions remain profile-specific. A shared chapter
must identify applicability rather than implying that service features are library APIs.

| Area                | Standalone service                                                                                                            | Embedded library                                                                                                        |
| ------------------- | ----------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| First success       | Prerequisites, obtain/build the pinned service, minimal configuration, start, publish, read, stop                             | Maven dependency, Java requirements, complete runnable application, open, publish, read, close                          |
| Lifecycle           | Process ownership, signals, graceful shutdown, restart, persistent state and deployment examples                              | Application ownership, resource closure, exceptions, thread ownership, persistence and reopen                           |
| Configuration       | Complete schema and runtime/deployment choices                                                                                | Same behavioural choices where supported, options API and supported storage/profile constraints                         |
| Inputs              | Publication protocol, receipts, identity, retries, mapping, Kafka and RabbitMQ guides                                         | Publication methods, acknowledgement decisions, source adapters/application ownership, progress and retirement controls |
| Views               | Snapshots, subscriptions, resynchronisation, dynamic registration and access                                                  | Snapshots, bounded pull subscriptions, registration and recovery of application-owned catalogue                         |
| Browser integration | Runnable browser example, initial snapshot, updates, reconnect, gaps, slow consumers, authentication and transport setup      | Application-owned HTTP/WebSocket bridge explained as application code, with a verified minimal example                  |
| Operations          | Health/readiness interfaces actually provided, logs, monitoring, storage, backup/restore, capacity, security, HA and failover | Logging integration, exceptions, capacity, local SQLite ownership, recovery, application monitoring                     |
| Reference           | Configuration fields, protocols, receipt/outcome tables and troubleshooting                                                   | Hosted Javadoc, configuration reference, outcomes, troubleshooting and migration notes                                  |

Explain the event/source/entity/view model before asking readers to choose strategies.
Use a continuing orders-and-payments example, with smaller examples for facts,
corrections and deployment choices. Tutorials should produce an observable result at
each step and explain what it means. Separate tutorial, explanation, how-to and
reference pages so detailed coverage does not become a single enormous document.

### Configuration modes and strategies

Build a coverage inventory from the configuration parser, strategy implementations,
validation rules and tests at the selected source revision. Existing guides seed
this inventory; they are not proof that it is exhaustive.

Cover source identity and sequencing; entity mapping; field selection and source
priority; facts, corrections, withdrawals and aggregation; readiness and required
contributions; freshness; progress and watermarks; duplicate retention and replay;
bounds and capacity; delivery and coalescing; storage and recovery; access control;
registration; standalone/protected/HA deployment; and applicable execution options.
Also distinguish raw runtime configuration from authored templates, expansion and
offline inspection. Workbench run modes are separate from runtime configuration;
link to their version-pinned guide rather than describing them as service modes.

For each supported choice explain the problem it solves, when to choose it, exact
field and accepted values, defaults, units, boundaries, a complete valid example,
observable outcomes, interactions and failure/recovery behaviour. Show incompatible
combinations and service/embedded applicability beside the relevant choice. Do not
present planned strategies or unsupported combinations as available settings.

## Sources and ownership

Keep authoritative technical guides, examples and the coverage inventory in the
core repository. Keep website layout, navigation and rendering in the website
repository. Introduce a documentation export manifest in core that explicitly lists
content and assets; avoid copying the whole repository or exposing internal build
files. Shared configuration content is maintained once and composed into each profile.

Existing source material includes:

- [Service entry point](../../zooglass/README.md), configuration, publication,
  progress, storage, access, HA and logging guides under `zooglass/docs/`.
- [Embedded guide](../../zooglass/embedded/integration-guide.md), embedded README,
  examples, release notes and API source comments.
- [Configuration reference](../../zooglass/docs/configuration.md), authoring and
  inspection guides, plus parser/strategy tests for completeness.
- Adapter guides and runnable examples in the core repository; inspect their
  compatibility with each historical edition before including their instructions.

The current website is a small Python static build. Extend it with a cohesive docs
renderer, explicit catalogue and shared layout rather than introducing a separate
application framework. Choose and pin a Markdown renderer during implementation;
use explicit rules for local links, code blocks, tables, diagrams and escaping.
No runtime dependency on GitHub or Maven Central is needed to browse published docs.

## Release publication

An approved content bundle is immutable across publication. Its retained candidate
metadata and preview plan describe preparation, not the release's current availability.
Keep publication timestamps, verified public distribution evidence and numbered-site
activation in a separately pinned catalogue/activation record joined by the original
bundle hash. Do not export a replacement ZIP merely to change those status fields.
The renderer must validate that publication record before exposing released/download
labels; the current preview receipt does not provide that authority.

1. Before release, prepare guides against the exact release source. Validate the
   configuration inventory, examples, cross-links and candidate Javadoc. Produce
   a complete preview and a manifest of inputs and hashes.
2. Once the library artifact is public, fetch its Javadoc JAR and
   check its hash against release evidence. A mismatch blocks documentation promotion.
   Extract with bounded size/count and reject absolute paths, traversal and symlinks.
3. Build a versioned documentation bundle from pinned sources. Include provenance
   and a file inventory; retain the bundle as a release asset, outside Git history.
4. A website update consumes that immutable bundle, adds the catalogue entry and
   creates a preview. It preserves previous edition content while refreshing catalogue-derived
   navigation on every edition. Publishing
   follows the site's normal authorisation process; a release request does not
   silently bypass preview requirements.
5. Verify deployed numbered pages, API deep links and hashes. Advance latest only
   after both public distributions also pass the combined release gate. Follow the
   companion release design's ordered, resumable website/GitHub pointer promotion.
   Record website revision and deployed edition in release closeout evidence.

Make these steps a scripted, resumable release operation, not a checklist of manual
copying. A failed website build does not require republishing the Maven artifact.
Keep partial publication recorded per distribution and documentation stage; leave latest
on the preceding complete edition, fix the fault and retry only the documentation
stage. Stage and activate the site atomically; test this against the actual hosting
workflow before claiming atomic publication. Rollback restores the prior catalogue
and deployment without deleting the newly published artifact or earlier docs.

Numbered editions pin product behaviour. Factual corrections may be made through
review with a dated documentation revision and preserved prior bundle; they must
not silently add features from later releases. Generated API documentation remains
traceable to the published JAR. API comment changes ship in a new library release.

## Delivery and acceptance

0. **Coordinated release foundation:** establish shared versioning, GitHub release
   packaging and downloaded-artifact qualification before the catalogue. Prepare
   the first candidate; public release waits for its matching documentation.
1. **Catalogue and preview foundation:** verify embedded historical inputs and
   the first combined candidate; implement version routing, profile navigation, header and
   Javadoc import using published 0.1.3 and the combined candidate. Preview includes real content, not empty page shells.
2. **Complete current edition:** write the service and embedded manuals and the
   configuration coverage inventory. Independently review technical accuracy and
   have a fresh reader follow both first-success paths and browser examples.
3. **Historical editions:** audit and publish prepared previews for embedded-only 0.1.0–0.1.3,
   with historical APIs/configuration checked and unavailable-topic switching tested.
4. **Release integration and publication:** automate export, validation, resume,
   website promotion and closeout. Exercise missing/mismatched artifacts, interrupted
   deployment, rollback and preserved old content with updated navigation. Present the complete website
   preview before requesting live publication.

Acceptance includes no broken internal links or fragments; no accidental links to
latest within historical technical content (the explicit latest navigation is intentional); a visible version on every guide/API page;
version-correct copyable commands and configurations; unchanged original Javadoc
hashes; documented transforms; accessible mobile navigation; and evidence that an
old edition retains its content unless a recorded correction is made, while its
version choices reflect the current catalogue.
Examples use prepared release artifacts, with build preparation separate from tests.
Link checks run offline against the built site. Live publication adds targeted HTTP
checks, not a second full runtime qualification campaign.

The remaining implementation decisions are the renderer, exact export schema and
hosting activation mechanism. These need a small technical spike within the first
increment. Shared release numbering is defined in the companion release design. Neither
design promises maintenance support for every historical version.

### Immutable handoff and publication activation

The complete original documentation handoff is a versioned release asset. Its
edition ZIPs retain preparation-time metadata. A separately pinned activation
record joins those bytes to verified public Central and GitHub evidence, the
reviewed renderer and a full-handoff reader qualification. Numbered deployment,
latest deployment and final pointer verification are subsequent observations;
their unknown future identifiers never enter the immutable content hashes.

A later combined release retains prior combined editions through a pinned previous
activation. The new record carries each prior edition's original publication
identity and exact bundle entry; it does not relabel old content as the new release
or recursively embed every old activation. Historical embedded-only editions keep
their original product identity. All previous editions must remain present.

The production Pages tooling must first be qualified against actual successful,
failed and rollback deployments in an isolated repository. Mocked contract tests
cannot satisfy that gate. The website workflow performs deployment; the core CLI
verifies public bytes and observed deployment identities. Only after numbered
verification and reviewed approval may website latest advance, followed by GitHub
latest and final closeout. This implementation does not itself authorise a live
publication or infer visual acceptance.
