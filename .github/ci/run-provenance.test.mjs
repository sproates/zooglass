import assert from "node:assert/strict";
import test from "node:test";
import { assessRun, identifyRun, collectRun } from "./run-provenance.mjs";

const repository = "owner/project";
const head = "a".repeat(40),
  merge = "b".repeat(40),
  base = "c".repeat(40);
function evidence() {
  const run = {
    id: 17,
    run_attempt: 2,
    event: "pull_request",
    path: ".github/workflows/ci.yml",
    head_sha: head,
    status: "completed",
    conclusion: "success",
    pull_requests: [],
    referenced_workflows: ["zooglass.yml", "workbench.yml"].map((file) => ({
      path: `${repository}/.github/workflows/${file}@${merge}`,
      ref: "refs/pull/9/merge",
      sha: merge,
    })),
  };
  const jobs = ["select", "validation-gate"].map((name) => ({
    name,
    run_id: 17,
    run_attempt: 2,
    head_sha: head,
    status: "completed",
    conclusion: "success",
  }));
  const commit = { sha: merge, parents: [{ sha: base }, { sha: head }] };
  const pull = {
    number: 9,
    state: "open",
    merge_commit_sha: merge,
    head: { sha: head, repo: { full_name: "contributor/fork" } },
    base: { sha: base, repo: { full_name: repository } },
  };
  return { run, jobs, commit, pull };
}
const assess = ({ run, jobs, commit, pull }) =>
  assessRun(run, jobs, commit, pull, repository);

test("native reusable references bind a fork or docs-only run with an empty PR array", () => {
  assert.deepEqual(assess(evidence()), {
    number: 9,
    merge,
    head,
    attempt: 2,
    base,
    currentHashes: true,
    passed: true,
    result: "current-hashes-success-observed",
  });
});
test("a successful metadata run cannot stand in for the actual gate", () => {
  const value = evidence();
  value.jobs[0].conclusion = "skipped";
  value.jobs[1].name = "metadata-validation";
  assert.equal(assess(value).result, "not-passed");
});
test("failed, cancelled, missing and duplicate gates are not passing evidence", () => {
  for (const conclusion of ["failure", "cancelled", "skipped", null]) {
    const value = evidence();
    value.jobs[1].conclusion = conclusion;
    assert.equal(assess(value).passed, false);
  }
  const missing = evidence();
  missing.jobs.pop();
  assert.equal(assess(missing).passed, false);
  const duplicate = evidence();
  duplicate.jobs.push({ ...duplicate.jobs[1] });
  assert.equal(assess(duplicate).passed, false);
});
test("another base or a different merge of the same head is stale", () => {
  for (const field of ["base", "merge"]) {
    const value = evidence();
    if (field === "base") value.pull.base.sha = "d".repeat(40);
    else value.pull.merge_commit_sha = "e".repeat(40);
    assert.equal(assess(value).result, "historical-or-stale");
  }
});
test("closed PRs and newer heads are historical observations only", () => {
  const closed = evidence();
  closed.pull.state = "closed";
  assert.equal(assess(closed).currentHashes, false);
  const changed = evidence();
  changed.pull.head.sha = "e".repeat(40);
  assert.equal(assess(changed).currentHashes, false);
});
test("manual runs and foreign, ambiguous or inconsistent references are refused", () => {
  const manual = evidence();
  manual.run.event = "workflow_dispatch";
  assert.throws(() => assess(manual), /native pull_request/);
  for (const mutate of [
    (r) => {
      r.referenced_workflows = [];
    },
    (r) => {
      r.referenced_workflows.push({ ...r.referenced_workflows[0] });
    },
    (r) => {
      r.referenced_workflows[1].ref = "refs/pull/10/merge";
    },
    (r) => {
      r.referenced_workflows[0].path =
        "foreign/project/.github/workflows/zooglass.yml@" + merge;
    },
  ]) {
    const value = evidence();
    mutate(value.run);
    assert.throws(() => identifyRun(value.run, repository));
  }
});
test("mismatched merge parents, PR repository, attempt and job head are refused", () => {
  for (const mutate of [
    (e) => {
      e.commit.parents.reverse();
    },
    (e) => {
      e.pull.base.repo.full_name = "other/repo";
    },
    (e) => {
      e.jobs[1].run_attempt = 1;
    },
    (e) => {
      e.jobs[1].run_id = 16;
    },
    (e) => {
      e.jobs[1].head_sha = "e".repeat(40);
    },
  ]) {
    const value = evidence();
    mutate(value);
    assert.throws(() => assess(value));
  }
});

test("missing run and base identities cannot match through undefined values", () => {
  const run = evidence();
  delete run.run.id;
  for (const job of run.jobs) delete job.run_id;
  assert.throws(() => assess(run), /Invalid run identity/);
  const base = evidence();
  delete base.commit.parents[0].sha;
  delete base.pull.base.sha;
  assert.throws(() => assess(base), /merge commit/);
});
test("matching hashes alone do not establish the base branch's required test scope", () => {
  const value = evidence();
  value.pull.base.ref = "main";
  const main = assess(value);
  value.pull.base.ref = "development";
  assert.deepEqual(assess(value), main); // A future writer must establish scope separately.
});

function reader(value, pages) {
  let page = 0;
  return (path) => (path.includes("/jobs?") ? pages[page++] : value.run);
}
test("reader binds the requested run and attempt before inspecting jobs", () => {
  const value = evidence();
  assert.equal(
    collectRun(
      reader(value, [{ total_count: 2, jobs: value.jobs }]),
      17,
      repository,
    ).jobs.length,
    2,
  );
  assert.throws(
    () => collectRun(reader(value, []), 18, repository),
    /requested identity/,
  );
  let call = 0;
  assert.throws(
    () =>
      collectRun(
        () => (++call === 1 ? value.run : { ...value.run, run_attempt: 1 }),
        17,
        repository,
      ),
    /attempt differs/,
  );
});
test("reader rejects contradictory, incomplete, changing and oversized job inventories", () => {
  const value = evidence();
  for (const pages of [
    [{ total_count: 0, jobs: value.jobs }],
    [
      { total_count: 3, jobs: value.jobs },
      { total_count: 3, jobs: [] },
    ],
    [
      { total_count: 3, jobs: value.jobs },
      { total_count: 2, jobs: [] },
    ],
    [{ total_count: -1, jobs: [] }],
    [{ total_count: 1001, jobs: [] }],
    [{ total_count: 2, jobs: null }],
  ])
    assert.throws(
      () => collectRun(reader(value, pages), 17, repository),
      /inventory/,
    );
});
