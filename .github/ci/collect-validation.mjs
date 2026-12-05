import { collectRun, identifyRun } from "./run-provenance.mjs";
import { evaluateValidation, validationScope } from "./validation-evidence.mjs";

class Uncertain extends Error {}
function requireEvidence(condition, reason) {
  if (!condition) throw new Uncertain(reason);
}
const positive = (value) => Number.isSafeInteger(value) && value > 0;
const sha = (value) => /^[0-9a-f]{40}$/.test(value ?? "");
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const repositoryIdentity = (repo) => [repo?.id, repo?.full_name];
const runFields = (run) => [
  repositoryIdentity(run.repository),
  repositoryIdentity(run.head_repository),
  run.id,
  run.workflow_id,
  run.run_number,
  run.run_attempt,
  run.head_sha,
  run.event,
  run.path,
  run.status,
  run.conclusion,
  run.referenced_workflows?.toSorted((a, b) =>
    a.path < b.path ? -1 : a.path > b.path ? 1 : 0,
  ),
];
// Attempt timestamps can differ from list/detail timestamps even after completion.
// Compare timestamps only across repeated reads of the same endpoint shape.
const runSnapshot = (run) => [runFields(run), run.updated_at];
function exactAttempt(read, expected, repository) {
  return collectRun(
    (path) => {
      const value = read(path);
      if (path === `actions/runs/${expected.id}`)
        requireEvidence(
          same(runFields(expected), runFields(value)),
          "Latest run detail contradicts the observed run",
        );
      return value;
    },
    expected.id,
    repository,
  );
}
const jobFields = (jobs) =>
  jobs
    .map((job) => [
      job.id,
      job.name,
      job.run_id,
      job.run_attempt,
      job.head_sha,
      job.status,
      job.conclusion,
      job.steps?.map((step) => [
        step.number,
        step.name,
        step.status,
        step.conclusion,
      ]),
    ])
    .sort((a, b) => a[0] - b[0]);

// Repository names may change; bind both native IDs and names across reads.
function validRepositories(pull, repository) {
  const base = pull.base?.repo;
  const head = pull.head?.repo;
  if (
    !positive(base?.id) ||
    !positive(head?.id) ||
    base.full_name !== repository ||
    !/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(head.full_name ?? "")
  )
    return false;
  if (head.id === base.id) return head.full_name === base.full_name;
  return head.full_name !== base.full_name && head.fork === true;
}

function boundary(read, repository, number, trustedCommit) {
  const main = read("git/ref/heads/main");
  const workflow = read("actions/workflows/ci.yml");
  const pull = read(`pulls/${number}`);
  requireEvidence(
    main.ref === "refs/heads/main" &&
      main.object?.type === "commit" &&
      main.object.sha === trustedCommit,
    "Main is not the explicitly qualified revision",
  );
  requireEvidence(
    positive(workflow.id) &&
      workflow.path === ".github/workflows/ci.yml" &&
      workflow.state === "active",
    "Unknown or inactive validation workflow",
  );
  requireEvidence(
    pull.number === number &&
      pull.state === "open" &&
      pull.base?.ref === "main" &&
      pull.base?.repo?.full_name === repository &&
      pull.base.sha === trustedCommit &&
      validRepositories(pull, repository) &&
      sha(pull.head.sha) &&
      sha(pull.merge_commit_sha) &&
      pull.mergeable === true,
    "Expected a mergeable PR with consistent repositories on the qualified main revision",
  );
  return {
    pull,
    workflowId: workflow.id,
    key: [
      main.object.sha,
      workflow.id,
      workflow.path,
      workflow.state,
      pull.number,
      pull.state,
      pull.base.ref,
      pull.base.sha,
      pull.base.repo.full_name,
      pull.base.repo.id,
      pull.head.sha,
      pull.head.repo.full_name,
      pull.head.repo.id,
      pull.head.repo.fork,
      pull.head.ref,
      pull.merge_commit_sha,
      pull.mergeable,
    ],
  };
}

function inventory(read, workflowId, head, repository) {
  const response = read(
    `actions/workflows/${workflowId}/runs?event=pull_request&head_sha=${head}&per_page=100&page=1`,
  );
  requireEvidence(
    Number.isSafeInteger(response.total_count) &&
      response.total_count >= 0 &&
      response.total_count <= 20 &&
      Array.isArray(response.workflow_runs) &&
      response.workflow_runs.length === response.total_count,
    "Incomplete run inventory or more than 20 head candidates",
  );
  const ids = new Set();
  const rows = response.workflow_runs.map((run) => {
    requireEvidence(
      run &&
        positive(run.id) &&
        !ids.has(run.id) &&
        run.workflow_id === workflowId &&
        positive(run.run_number) &&
        run.head_sha === head &&
        Array.isArray(run.referenced_workflows) &&
        run.referenced_workflows.length === 2,
      "Ambiguous native run identity",
    );
    ids.add(run.id);
    // Even a foreign PR is excluded only after native references conclusively bind it.
    const identity = identifyRun(run, repository);
    return { run, identity };
  });
  return rows.sort((a, b) => a.run.id - b.run.id);
}

/**
 * GET + existing local objects only. trustedCommit is an operator-qualified
 * revision, not merely whichever commit main points at today. Matching repeated
 * reads are an observation, never an atomic snapshot or publication authority.
 */
export function collectValidation({
  repository,
  number,
  trustedCommit,
  get,
  readGit,
  now = Date.now,
}) {
  let requests = 0;
  const deadline = now() + 60000;
  const checkTime = () =>
    requireEvidence(
      now() < deadline,
      "Collection exceeded its 60-second budget",
    );
  const read = (path) => {
    checkTime();
    requireEvidence(
      ++requests <= 120,
      "Collection exceeded its 120-request budget",
    );
    const value = get(path);
    checkTime();
    return value;
  };
  try {
    requireEvidence(
      /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repository ?? "") &&
        positive(number) &&
        sha(trustedCommit),
      "Invalid collection identity",
    );
    const initial = boundary(read, repository, number, trustedCommit);
    const { pull, workflowId } = initial;
    const local = readGit(trustedCommit, pull.head.sha, pull.merge_commit_sha);
    checkTime();
    const diff = {
      complete: true,
      base: trustedCommit,
      head: pull.head.sha,
      merge: pull.merge_commit_sha,
      paths: local.paths,
    };
    if (!validationScope(diff.paths))
      return { result: "unsupported", reason: "Scope is not qualified" };
    const opening = inventory(read, workflowId, pull.head.sha, repository);
    const candidates = [];
    for (const row of opening) {
      if (
        row.identity.number !== number ||
        row.identity.merge !== pull.merge_commit_sha
      )
        continue;
      requireEvidence(
        same(
          repositoryIdentity(row.run.repository),
          repositoryIdentity(pull.base.repo),
        ) &&
          same(
            repositoryIdentity(row.run.head_repository),
            repositoryIdentity(pull.head.repo),
          ),
        "Selected run repository identities differ from the PR",
      );
      const collected = exactAttempt(read, row.run, repository);
      requireEvidence(
        same(runFields(row.run), runFields(collected.run)),
        "Run changed before exact-attempt collection",
      );
      candidates.push({
        ...collected,
        commit: local.commit,
        inventoryComplete: true,
      });
    }
    // Collect only the latest observed attempt of each run; superseded attempts
    // cannot restore a passing result in the evaluator.
    for (const candidate of candidates) {
      const repeated = exactAttempt(read, candidate.run, repository);
      requireEvidence(
        same(runSnapshot(candidate.run), runSnapshot(repeated.run)) &&
          same(jobFields(candidate.jobs), jobFields(repeated.jobs)),
        "Run attempt or native job evidence changed during collection",
      );
    }
    const closing = inventory(read, workflowId, pull.head.sha, repository);
    requireEvidence(
      same(
        opening.map(({ run }) => runSnapshot(run)),
        closing.map(({ run }) => runSnapshot(run)),
      ),
      "Run inventory changed during collection",
    );
    const final = boundary(read, repository, number, trustedCommit);
    requireEvidence(
      same(initial.key, final.key),
      "PR, main or workflow identity changed during collection",
    );
    checkTime();
    return {
      ...evaluateValidation({
        repository,
        workflowId,
        pull,
        diff,
        candidates,
        inventoryComplete: true,
      }),
      observation: {
        repository,
        pull: number,
        base: trustedCommit,
        head: pull.head.sha,
        merge: pull.merge_commit_sha,
        workflowId,
        runs: candidates.map(({ run }) => run.id),
        requests,
      },
    };
  } catch (error) {
    return {
      result: "indeterminate",
      reason:
        error instanceof Uncertain
          ? error.message
          : "Native API or local Git evidence could not be verified",
    };
  }
}
