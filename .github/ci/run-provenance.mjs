// Read-only qualification. This module neither publishes statuses nor authorises merges.
const sha = /^[0-9a-f]{40}$/;
const localWorkflows = ["zooglass.yml", "workbench.yml"];

export function identifyRun(run, repository) {
  if (run.event !== "pull_request" || run.path !== ".github/workflows/ci.yml")
    throw new Error("Expected native pull_request Validation run");
  if (
    !Number.isSafeInteger(run.id) ||
    run.id < 1 ||
    !sha.test(run.head_sha) ||
    !Number.isSafeInteger(run.run_attempt) ||
    run.run_attempt < 1
  )
    throw new Error("Invalid run identity");
  const references = run.referenced_workflows ?? [];
  const identities = localWorkflows.map((file) => {
    const prefix = `${repository}/.github/workflows/${file}@`;
    const matches = references.filter((entry) => entry.path.startsWith(prefix));
    if (matches.length !== 1)
      throw new Error(`Missing or ambiguous native reference: ${file}`);
    const reference = matches[0];
    const match = /^refs\/pull\/([1-9][0-9]*)\/merge$/.exec(reference.ref);
    if (
      !match ||
      !sha.test(reference.sha) ||
      reference.path !== prefix + reference.sha
    )
      throw new Error("Invalid native merge reference");
    const number = Number(match[1]);
    if (!Number.isSafeInteger(number))
      throw new Error("Invalid pull request number");
    return { number, merge: reference.sha };
  });
  if (
    identities.some(
      (value) =>
        value.number !== identities[0].number ||
        value.merge !== identities[0].merge,
    )
  )
    throw new Error("Reusable workflows disagree about the tested merge");
  return { ...identities[0], head: run.head_sha, attempt: run.run_attempt };
}

export function assessRun(run, jobs, commit, pull, repository) {
  const identity = identifyRun(run, repository);
  if (
    commit.sha !== identity.merge ||
    commit.parents?.length !== 2 ||
    !sha.test(commit.parents[0].sha) ||
    commit.parents[1].sha !== identity.head
  )
    throw new Error("Native merge commit does not bind the recorded head");
  if (
    pull.number !== identity.number ||
    pull.base?.repo?.full_name !== repository
  )
    throw new Error("Pull request repository identity differs");
  if (
    jobs.some(
      (job) =>
        job.run_id !== run.id ||
        job.run_attempt !== identity.attempt ||
        job.head_sha !== identity.head,
    )
  )
    throw new Error("Job evidence belongs to another run or attempt");
  const selection = jobs.filter((job) => job.name === "select");
  const gates = jobs.filter((job) => job.name === "validation-gate");
  const currentHashes =
    pull.state === "open" &&
    pull.head.sha === identity.head &&
    pull.base.sha === commit.parents[0].sha &&
    pull.merge_commit_sha === identity.merge;
  // A metadata-only run has no successful selection/gate, even if GitHub calls the run successful.
  const passed =
    run.status === "completed" &&
    run.conclusion === "success" &&
    selection.length === 1 &&
    selection[0].status === "completed" &&
    selection[0].conclusion === "success" &&
    gates.length === 1 &&
    gates[0].status === "completed" &&
    gates[0].conclusion === "success";
  return {
    ...identity,
    base: commit.parents[0].sha,
    currentHashes,
    passed,
    result: !currentHashes
      ? "historical-or-stale"
      : passed
        ? "current-hashes-success-observed"
        : "not-passed",
  };
}

export function collectRun(get, id, repository) {
  if (!Number.isSafeInteger(id) || id < 1)
    throw new Error("Invalid requested run ID");
  const latest = get(`actions/runs/${id}`);
  if (
    latest.id !== id ||
    !Number.isSafeInteger(latest.run_attempt) ||
    latest.run_attempt < 1
  )
    throw new Error("Fetched run differs from requested identity");
  const run = get(`actions/runs/${id}/attempts/${latest.run_attempt}`);
  if (run.id !== id || run.run_attempt !== latest.run_attempt)
    throw new Error("Fetched attempt differs from requested run identity");
  const identity = identifyRun(run, repository);
  const jobs = [];
  let expected;
  for (let page = 1; page <= 10; page++) {
    const response = get(
      `actions/runs/${id}/attempts/${identity.attempt}/jobs?per_page=100&page=${page}`,
    );
    if (
      !Number.isSafeInteger(response.total_count) ||
      response.total_count < 0 ||
      response.total_count > 1000 ||
      !Array.isArray(response.jobs) ||
      response.jobs.length > 100 ||
      (expected !== undefined && expected !== response.total_count)
    )
      throw new Error("Invalid or changing job inventory");
    expected = response.total_count;
    jobs.push(...response.jobs);
    if (jobs.length > expected)
      throw new Error("Job inventory exceeds reported count");
    if (jobs.length === expected) return { run, jobs, identity };
    if (response.jobs.length === 0) throw new Error("Incomplete job inventory");
  }
  throw new Error("Job inventory exceeds probe page bound");
}
