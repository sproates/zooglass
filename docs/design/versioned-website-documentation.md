# Versioned website documentation

Status: proposed, 9 December 2026. This design does not change the live website.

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

Initially use documentation editions named after embedded releases. Each edition
states “Embedded 0.1.3; service source revision 44dfe50…” and records the full source
commit. The service guide explains how to build or obtain the service from that
revision, with actual prerequisites and commands verified during delivery. Do not
invent a released service download. Future standalone releases can have independent
version identities in the same catalogue, without pretending their numbers match.

A committed catalogue records edition ID, release date, embedded coordinates,
service revision, guide source revision, documentation revision, Javadoc download
URL and SHA-256, and the verified documentation bundle digest. The embedded release
index supplies provenance; the website build must not resolve a moving `main` branch.

Backfill all four existing editions from their release source and published Javadoc
artifacts. Newly written historical guides may explain old behaviour more clearly,
but must be checked against that version. Identify this as retrospective documentation.
Never copy the latest configuration or registration example into an older edition
without checking it. Do not offer an edition as complete until both profiles have
been audited; the rollout may preview 0.1.3 first, but the programme includes 0.1.0–0.1.2.

## Reader experience

Proposed routes:

```text
/documentation/                         choose latest or a numbered edition
/documentation/0.1.3/                    edition overview and profile choice
/documentation/0.1.3/service/            standalone service guide
/documentation/0.1.3/embedded/           embedded library guide
/documentation/0.1.3/embedded/api/       hosted Javadoc
/documentation/latest/                  resolve to the latest complete edition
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

## Documentation contents

The service and embedded sections share explanations where their contracts match.
Their examples and lifecycle instructions remain profile-specific. A shared chapter
must identify applicability rather than implying that service features are library APIs.

| Area | Standalone service | Embedded library |
| --- | --- | --- |
| First success | Prerequisites, obtain/build the pinned service, minimal configuration, start, publish, read, stop | Maven dependency, Java requirements, complete runnable application, open, publish, read, close |
| Lifecycle | Process ownership, signals, graceful shutdown, restart, persistent state and deployment examples | Application ownership, resource closure, exceptions, thread ownership, persistence and reopen |
| Configuration | Complete schema and runtime/deployment choices | Same behavioural choices where supported, options API and supported storage/profile constraints |
| Inputs | Publication protocol, receipts, identity, retries, mapping, Kafka and RabbitMQ guides | Publication methods, acknowledgement decisions, source adapters/application ownership, progress and retirement controls |
| Views | Snapshots, subscriptions, resynchronisation, dynamic registration and access | Snapshots, bounded pull subscriptions, registration and recovery of application-owned catalogue |
| Browser integration | Runnable browser example, initial snapshot, updates, reconnect, gaps, slow consumers, authentication and transport setup | Application-owned HTTP/WebSocket bridge explained as application code, with a verified minimal example |
| Operations | Health/readiness interfaces actually provided, logs, monitoring, storage, backup/restore, capacity, security, HA and failover | Logging integration, exceptions, capacity, local SQLite ownership, recovery, application monitoring |
| Reference | Configuration fields, protocols, receipt/outcome tables and troubleshooting | Hosted Javadoc, configuration reference, outcomes, troubleshooting and migration notes |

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

1. Before release, prepare guides against the exact release source. Validate the
   configuration inventory, examples, cross-links and candidate Javadoc. Produce
   a complete preview and a manifest of inputs and hashes.
2. Once the artifact is publicly available, fetch the published Javadoc JAR and
   check its hash against release evidence. A mismatch blocks documentation promotion.
   Extract with bounded size/count and reject absolute paths, traversal and symlinks.
3. Build a versioned documentation bundle from pinned sources. Include provenance
   and a file inventory; retain the bundle as a release asset, outside Git history.
4. A website update consumes that immutable bundle, adds the catalogue entry and
   creates a preview. It preserves all previously published editions. Publishing
   follows the site's normal authorisation process; a release request does not
   silently bypass preview requirements.
5. Verify deployed numbered pages, API deep links and hashes before updating latest.
   Record website revision and deployed edition in the release closeout evidence.

Make these steps a scripted, resumable release operation, not a checklist of manual
copying. A failed website build does not require republishing the Maven artifact.
Keep the release marked “artifact published; documentation pending”, leave latest
on the preceding complete edition, fix the fault and retry only the documentation
stage. Stage and activate the site atomically; test this against the actual hosting
workflow before claiming atomic publication. Rollback restores the prior catalogue
and deployment without deleting the newly published artifact or earlier docs.

Numbered editions pin product behaviour. Factual corrections may be made through
review with a dated documentation revision and preserved prior bundle; they must
not silently add features from later releases. Generated API documentation remains
traceable to the published JAR. API comment changes ship in a new library release.

## Delivery and acceptance

1. **Catalogue and preview foundation:** verify historical release inputs and
   service mappings; implement version routing, profile navigation, header and
   Javadoc import using 0.1.3. Preview includes real content, not empty page shells.
2. **Complete current edition:** write the service and embedded manuals and the
   configuration coverage inventory. Independently review technical accuracy and
   have a fresh reader follow both first-success paths and browser examples.
3. **Historical editions:** audit and publish prepared previews for 0.1.0–0.1.2,
   with historical APIs/configuration checked and unavailable-topic switching tested.
4. **Release integration and publication:** automate export, validation, resume,
   website promotion and closeout. Exercise missing/mismatched artifacts, interrupted
   deployment, rollback and an unchanged old edition. Present the complete website
   preview before requesting live publication.

Acceptance includes no broken internal links or fragments; no accidental links to
latest inside historical guides; a visible version on every guide/API page;
version-correct copyable commands and configurations; unchanged original Javadoc
hashes; documented transforms; accessible mobile navigation; and evidence that an
old edition survives a new release unchanged unless a recorded correction is made.
Examples use prepared release artifacts, with build preparation separate from tests.
Link checks run offline against the built site. Live publication adds targeted HTTP
checks, not a second full runtime qualification campaign.

The remaining implementation decisions are the renderer, exact export schema and
hosting activation mechanism. These need a small technical spike within the first
increment. This design does not introduce standalone binary release numbering or
promise maintenance support for historical versions.
