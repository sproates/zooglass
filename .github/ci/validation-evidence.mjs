// Pure, read-only qualification. This module never collects or publishes results.
import { assessRun } from "./run-provenance.mjs";
import { selectChecks, suites } from "./selection.mjs";

const selectionSteps = [
  "Run node --test .github/ci/*.test.mjs",
  "Run node .github/ci/select.mjs",
  "Run node .github/ci/docs.mjs",
];
const gateSteps = [
  "Require successful selection",
  "Run node .github/ci/gate.mjs",
];
const staticDemoSteps = [
  "Run ./.github/actions/setup-maven",
  "Run npm ci",
  "Run npm run prepare:client",
  "Run npm run prepare:outbox",
  "Run npm run test:outbox",
  "Build ZooGlass once before service tests",
  "Run npm run test:client",
  "Run npm run lint",
  "Run npm run format:check",
  "Verify offline HA qualification audit",
  "Build demo assets once",
  "Add demo-unit coverage without repeating core tests",
  "Run npx tsc -p tsconfig.json",
];
// GitHub leaves this job-name expression unevaluated when the whole run skips.
// A changed native shape needs qualification, not a permissive name match.
const skippedJobNames = new Set([
  "select",
  "java",
  "workbench",
  "rabbitmq",
  "github.event_name == 'workflow_dispatch' && 'manual-validation' || (github.event_name == 'pull_request' && github.event.action == 'edited' && !github.event.changes.base && (github.event.changes.title || github.event.changes.body)) && 'metadata-validation' || 'validation-gate'",
]);
const activeStatuses = new Set([
  "queued",
  "in_progress",
  "waiting",
  "pending",
  "requested",
]);
const positiveInteger = (value) => Number.isSafeInteger(value) && value > 0;
const succeeded = (item) =>
  item.status === "completed" && item.conclusion === "success";
const indeterminate = (reason) => ({ result: "indeterminate", reason });

function validDiff(diff, pull) {
  if (
    diff?.complete !== true ||
    diff.base !== pull.base.sha ||
    diff.head !== pull.head?.sha ||
    diff.merge !== pull.merge_commit_sha ||
    !Array.isArray(diff.paths) ||
    diff.paths.length > 10000
  )
    return false;
  const unique = new Set();
  for (const path of diff.paths) {
    if (
      typeof path !== "string" ||
      !path ||
      path.length > 4096 ||
      path.startsWith("/") ||
      path.includes("\0") ||
      path.split("/").some((part) => !part || part === "." || part === "..") ||
      unique.has(path)
    )
      return false;
    unique.add(path);
  }
  return true;
}

function validJobs(jobs) {
  if (!Array.isArray(jobs) || !jobs.length || jobs.length > 1000) return false;
  const ids = new Set();
  const jobNames = new Set();
  for (const job of jobs) {
    if (
      !job ||
      !positiveInteger(job.id) ||
      ids.has(job.id) ||
      typeof job.name !== "string" ||
      !job.name ||
      job.name.length > 512 ||
      jobNames.has(job.name) ||
      !Array.isArray(job.steps) ||
      job.steps.length > 100
    )
      return false;
    ids.add(job.id);
    jobNames.add(job.name);
    const names = new Set();
    for (const step of job.steps) {
      if (
        !step ||
        typeof step.name !== "string" ||
        !step.name ||
        step.name.length > 512 ||
        names.has(step.name)
      )
        return false;
      names.add(step.name);
    }
  }
  return jobNames.has("select");
}

function requiredSteps(jobs, name, required) {
  const matches = jobs.filter((job) => job.name === name);
  if (matches.length !== 1 || !succeeded(matches[0])) return false;
  return required.every((name) =>
    matches[0].steps.some((step) => step.name === name && succeeded(step)),
  );
}

function checkScope(jobs, scope) {
  if (
    !requiredSteps(jobs, "select", selectionSteps) ||
    !requiredSteps(jobs, "validation-gate", gateSteps)
  )
    return false;
  return (
    scope === "documentation" ||
    (requiredSteps(jobs, "workbench / test-and-build", staticDemoSteps) &&
      requiredSteps(jobs, "workbench / workbench-gate", [
        "Run node .github/ci/gate.mjs",
      ]))
  );
}

export function validationScope(paths) {
  const plan = selectChecks(paths);
  const selected = suites.filter((suite) => plan[suite]);
  return !selected.length
    ? "documentation"
    : selected.length === 2 && plan.static && plan.demo
      ? "static-and-demo"
      : undefined;
}

/**
 * A bounded snapshot for ONE current main PR/merge and ONE workflow identity.
 * The trusted provider must bind the complete diff (both sides of renames) and
 * all relevant native run attempts/jobs. Completeness flags are preconditions,
 * not proof. This function cannot close API-read or publication races.
 */
export function evaluateValidation(input = {}) {
  if (!input || typeof input !== "object")
    return indeterminate("Missing snapshot");
  const { repository, workflowId, pull, diff, candidates, inventoryComplete } =
    input;
  if (
    pull?.state !== "open" ||
    pull.base?.ref !== "main" ||
    !positiveInteger(workflowId)
  )
    return indeterminate(
      "Expected an open main PR and concrete workflow identity",
    );
  if (!validDiff(diff, pull))
    return indeterminate("Missing, invalid or unbound complete diff");
  const scope = validationScope(diff.paths);
  if (!scope)
    return { result: "unsupported", reason: "Scope is not qualified" };
  if (
    inventoryComplete !== true ||
    !Array.isArray(candidates) ||
    candidates.length > 100
  )
    return indeterminate(
      "Candidate inventory is incomplete or exceeds its bound",
    );

  const observed = [];
  const numbers = new Map();
  const ids = new Map();
  const attempts = new Set();
  for (const candidate of candidates) {
    if (!candidate) return indeterminate("Missing candidate");
    const { run, jobs, commit } = candidate;
    if (
      !run ||
      run.workflow_id !== workflowId ||
      !positiveInteger(run.run_number) ||
      !Array.isArray(run.referenced_workflows) ||
      run.referenced_workflows.length !== 2 ||
      run.referenced_workflows.some(
        (reference) =>
          !reference ||
          typeof reference.path !== "string" ||
          reference.path.length > 512 ||
          typeof reference.ref !== "string" ||
          reference.ref.length > 128,
      ) ||
      candidate.inventoryComplete !== true ||
      !validJobs(jobs)
    )
      return indeterminate("Missing or incomplete native run/job evidence");
    if (
      run.status !== "completed" &&
      (!activeStatuses.has(run.status) || run.conclusion !== null)
    )
      return indeterminate("Unknown or contradictory native run status");
    const key = `${run.id}/${run.run_attempt}`;
    if (
      attempts.has(key) ||
      (numbers.has(run.run_number) && numbers.get(run.run_number) !== run.id) ||
      (ids.has(run.id) && ids.get(run.id) !== run.run_number)
    )
      return indeterminate("Ambiguous run ordering or duplicate attempt");
    attempts.add(key);
    numbers.set(run.run_number, run.id);
    ids.set(run.id, run.run_number);
    let assessment;
    try {
      assessment = assessRun(run, jobs, commit, pull, repository);
    } catch {
      return indeterminate("Native identity could not be verified");
    }
    if (!assessment.currentHashes)
      return indeterminate("Evidence is for another head, base or merge");
    observed.push({ run, jobs, assessment });
  }

  observed.sort(
    (a, b) =>
      b.run.run_number - a.run.run_number ||
      b.run.run_attempt - a.run.run_attempt,
  );
  const seen = new Set();
  for (const { run, jobs, assessment } of observed) {
    if (seen.has(run.id)) continue;
    seen.add(run.id);
    const allSkipped =
      run.status === "completed" &&
      run.conclusion === "skipped" &&
      jobs.every(
        (job) => job.status === "completed" && job.conclusion === "skipped",
      );
    if (allSkipped) {
      if (
        jobs.length !== skippedJobNames.size ||
        jobs.some(
          (job) => !skippedJobNames.has(job.name) || job.steps.length !== 0,
        )
      )
        return indeterminate("Incomplete or contradictory skipped workflow");
      // A skipped rerun cannot restore any earlier pass; its cause is unknown.
      if (run.run_attempt > 1)
        return indeterminate("Skipped rerun requires reconciliation");
      continue;
    }
    const identity = { run: run.id, attempt: run.run_attempt, scope };
    if (run.status !== "completed") return { ...identity, result: "pending" };
    if (!assessment.passed) return { ...identity, result: "not-passed" };
    if (!checkScope(jobs, scope))
      return { ...identity, result: "insufficient-scope" };
    return { ...identity, result: "observed-pass" };
  }
  return indeterminate("No genuine validation evidence");
}
