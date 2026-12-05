# CI checks

CI runs when a pull request is opened, reopened, receives commits or changes its
target branch. It uses the changed files to choose the checks needed. Documentation
edits don't need browser tests.

## Branch shortcuts

For development PRs, use a whole segment in either branch name:

| Example                      | Checks                                                      |
| ---------------------------- | ----------------------------------------------------------- |
| `feature/strategies`         | Normal checks for the changed files                         |
| `feature/core-ci/strategies` | ZooGlass Java tests only, plus CI setup and document checks |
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

| Change                                                   | Normal checks                                                               |
| -------------------------------------------------------- | --------------------------------------------------------------------------- |
| Markdown and recognised documentation images             | Document links and CI selection tests                                       |
| ZooGlass Java tests                                      | Java tests                                                                  |
| Known strategy families, view transitions and clock code | Java and Workbench real-service tests                                       |
| Coordinator, snapshot API and delivery modules           | Java, real-service and browser tests                                        |
| Workbench socket test helper                             | Static checks, core tests and socket reconnects on Linux, macOS and Windows |
| Socket reconnect test alone                              | Static checks and socket reconnects on all three platforms                  |
| Demo-unit tests                                          | Static checks and demo tests with prepared browser assets and ZooGlass      |
| Demo UI                                                  | Workbench, demo and browser checks, including browser engines               |
| CI, dependencies or unclassified code                    | All suites                                                                  |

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

Editing a PR title or description without changing its target branch starts no
validation runners and does not cancel an active validation run. GitHub still
creates a skipped workflow run. The separate `metadata-validation` name prevents
that skipped job from impersonating the required `validation-gate`.

There is a remaining platform limitation: GitHub evaluates only the latest check
suite for each workflow. A metadata-only run can therefore hide an earlier genuine
passing gate and leave the merge requirement waiting. A different skipped-job name
alone does not solve this. Inspect the run history before retrying; reopening the
PR triggers fresh genuine validation, but is only an operational recovery.

Target-branch changes still validate the new comparison, including moves to main.
Edits without a recognised title/body change also retain validation. Manual runs
use `manual-validation` and cannot satisfy the required PR check.

The [result-provenance probe and migration plan](ci-result-provenance.md) describe
the proposed repair. The probe is read-only. Current protection remains in force;
no status publisher or required-check migration has been activated.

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
the core POM and client/Kafka reactor's external dependencies and plugins on Linux,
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

<!-- Temporary read-only collector qualification; do not merge. -->
