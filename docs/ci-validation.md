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
no second automatic run after merge: the PR has already checked those changes
against current main.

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

## Run everything manually

In GitHub Actions, open **Validation**, choose **Run workflow**, select the branch
and leave the scope as **full**. This works even on shortcut branches.

Manual runs report `manual-validation`; they don't replace a PR's required gate.

## PR text edits and failure diagnosis

Editing a PR title or description without changing its target branch starts no
validation runners and does not cancel an active validation run. GitHub still
records the event as a skipped workflow under its own concurrency group. The gate
name expression selects `metadata-validation`, and GitHub can display that expression
unevaluated for a skipped job. Neither name is `validation-gate`, so the skipped
event cannot replace the required check.
Target-branch changes still validate the new comparison, including moves to main.
Edits with no recognised title/body change also retain validation.

This separation matters because GitHub treats [skipped jobs as passing](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-jobs-with-conditions).
Manual runs continue to use their separate `manual-validation` check.

Before pushing an exception-handling change, include existing storage, access,
request-error and cleanup tests around that boundary, not just its new tests.
When CI fails, inspect the failed step and its evidence before retrying. Distinguish
a product regression, test synchronisation error and external-service failure;
a timeout by itself does not establish a flaky test. Keep assertions and required
checks intact. Superseded or metadata-skipped runs are not test failures.
