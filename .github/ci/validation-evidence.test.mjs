import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { evaluateValidation } from "./validation-evidence.mjs";

const fixtures = JSON.parse(
  readFileSync(
    new URL("./fixtures/validation-runs.json", import.meta.url),
    "utf8",
  ),
);
function snapshot(name = "documentation") {
  const { candidate, pull } = structuredClone(fixtures[name]);
  return {
    repository: "sproates/zooglass",
    workflowId: candidate.run.workflow_id,
    pull,
    diff: {
      complete: true,
      base: pull.base.sha,
      head: pull.head.sha,
      merge: pull.merge_commit_sha,
      paths:
        name === "documentation" || name === "metadata"
          ? ["docs/ci-validation.md"]
          : ["workbench/test/demo-unit/reset-input.test.ts"],
    },
    inventoryComplete: true,
    candidates: [candidate],
  };
}
function newer(candidate, conclusion = "success") {
  const copy = structuredClone(candidate);
  copy.run.id++;
  copy.run.run_number++;
  copy.run.conclusion = conclusion;
  for (const job of copy.jobs) job.run_id = copy.run.id;
  return copy;
}
function rerun(candidate) {
  const copy = structuredClone(candidate);
  copy.run.run_attempt++;
  for (const job of copy.jobs) job.run_attempt = copy.run.run_attempt;
  return copy;
}
const result = (value) => evaluateValidation(value).result;

test("native documentation and corrected static/demo snapshots satisfy their independent scopes", () => {
  assert.deepEqual(evaluateValidation(snapshot()), {
    run: 47505352797,
    attempt: 1,
    scope: "documentation",
    result: "observed-pass",
  });
  assert.deepEqual(evaluateValidation(snapshot("staticDemo")), {
    run: 47518956108,
    attempt: 1,
    scope: "static-and-demo",
    result: "observed-pass",
  });
});

test("native Java-only pass is insufficient after same-merge retarget; newer main failure wins", () => {
  const value = snapshot("mainFailure");
  const java = structuredClone(fixtures.javaOnly.candidate);
  value.candidates = [java];
  assert.equal(result(value), "insufficient-scope");
  value.candidates.push(structuredClone(fixtures.mainFailure.candidate));
  assert.equal(result(value), "not-passed");
  value.candidates.reverse();
  assert.equal(evaluateValidation(value).run, 47512526177);
});

test("native completed all-skipped metadata adds no validation evidence", () => {
  const value = snapshot();
  value.candidates.push(structuredClone(fixtures.metadata.candidate));
  assert.equal(evaluateValidation(value).run, 47505352797);
  assert.equal(result(snapshot("metadata")), "indeterminate");
});

test("required native steps and gates cannot be skipped, absent or duplicated behind green jobs", () => {
  for (const [name, jobName, stepName] of [
    ["documentation", "select", "Run node .github/ci/docs.mjs"],
    ["documentation", "select", "Run node --test .github/ci/*.test.mjs"],
    ["documentation", "validation-gate", "Require successful selection"],
    [
      "staticDemo",
      "workbench / test-and-build",
      "Run ./.github/actions/setup-maven",
    ],
    [
      "staticDemo",
      "workbench / test-and-build",
      "Build ZooGlass once before service tests",
    ],
    ["staticDemo", "workbench / test-and-build", "Build demo assets once"],
    [
      "staticDemo",
      "workbench / test-and-build",
      "Add demo-unit coverage without repeating core tests",
    ],
    [
      "staticDemo",
      "workbench / workbench-gate",
      "Run node .github/ci/gate.mjs",
    ],
  ]) {
    for (const mutation of ["skip", "remove", "duplicate"]) {
      const value = snapshot(name);
      const job = value.candidates[0].jobs.find((job) => job.name === jobName);
      const step = job.steps.find((step) => step.name === stepName);
      if (mutation === "skip") step.conclusion = "skipped";
      if (mutation === "remove")
        job.steps = job.steps.filter((item) => item !== step);
      if (mutation === "duplicate") job.steps.push({ ...step });
      assert.notEqual(
        result(value),
        "observed-pass",
        `${name}: ${stepName} ${mutation}`,
      );
    }
  }
});

test("synthetic delivery order and completion timestamps cannot promote an older success", () => {
  for (const conclusion of ["failure", "cancelled", "timed_out"]) {
    const value = snapshot();
    const old = value.candidates[0];
    old.run.updated_at = "2099-01-01T00:00:00Z";
    const next = newer(old, conclusion);
    next.run.updated_at = "2000-01-01T00:00:00Z";
    for (const candidates of [
      [old, next],
      [next, old],
    ]) {
      value.candidates = candidates;
      assert.equal(result(value), "not-passed");
      assert.equal(evaluateValidation(value).run, next.run.id);
    }
  }
});

test("a newer active, unknown or insufficient-scope attempt blocks fallback", () => {
  const value = snapshot("staticDemo");
  const old = value.candidates[0];
  const next = newer(old);
  value.candidates.push(next);
  next.run.status = "in_progress";
  next.run.conclusion = null;
  assert.equal(result(value), "pending");
  next.jobs = [];
  assert.equal(result(value), "indeterminate");
  next.jobs = structuredClone(old.jobs).map((job) => ({
    ...job,
    run_id: next.run.id,
  }));
  next.run.status = "completed";
  next.run.conclusion = "success";
  next.jobs.find((job) => job.name === "workbench / test-and-build").steps = [];
  assert.equal(result(value), "insufficient-scope");
});

test("latest attempt wins within its run; an older run's later retry cannot overtake a newer run", () => {
  const value = snapshot();
  const old = value.candidates[0];
  const retry = rerun(old);
  retry.run.conclusion = "failure";
  value.candidates.push(retry);
  assert.equal(result(value), "not-passed");
  assert.equal(evaluateValidation(value).attempt, 2);
  retry.run.conclusion = "success";
  const next = newer(old, "failure");
  value.candidates.push(next);
  assert.equal(evaluateValidation(value).run, next.run.id);
  assert.equal(result(value), "not-passed");
});

test("skipped reruns require reconciliation and cannot resurrect earlier passes", () => {
  const value = snapshot();
  const skipped = structuredClone(fixtures.metadata.candidate);
  const retry = rerun(skipped);
  value.candidates.push(skipped, retry);
  assert.equal(result(value), "indeterminate");
});

test("complete diff must bind the current identities and preserve explicit supported scope", () => {
  for (const mutate of [
    (v) => {
      v.diff.complete = false;
    },
    (v) => {
      v.diff.base = "a".repeat(40);
    },
    (v) => {
      v.diff.head = "a".repeat(40);
    },
    (v) => {
      v.diff.merge = "a".repeat(40);
    },
    (v) => {
      v.diff.paths = null;
    },
    (v) => {
      v.diff.paths = ["../docs/a.md"];
    },
    (v) => {
      v.diff.paths = ["docs/a.md", "docs/a.md"];
    },
    (v) => {
      v.pull.base.ref = "development";
    },
    (v) => {
      v.pull.state = "closed";
    },
  ]) {
    const value = snapshot();
    mutate(value);
    assert.equal(result(value), "indeterminate");
  }
  const value = snapshot();
  value.diff.paths = [".github/workflows/ci.yml"];
  assert.equal(result(value), "unsupported");
  // A rename out of Java is still Java-related when the provider includes both sides.
  value.diff.paths = ["zooglass/src/test/java/Old.java", "docs/Old.md"];
  assert.equal(result(value), "unsupported");
});

test("foreign workflow, PR, attempt, head, base or merge evidence is refused", () => {
  for (const mutate of [
    (v) => {
      v.candidates[0].run.workflow_id++;
    },
    (v) => {
      v.workflowId = undefined;
    },
    (v) => {
      v.candidates[0].run.event = "workflow_dispatch";
    },
    (v) => {
      v.pull.number++;
    },
    (v) => {
      v.candidates[0].jobs[0].run_attempt++;
    },
    (v) => {
      v.candidates[0].run.head_sha = "f".repeat(40);
    },
    (v) => {
      v.candidates[0].commit.parents[0].sha = "f".repeat(40);
    },
    (v) => {
      v.candidates[0].commit.sha = "f".repeat(40);
    },
  ]) {
    const value = snapshot();
    mutate(value);
    assert.equal(result(value), "indeterminate");
  }
});

test("missing, malformed, duplicate, conflicting and oversized inventories cannot pass", () => {
  for (const mutate of [
    (v) => {
      v.inventoryComplete = false;
    },
    (v) => {
      v.candidates = [];
    },
    (v) => {
      v.candidates = [null];
    },
    (v) => {
      v.candidates[0].inventoryComplete = false;
    },
    (v) => {
      v.candidates[0].jobs = [null];
    },
    (v) => {
      v.candidates[0].jobs.push(v.candidates[0].jobs[0]);
    },
    (v) => {
      v.candidates[0].jobs[0].steps = [null];
    },
    (v) => {
      v.candidates.push(structuredClone(v.candidates[0]));
    },
    (v) => {
      const c = newer(v.candidates[0]);
      c.run.run_number--;
      v.candidates.push(c);
    },
    (v) => {
      const c = rerun(v.candidates[0]);
      c.run.run_number++;
      v.candidates.push(c);
    },
    (v) => {
      v.candidates[0].run.run_number = 0;
    },
    (v) => {
      v.candidates = Array(101).fill(v.candidates[0]);
    },
    (v) => {
      v.candidates[0].jobs = Array(1001).fill(v.candidates[0].jobs[0]);
    },
    (v) => {
      v.candidates[0].jobs[0].steps = Array(101).fill(
        v.candidates[0].jobs[0].steps[0],
      );
    },
    (v) => {
      v.diff.paths = Array(10001).fill("docs/a.md");
    },
    (v) => {
      v.diff.paths = ["x".repeat(4097)];
    },
  ]) {
    const value = snapshot();
    mutate(value);
    assert.equal(result(value), "indeterminate");
  }
  assert.equal(result(undefined), "indeterminate");
  assert.equal(result(null), "indeterminate");
});

test("an incomplete skipped inventory cannot hide a newer run", () => {
  const value = snapshot();
  const skipped = structuredClone(fixtures.metadata.candidate);
  skipped.jobs = skipped.jobs.filter((job) => job.name !== "select");
  value.candidates.push(skipped);
  assert.equal(result(value), "indeterminate");
});

test("a skipped select alone or executed steps cannot establish an all-skipped workflow", () => {
  for (const mutate of [
    (c) => {
      c.jobs = c.jobs.filter((job) => job.name === "select");
    },
    (c) => {
      c.jobs[0].steps.push({
        name: "Unexpected execution",
        status: "completed",
        conclusion: "success",
      });
    },
  ]) {
    const value = snapshot();
    const skipped = structuredClone(fixtures.metadata.candidate);
    mutate(skipped);
    value.candidates.push(skipped);
    assert.equal(result(value), "indeterminate");
  }
});

test("reusable reference inventories are bounded before native identity assessment", () => {
  const value = snapshot();
  value.candidates[0].run.referenced_workflows.push(
    ...Array(1001).fill({ path: "unrelated/workflow", ref: "ignored" }),
  );
  assert.equal(result(value), "indeterminate");
});

test("unknown status or a concluded active run is indeterminate, not live progress", () => {
  for (const status of [undefined, "unknown", "in_progress"]) {
    const value = snapshot();
    value.candidates[0].run.status = status;
    assert.equal(result(value), "indeterminate");
  }
});
