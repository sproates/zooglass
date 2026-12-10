# CI checks

CI runs when a pull request is opened, reopened, receives commits or changes its
target branch. It uses the changed files to choose the checks needed. Documentation
edits don't need browser tests.

## Branch shortcuts

For development PRs, use a whole segment in either branch name:

| Example                      | Checks                                                      |
| ---------------------------- | ----------------------------------------------------------- |
| `feature/strategies`         | Normal checks for the changed files                         |
| `feature/core-ci/strategies` | Documentation publisher Python/JSON (`docs/publishing/`) | Offline catalogue, preparation and export contracts in selection |
| ZooGlass Java tests only, plus CI setup and document checks |
| `feature/no-ci/strategies`   | None; the workflow appears as skipped and starts no runners |

No configuration or policy PR is needed. If both shortcuts appear, `no-ci` wins.

**PRs into `main` ignore both shortcuts.** They run the normal checks for the
complete PR diff. This means nothing required is skipped, not that every test
runs for every change.

Main requires an up-to-date passing `validation-gate` before merging. There is
no second automatic validation run after merge: the PR has already checked those
changes against current main. Dependency-policy changes can start the separate
cache warmer described below; it runs no builds or tests.

## The baseline

The executable map is [selection.mjs](../.github/ci/selection.mjs).
Its [tests](../.github/ci/selection.test.mjs) give concrete examples.

| Change                                                                       | Normal checks                                                               |
| ---------------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| Markdown and recognised documentation images                                 | Document links and CI selection tests                                       |
| Versioned embedded release indexes (`zooglass/embedded/releases/X.Y.Z.json`) | Index validation and CI selection tests                                     |
| ZooGlass Java tests                                                          | Java tests                                                                  |
| Known strategy families, view transitions and clock code                     | Java and Workbench real-service tests                                       |
| Coordinator, snapshot API and delivery modules                               | Java, real-service and browser tests                                        |
| Workbench socket test helper                                                 | Static checks, core tests and socket reconnects on Linux, macOS and Windows |
| Socket reconnect test alone                                                  | Static checks and socket reconnects on all three platforms                  |
| Demo-unit tests                                                              | Static checks and demo tests with prepared browser assets and ZooGlass      |
| Demo UI                                                                      | Workbench, demo and browser checks, including browser engines               |
| CI, dependencies or unclassified code                                        | All suites                                                                  |

Release indexes are evidence records, not executable configuration. The document-check
step validates their format, coordinates against the filename, source/signing identities,
publication date, required assets, SHA-256 syntax and exact versioned GitHub asset URLs.
It reads regular files only, bounded to 256 KiB. Deleted records are reviewed as removals.
This offline check does not download assets, verify signatures or prove publication;
those remain release qualification steps. Other JSON and release tooling retain their
normal conservative selection. An invalid index fails selection and blocks the gate.

The required selection job always runs the small, offline documentation-publishing
contracts. They use temporary fixtures and never download artifacts or build Java.
Publisher-only changes do not select runtime suites; unknown executable types still
use the full baseline.

Mixed changes combine the required checks. The Actions selection summary shows
what was selected and why. See [Testing](testing.md) for suite commands and coverage.

When core checks are selected, deterministic timeline validation runs in a separate
required job alongside ordinary Workbench checks. Each job prepares its own Java
artifacts before testing; tests never build them. The timeline job retains packaging,
host and scenario checks. The final gate rejects a missing, skipped, cancelled or
failed timeline job when core checks were selected. This keeps the long timeline
suite from consuming the ordinary checks' time budget without removing coverage.

The Kafka adapter suite runs at most two test files concurrently. Each integration
file owns a broker and launches JVMs; limiting overlap avoids oversubscribing the
shared runner during startup and recovery. Scenario deadlines and all assertions
remain unchanged. `npm run test:kafka` uses the same limit locally and in CI.

## Run everything manually

In GitHub Actions, open **Validation**, choose **Run workflow**, select the branch
and leave the scope as **full**. This works even on shortcut branches.

Manual runs report `manual-validation`; they don't replace a PR's required gate.

## PR text edits and failure diagnosis

Editing the title or description of a PR targeting `main` runs normal validation
for the complete changed-file scope. A documentation-only PR runs policy and link
checks; a code PR repeats its selected suites. These edits share the PR's normal
concurrency group and may cancel an older run. Finish PR wording before starting
expensive validation where practical.

This ensures the latest native Validation suite contains genuine validation and
the required `validation-gate`, rather than a skipped metadata job hiding the
previous pass. Main ignores `no-ci` and `core-ci` shortcuts for these edits too.
Target-branch changes continue to validate the new comparison. A failed selection
or selected suite cannot produce a passing gate.

For non-main targets, title/body-only edits still start no runners and remain
isolated from active validation. Their skipped suites can hide an earlier check
in GitHub's display; this optimisation is not used for protected main merges.
Manual runs report `manual-validation` and cannot satisfy the required PR check.

The [provenance assessment](ci-result-provenance.md) records why a separate
commit-status publisher was rejected as the replacement gate. Read-only probes
remain available for diagnosis. No status publisher or protection migration is
part of this approach. Hosted [PR #273](https://github.com/sproates/zooglass/pull/273)
verified that a title-only edit on an unchanged documentation PR triggered fresh
native policy/link checks and a successful required gate. The PR became blocked
once the new run appeared and returned to clean after it passed. GitHub event
processing is asynchronous: the immediate post-edit read still showed the old
state. This is not an instantaneous invalidation guarantee.

Before pushing an exception-handling change, include existing storage, access,
request-error and cleanup tests around that boundary, not just its new tests.
When CI fails, inspect the failed step and its evidence before retrying. Distinguish
a product regression, test synchronisation error and external-service failure;
a timeout by itself does not establish a flaky test. Keep assertions and required
checks intact. Superseded or metadata-skipped runs are not test failures.

## Maven dependency reuse

Java jobs use [one setup action](../.github/actions/setup-maven/action.yml) and a
checkout-relative `.ci-maven/repository`. Hosted Linux and browser containers use
the same archive layout even though their home directories differ. Cache keys
remain separate for each OS and architecture and include all POMs, wrapper settings
and the cache policy. Changed inputs get a new exact key; a miss still downloads
required dependencies normally.

[Warm Maven dependencies](../.github/workflows/maven-cache.yml) runs on trusted
`main` when those inputs change, or through manual dispatch on `main`. It resolves
the core POM and client/Kafka/RabbitMQ reactors' external dependencies and plugins on Linux,
macOS and Windows. Reactor artifacts are excluded from resolution, so the local
client JAR is not downloaded or installed by the warmer.
It does not compile ZooGlass, run tests or create project JARs. Only this workflow
writes dependency caches; PR jobs restore them read-only. GitHub allows PRs to
restore default-branch caches, whereas one PR's cache cannot warm another PR.
See [GitHub's cache scope rules](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#restrictions-for-accessing-a-cache).

Every consumer discards any restored `io/zooglass` artifacts before preparation.
The warmer refuses to save if project artifacts appear. Each test job still builds
its own current-checkout artifacts during explicit preparation. This change does
not share compiled JARs, bypass artifact checks or make tests build the service.

The first population must complete before a new PR can benefit. A failed warmer
or an evicted cache does not weaken validation: jobs resolve missing dependencies
and continue their normal checks. The warm set does not promise an entirely
offline build; dependencies selected during other plugin execution can remain.
It also cannot eliminate external repository outages on a cold cache.

To verify adoption after merge, inspect the warmer's cache-save result and a fresh
PR's setup action for the matching dependency-cache hit, including a browser
container and the native jobs. Compare Maven download lines and preparation time
separately from compilation and tests. A wrapper-only hit is not evidence that
dependencies were reused. If a cache needs repopulation, remove that exact cache
entry before dispatching the warmer; entries are immutable. Never use a cache hit
as evidence that the build or tests passed.

The client/Kafka warm set was checked in an isolated checkout and empty Maven
repository: `dependency:go-offline` with `excludeReactor=true` resolved the clean
plugin and Kafka dependencies without producing classes or `io/zooglass` artifacts.
The existing adapter preparation then succeeded with `MAVEN_ARGS=--offline` against
that repository. This verifies the client/adapter preparation path, not every
possible Maven goal. Neither stage built the ZooGlass service. A change to the
warming script changes the cache key, so the expanded cache must be populated on
main before subsequent PRs can reuse it.

### Runtime dependency alignment

The simulation host and projection proof consume the runtime classifier but also
inherit Spring Boot dependency management. Their PostgreSQL and SQLite properties
must match the service's explicit versions; otherwise Maven can select older
transitive drivers even when the embedded runtime classes match exactly.
The CI policy test checks these declarations, and timeline preparation verifies
that the prepared host and service contain the same external library filenames
and versions, excluding only the host's embedded runtime classifier.

The December 2026 audit found this mismatch in prepared artifacts and effective
dependency trees. A failing timeline job restored the dependency cache but then
requested the older driver descriptors, which received Central HTTP429 responses.
Aligning consumers removes those divergent requests; it does not guarantee that
all Maven goals work offline or eliminate cold-cache repository failures.

### RabbitMQ warm-set qualification

The RabbitMQ preparation reactor is included in the external dependency warm set.
From an empty isolated Maven repository, `go-offline` with `excludeReactor=true`
resolved its dependencies without creating project artifacts or build output.
The normal `adapters/rabbitmq/prepare.sh` then succeeded with Maven forced offline
against that same repository, and the prepared-class contracts passed. This was
verified on macOS; hosted cache population on each OS is checked after merge.

The standalone broker probe in `adapters/rabbitmq/qualification/prepare.py` still
fetches its SHA-256-pinned libraries directly with Python. Those requests are
outside Maven's cache; this change does not cache them or the broker image.
A separately investigated browser-host parent-POM HTTP429 followed a Maven cache
miss with the correct repository path. Warming cannot guarantee repository
availability when a new cache key is cold or a cache has been evicted.
