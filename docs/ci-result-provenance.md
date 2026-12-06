# Keep validation results independent of PR text edits

Previously, a title or description edit created a skipped Validation run. It started
no test runners, but GitHub could stop counting a prior passing `validation-gate`
because required checks use the latest check suite for each workflow. This was
observed after a completely green validation run; rerunning only the old gate did
not repair it.

The read-only qualification stages are delivered. Publication remains blocked by
the concurrency limitation described below; a replacement required status is not
ready for activation. The selected approach retains native checks and accepts
additional validation on main-targeted text edits. The accompanying probe reads existing
GitHub evidence. It does not publish a status, change workflows, modify protection
or make a merge decision.

## Evidence available from GitHub

A native `pull_request` run records references to the local reusable workflows,
including `refs/pull/<number>/merge` and the exact merge SHA. This remains available
in observed full and documentation-only runs even when `pull_requests` is empty.
The references identify the run's merge context; they are not evidence that a
selected test actually executed. Job results must be checked separately.

With an authenticated GitHub CLI and Node 26, run:

```sh
node .github/ci/probe-run.mjs sproates/zooglass RUN_ID
```

The probe uses GET requests only. It reads the exact run attempt and bounded job
inventory, verifies both local reusable references agree, reads the merge commit
and PR, and compares the merge's two parents with the recorded head and current
base. It reports the successful native selection/gate separately from whether the
PR still has that exact head, base and merge SHA. `currentHashes` means only that those hashes match:
GitHub run provenance here does not prove the target branch name or that the run
performed today's required main-branch scope. Two branches can point to one tip.
A closed or changed PR is only a
historical observation. Unknown or inconsistent identity is refused.

The probe conservatively reports `passed: false` if the attempt inventory lacks
successful selection evidence, even if GitHub calls the run successful. The observed
failed-jobs-only retry for PR #252 retained that evidence in its attempt-2 inventory.
A future writer must still qualify complete attempt and concurrent-run reconciliation.

The probe is deliberately not a publisher library. It does not resolve overlapping
runs, close the race between reading state and writing a result, or decide whether
an older success can supersede a later attempt. Those are required parts of the
next gate, not implied by `current-hashes-success-observed`.

Observed on 5 December 2026:

| Run                                           | Observation                                                                                              |
| --------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| `47490601373` — final mixed-source acceptance | Native merge provenance and successful selection/gate recovered; closed PR correctly reported historical |
| `40992008113` — documentation-only change     | Same provenance available without broad suites running; genuine gate checked separately                  |
| `47172835730` — metadata-only run             | Provenance available, but no passing selection/gate; not accepted as validation                          |

Local tests also cover synthetic fork identity, different bases sharing one head,
stale merges, another job attempt, manual runs, failed/cancelled/skipped gates and
missing/ambiguous workflow references. Synthetic fixtures are not hosted fork
qualification. Hosted two-base fork evidence is recorded below.

## Hosted qualification so far

Disposable PRs exercise the existing workflow without changing permissions or
protection. None of these fixture changes is intended for merge.

- [PR #262](https://github.com/sproates/zooglass/pull/262) passed documentation-only
  validation in run `47505352797`. A title-only edit produced skipped run
  `47505607011`, started no runners and changed the observed merge state from
  clean to blocked. This reproduces the problem the replacement must solve.
- [PR #261](https://github.com/sproates/zooglass/pull/261) first targeted a `no-ci`
  branch. Run `47505349353` skipped validation. Retargeting to `main` at the same
  base tip preserved the synthetic merge SHA but produced genuine passing run
  `47505650365`, returning the open PR to a clean merge state.
- The two PRs had different synthetic merge SHAs despite sharing head and base
  commits. This is evidence of same-PR retargeting, not a demonstrated cross-PR
  shared-SHA collision.
- The metadata-only and `no-ci` runs had identical skipped job inventories.
  Skipped jobs alone cannot distinguish those event causes. Empty early inventories
  likewise cannot establish that an event is harmless metadata.

- [PR #263](https://github.com/sproates/zooglass/pull/263) passed genuine Java-only
  validation in run `47505771274`. Retargeting to main preserved its merge SHA
  and selected static/demo checks in run `47512526177`. That run failed because
  the real terminal test needed a prepared service JAR that demo-only CI had not
  prepared. The earlier Java pass did not satisfy the new requirements. Explicit
  service preparation for demo checks repairs this dependency; the tests still
  launch only prepared artifacts and retain their real-service assertions.

- [PR #265](https://github.com/sproates/zooglass/pull/265) verified the correction
  in run `47518956108`: static/demo-only validation prepared the service and browser
  assets, passed the demo suite and both gates, and skipped unrelated suites.

All four fixture PRs are closed without merging; their temporary branches are
removed. Safe concurrent publication remains a separate gate.
These observations do not enable a publisher or establish that a matching merge
SHA is sufficient authority to publish a passing status.

## Hosted fork qualification

[PR #269](https://github.com/sproates/zooglass/pull/269) and
[PR #270](https://github.com/sproates/zooglass/pull/270) used the same unchanged
head from `zooglass-ci-tests/zooglass`, targeting a shortcut branch and main at
base `bca569b`. Run `47573907369` skipped all jobs; run `47573924354` passed
policy tests, selection, documentation checks and the validation gate. Both runs
had empty `pull_requests` arrays. Their native reusable-workflow references still
identified the correct PR merge refs, and both merge commits had the expected
ordered base/head parents. Reduced native records are retained in
[the fork fixture](../.github/ci/fixtures/fork-runs.json).

The executing jobs reported contents and metadata read permissions and no secret
source. No approval action was needed for this owner-controlled fork; first-time
external-contributor approval is not qualified. The two PRs produced different
merge SHAs, so the separate shared-SHA collision gate remains open. Both fixture
PRs closed unmerged. These observations qualify fork provenance, not publication
safety or permission to merge.

## Read-only snapshot evaluation

[`validation-evidence.mjs`](../.github/ci/validation-evidence.mjs) evaluates supplied
native evidence for one open main-targeted PR, exact head/base/merge and workflow
identity. It supports only documentation-only and static/demo scope, using the
existing change selector. Other scopes return `unsupported`.

The provider must supply a trusted complete diff bound to those three hashes,
including both names of a rename, and a complete inventory of relevant native
runs, attempts and jobs. Completeness flags are preconditions, not proof of API
consistency. Workflow IDs must match: GitHub run numbers are per workflow. A
recreated workflow needs new qualification. The evaluator performs no network
calls, executes no supplied code and writes no statuses.

It checks successful selection and gate steps and, where required, the concrete
Workbench preparation, static checks, demo build/test and Workbench gate steps.
This is evidence of those named steps under the qualified workflow, not independent
proof of arbitrary workflow or test semantics. Changed workflow/build code selects
unsupported scope. A future trusted collector must also establish the relevant
workflow revision rather than accepting arbitrary historical names as authority.

Within the supplied snapshot, higher run numbers take precedence; attempts are
ordered within their run. Completion time and delivery order do not promote an old
success. A newer pending, failed or insufficient-scope run prevents fallback.
Completed all-skipped first attempts provide no validation evidence; this does not
classify their trigger as metadata. Skipped reruns, empty early inventories,
duplicate/conflicting records and mismatched identities remain indeterminate.

| Result               | Meaning                                                             |
| -------------------- | ------------------------------------------------------------------- |
| `observed-pass`      | The selected attempt satisfies the supported scope in this snapshot |
| `pending`            | The selected attempt has not completed                              |
| `not-passed`         | The selected attempt lacks a genuine successful selection/gate      |
| `insufficient-scope` | Native success does not demonstrate the required named checks       |
| `indeterminate`      | Identity, completeness or ordering cannot be safely assessed        |
| `unsupported`        | The required scope is outside this bounded evaluator                |

Reduced native fixtures retain the five observed runs used by the tests, with
source URLs and original run/job/step outcomes. They combine saved live PR state
with exact attempt and merge-parent API reads. Explicitly synthetic mutations test
late delivery, retries, missing evidence and changed identities; they are not a
claim of hosted race or fork qualification. Reordering inputs produces the same
observation; duplicate records are refused for reconciliation by the provider.

This is a pure evaluator, not a collector or a publisher. It cannot detect an
omitted newer run, a fabricated completeness assertion, a stale API snapshot or
a change between inspecting evidence and writing a status. The collector below checks for matching repeated reads; publication ordering,
publication safety and protected migration remain open.

## Collect a stable read-only observation

Run the collector from a trusted checkout with complete, already-fetched Git
objects and an authenticated GitHub CLI:

```sh
node .github/ci/probe-pr.mjs OWNER/REPO PR_NUMBER QUALIFIED_MAIN_SHA
```

The last argument is a full commit SHA whose workflow revision has been reviewed
and qualified. Do not select it merely because it is the latest commit. GitHub's
live main ref and the PR base must still match it. The current implementation
admits mergeable same-repository and fork PRs. Native repository IDs and names
must be consistent and remain unchanged across reads; a distinct source repository
must be identified as a fork. Selected workflow runs must report the same source
and upstream repository identities, consistently across list, detail and attempt
reads. Deleted or ambiguous sources are refused.
Exit zero means a passing observation, not permission to publish or merge.

The collector does not fetch, checkout or execute PR content. Fetch the intended
main and PR merge objects separately before using it. Shallow history, missing
objects, conflicting merges and multiple best merge bases are refused. Git reads
disable replacement objects, lazy fetching, external diff commands and text filters.
Both the native merge-base-to-head diff and the qualified-base-to-tested-merge diff
contribute changed paths, with rename detection disabled and full root-relative paths/submodule changes
forced regardless of local diff configuration. This prevents a rename
or an extra change in the merged tree from hiding required checks. The entire
`.github` tree must match the qualified revision; unsupported dependency/build
changes elsewhere are rejected by scope selection. Modified demo tests retain
their normal review requirement; named CI steps do not prove their assertions.

The native workflow ID is resolved from `ci.yml`. Runs are enumerated by that ID,
`event=pull_request` and the exact PR head SHA, with no branch or status filter.
The reported total must fit one page and match unique returned records. Only
conclusively identified other PRs or historical merges may be excluded; an
unassignable early run blocks the observation. Only each run's latest observed
attempt is collected, never a superseded passing attempt.

Exact-attempt job reads are repeated, followed by the run inventory and the
PR/main/workflow boundary. The latest-run detail must agree with the selected
attempt on identity and state. GitHub can report different `updated_at` values
for list/detail versus exact-attempt endpoints, so timestamps are compared only
between repeated reads of the same endpoint shape. Changes to attempts, jobs, steps or identities produce
`indeterminate`. Limits are 20 head candidates, 120 shared GET requests, a
60-second collection deadline checked between operations, 15 seconds per API
command, 10 seconds per Git command and 2 MiB per command output. Crossing a limit
refuses the observation; it never truncates evidence into a pass.

Matching reads establish an observed stable interval. They cannot prevent a new
run or ref change immediately afterwards, detect every transient change between
reads, or make a later status write atomic. No privileged workflow or publisher
uses this collector yet. Publication ordering and protection migration still
require separate qualification and approval.

Hosted [PR #267](https://github.com/sproates/zooglass/pull/267) exercised this path
on qualified base `88f3beb`. Run `47534135131` produced `observed-pass` after
14 GET requests, bound to head `ea3c181`, merge `2a8b0d1` and workflow ID
`401287581`. This verifies the same-repository documentation path, not forks or
publication safety. The disposable PR is closed without merging.

The local modules separate responsibilities:

- `git-evidence.mjs` reads immutable local objects and classifies the tested trees.
- `collect-validation.mjs` binds and repeats bounded native API observations.
- `probe-pr.mjs` supplies GET-only CLI transport and prints the assessment.
- `validation-evidence.mjs` evaluates the collected scope and run ordering.

## Publication safety assessment — 6 December 2026

The proposed commit-status reporter cannot satisfy the requirement that a newer
active or failed validation must immediately supersede an earlier success. It must
not replace the native required gate under the current contract.

Assume `validation-result` has replaced `validation-gate` and all other merge
requirements pass. Consider one synthetic merge commit `M`:

1. Run A passes. The reporter collects consistent native evidence for `M`.
2. After its final read, GitHub starts a newer genuine run or rerun for `M`.
3. The reporter posts success for `M` using the older observation.
4. A merge can be admitted before another reporter posts pending or failure.

The same problem exists when the earlier success was already published before
the rerun started. Serialising reporters prevents concurrent writes from those
reporters; it does not serialise GitHub's run creation or merge decisions. A
post-write read can detect a change but cannot undo a merge during that interval.
Additional reads and later pending notifications cannot eliminate the interval
between the final observation and the merge decision. `workflow_run: requested` also excludes reruns.

This is a design counterexample, not an observed unauthorised merge. GitHub's
[commit-status API](https://docs.github.com/en/rest/commits/statuses) publishes a
state for a SHA/context without a documented expected-run-generation precondition.
[Workflow events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)
and [concurrency groups](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)
do not provide a transaction across run creation, status publication and merging.
The read-only collector remains useful for diagnosis; its stable observation is
not an atomic authorisation to publish a required pass.

### Selected native-check approach

Keep the native `validation-gate`, strict up-to-date checks and administrator
enforcement. The workflow runs genuine existing path-selected validation on main-targeted
title/body edits, just as on other validation events.
The latest native suite then contains its own real required gate. No status writer,
new write permissions or protection-context migration is needed.

This gives up the earlier zero-runner metadata goal and can repeat expensive suites
for a PR with code changes. This trade-off is explicit in the selected approach. It is not a claim that GitHub validates arbitrary concurrent PRs
atomically; it avoids introducing the separate stale commit-status authority.

Event/concurrency regression tests cover the routing policy, including main text
edits with shortcut source names and combined text/non-main retargeting. Hosted
[PR #273](https://github.com/sproates/zooglass/pull/273) qualified the main text-edit
path after [PR #272](https://github.com/sproates/zooglass/pull/272) merged.
Initial run `47623241971` passed. A title-only edit triggered run `47623323898`:
policy tests, selection, documentation checks and the native gate ran and passed
again, while unrelated suites skipped. Head, base and synthetic merge SHA remained
unchanged. The PR was clean before, blocked with the new gate running, and clean
afterwards. It closed without merging.

The immediate post-edit read still showed the previous clean state before the
new run appeared. This demonstrates GitHub's asynchronous event handling, not
instantaneous invalidation. Required protection remained strict with
`validation-gate` from GitHub Actions app `15368`. No status publisher or protection
migration was introduced. The earlier publication/collision experiments remain
historical investigation, not prerequisites for this selected native repair.

## Earlier publisher proposal — blocked

The following records the investigated architecture and outstanding gates. It is
retained for context, not an approved activation plan.


Keep validation on ordinary read-only `pull_request` runs, including actual base
retargeting. A separate default-branch `workflow_run` reporter would receive only
`actions: read`, `pull-requests: read`, `contents: read` and `statuses: write`.
It would execute trusted default-branch code, never PR code or an uploaded artifact.

The reporter would publish a distinct commit-status context, proposed name
`validation-result`, only on the exact tested synthetic merge SHA. Never write it
to a head SHA: a missing result for a new base must not fall back to an old result
for the same head. Title/body-only and manual runs must not publish or overwrite
this required result.

Before enabling any writer, qualify:

1. Native provenance for a live same-repository PR, a documentation-only PR and a
   fork PR, including the same fork head opened against two bases.
2. Retargeting between two branches at the same base tip must not reuse a weaker
   development/shortcut plan for main. Statuses are commit-wide, so also qualify
   two PRs sharing one merge SHA. A writer must establish the complete main-required
   baseline independently, not infer it from matching hashes or a gate's name.
3. Base retargeting requires the new merge's real validation. A later title/body
   edit must preserve the genuine result without writing a replacement pass.
4. A newer failure, cancellation or active genuine attempt cannot be overwritten
   by an older success. Repeated delivery and reruns must reconcile idempotently.
5. Head/base/ref changes during inspection or publication cannot bless untested
   code. Missing references, conflict and ambiguous identity fail closed.
6. No PR-controlled code, cache, artifact or payload string is executed by the
   trusted reporter. Credentials never reach a PR checkout.

A run or check name alone is insufficient identity. A tuple inside a PR-produced
artifact is not authoritative proof of which merge triggered the run.

## Earlier activation and rollback proposal — not authorised

Keep today's enforced `validation-gate` while the proposed reporter runs under an
explicit non-required shadow context. Hosted observations must demonstrate the
above cases and absence of writes from metadata/manual events. This requires a
real fork contribution; synthetic tests cannot close that gate.

After independent review and owner approval, replace the required context with
`validation-result` from the expected GitHub Actions integration. Preserve strict
up-to-date checks and administrator enforcement. Do not give the native check and
the commit status the same required name: GitHub can require both.

Verify a normal protected merge using the new result before retiring the old
mechanism. Metadata suites may still exist; the new status must preserve merge
eligibility without relying on which suite is latest. If the new reporter cannot bind a case safely, leave protection unchanged
and treat it as an unresolved migration. Rollback restores the original required
context; it never removes validation requirements.

No activation is included in the read-only probe change. The publisher, shadow
qualification and protected migration remain separately reviewed work.

## References

- [GitHub required-check evaluation and supported trigger events](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks).
- [Local reusable workflows use the caller commit](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows).
- [Workflow events and privileged workflow-run boundaries](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows).

- [Workflow-run filtering and search limits](https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-workflow).
- [Exact-attempt job inventories](https://docs.github.com/en/rest/actions/workflow-jobs#list-jobs-for-a-workflow-run-attempt).
- [Git read options](https://git-scm.com/docs/git) and [merge-base ambiguity](https://git-scm.com/docs/git-merge-base).
