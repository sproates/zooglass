import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

const workflow = readFileSync(
  process.env.CI_WORKFLOW_FILE ??
    new URL("../workflows/ci.yml", import.meta.url),
  "utf8",
);
const group = workflow.match(/^  group: (.+)$/m)[1];
const cancel = workflow.match(/^  cancel-in-progress: (.+)$/m)[1];
const selection = workflow.match(/    if: >-\n((?:      .*\n)+)/)[1].trim();
const gate = workflow.split("  validation-gate:\n")[1];
const name = gate.match(/^    name: (.+)$/m)[1];
const gateCondition = gate.match(/^    if: (.+)$/m)[1];

// These workflow expressions use only JS-compatible boolean operators plus
// format/contains. Evaluate the actual YAML values, not a second routing policy.
// This is deliberately not a general GitHub expression or YAML interpreter;
// the live PR probe separately verifies GitHub's scheduler/check-context behaviour.
function evaluate(
  expression,
  github,
  needs = { select: { result: "success" } },
) {
  // GitHub resolves absent context properties without throwing.
  const optionalProperties = expression.replace(
    /\bgithub(?:\.[A-Za-z_]\w*)+/g,
    (path) => path.replaceAll(".", "?."),
  );
  return runInNewContext(optionalProperties, {
    github,
    needs,
    always: () => true,
    contains: (text, part) => text.toLowerCase().includes(part.toLowerCase()),
    format: (text, value) => text.replace("{0}", String(value)),
  });
}
function interpolate(template, github) {
  return template.replace(/\$\{\{(.*?)\}\}/g, (_, expression) =>
    String(evaluate(expression, github)),
  );
}
function context(action, changes = {}, overrides = {}) {
  return {
    event_name: "pull_request",
    run_id: 100,
    head_ref: "fix/example",
    base_ref: "main",
    event: { action, changes, pull_request: { number: 42 } },
    ...overrides,
  };
}
function routing(github) {
  return {
    selected: Boolean(evaluate(selection, github)),
    group: interpolate(group, github),
    cancel: interpolate(cancel, github) === "true",
    check: interpolate(name, github),
  };
}

test("non-main title/body edits remain isolated from code validation", () => {
  const active = routing(
    context("synchronize", {}, { base_ref: "integration/example" }),
  );
  for (const changes of [
    { title: { from: "old" } },
    { body: { from: "old" } },
    { title: { from: "old" }, body: { from: "old" } },
  ]) {
    const event = context("edited", changes, {
      base_ref: "integration/example",
    });
    const metadata = routing(event);
    assert.equal(metadata.selected, false);
    assert.notEqual(metadata.group, active.group);
    assert.notEqual(metadata.check, "validation-gate");
    assert.notEqual(metadata.group, routing({ ...event, run_id: 101 }).group);
    assert.equal(
      evaluate(gateCondition, event, { select: { result: "skipped" } }),
      false,
    );
  }
});

test("event subscriptions retain retargeting and code updates", () => {
  const types = workflow
    .match(/types: \[([^\]]+)\]/)[1]
    .split(",")
    .map((value) => value.trim());
  assert.deepEqual(types, ["opened", "synchronize", "reopened", "edited"]);
});

test("code, reopening, retargeting and unclassified edits retain validation", () => {
  for (const action of ["opened", "synchronize", "reopened", "edited"]) {
    const event = routing(context(action));
    assert.equal(event.selected, true);
    assert.equal(event.group, "validation-pull_request-42");
    assert.equal(event.cancel, true);
    assert.equal(event.check, "validation-gate");
  }
  const absentChanges = context("edited");
  delete absentChanges.event.changes;
  assert.equal(routing(absentChanges).selected, true);
  assert.equal(routing(absentChanges).check, "validation-gate");
  for (const changes of [
    { base: { ref: { from: "integration/example" } } },
    { base: { ref: { from: "integration/example" } }, body: { from: "old" } },
    { unknown: { from: "old" } },
  ]) {
    const event = routing(context("edited", changes));
    assert.equal(event.selected, true);
    assert.equal(event.group, "validation-pull_request-42");
    assert.equal(event.check, "validation-gate");
  }
});

test("retargeting into main overrides shortcuts; manual runs stay separate", () => {
  const changes = { base: { ref: { from: "feature/no-ci/example" } } };
  assert.equal(
    routing(context("edited", changes, { head_ref: "feature/no-ci/example" }))
      .selected,
    true,
  );
  assert.equal(
    routing(
      context(
        "synchronize",
        {},
        {
          head_ref: "feature/no-ci/example",
          base_ref: "integration/example",
        },
      ),
    ).selected,
    false,
  );
  const manual = context(
    undefined,
    {},
    {
      event_name: "workflow_dispatch",
      event: {},
      head_ref: "",
      base_ref: "",
    },
  );
  const result = routing(manual);
  assert.equal(result.selected, true);
  assert.equal(result.group, "validation-workflow_dispatch-100");
  assert.equal(result.cancel, false);
  assert.equal(result.check, "manual-validation");
});

test("failed selection still reaches the real required gate", () => {
  const event = context("synchronize");
  assert.equal(
    evaluate(gateCondition, event, { select: { result: "failure" } }),
    true,
  );
  assert.equal(interpolate(name, event), "validation-gate");
  assert.match(gate, /run: test "\$SELECTION" = success/);
});

test("main text edits run genuine validation and supersede earlier PR runs", () => {
  for (const changes of [
    { title: { from: "old" } },
    { body: { from: "old" } },
    { title: { from: "old" }, body: { from: "old" } },
  ]) {
    for (const head_ref of [
      "fix/example",
      "test/no-ci/example",
      "test/core-ci/example",
    ]) {
      const event = context("edited", changes, { head_ref });
      assert.deepEqual(routing(event), {
        selected: true,
        group: "validation-pull_request-42",
        cancel: true,
        check: "validation-gate",
      });
      assert.equal(
        evaluate(gateCondition, event, { select: { result: "failure" } }),
        true,
      );
    }
  }
});

test("combined text and non-main retarget edits retain genuine validation", () => {
  const event = context(
    "edited",
    { base: { ref: { from: "integration/old" } }, body: { from: "old" } },
    { base_ref: "integration/new" },
  );
  assert.deepEqual(routing(event), {
    selected: true,
    group: "validation-pull_request-42",
    cancel: true,
    check: "validation-gate",
  });
});
