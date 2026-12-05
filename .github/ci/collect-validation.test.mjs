import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { collectValidation } from "./collect-validation.mjs";

const native = JSON.parse(
  readFileSync(
    new URL("./fixtures/validation-runs.json", import.meta.url),
    "utf8",
  ),
);
const forks = JSON.parse(
  readFileSync(new URL("./fixtures/fork-runs.json", import.meta.url), "utf8"),
);
function fixture(name = "staticDemo", source = native[name]) {
  const { candidate, pull } = structuredClone(source);
  const repository = "sproates/zooglass";
  // Older same-repository fixtures omit repository IDs; supply explicit synthetic identities.
  pull.head.repo ??= { id: 1428640829, full_name: repository };
  pull.base.repo.id ??= 1428640829;
  pull.mergeable = true;
  candidate.run.repository ??= {
    id: pull.base.repo.id,
    full_name: pull.base.repo.full_name,
  };
  candidate.run.head_repository ??= {
    id: pull.head.repo.id,
    full_name: pull.head.repo.full_name,
  };
  const main = {
    ref: "refs/heads/main",
    object: { type: "commit", sha: pull.base.sha },
  };
  const workflow = {
    id: candidate.run.workflow_id,
    path: ".github/workflows/ci.yml",
    state: "active",
  };
  const runs = [candidate.run];
  const records = new Map([[candidate.run.id, candidate]]);
  const calls = [];
  let hook = (_path, response) => response;
  const get = (path) => {
    calls.push(path);
    let response;
    if (path === "git/ref/heads/main") response = main;
    else if (path === "actions/workflows/ci.yml") response = workflow;
    else if (path === `pulls/${pull.number}`) response = pull;
    else if (path.startsWith(`actions/workflows/${workflow.id}/runs?`))
      response = { total_count: runs.length, workflow_runs: runs };
    else {
      const match =
        /^actions\/runs\/(\d+)(?:\/attempts\/(\d+))?(\/jobs\?.*)?$/.exec(path);
      assert.ok(match, `Unexpected GET ${path}`);
      const record = records.get(Number(match[1]));
      assert.ok(record, `Unknown run ${match[1]}`);
      response = match[3]
        ? { total_count: record.jobs.length, jobs: record.jobs }
        : record.run;
    }
    return hook(path, structuredClone(response));
  };
  const local = {
    commit: candidate.commit,
    paths:
      name === "documentation" || name === "fork"
        ? ["README.md"]
        : ["workbench/test/demo-unit/reset-input.test.ts"],
  };
  const input = {
    repository,
    number: pull.number,
    trustedCommit: pull.base.sha,
    get,
    readGit: () => structuredClone(local),
  };
  return {
    input,
    calls,
    runs,
    records,
    candidate,
    pull,
    main,
    workflow,
    local,
    hook: (fn) => {
      hook = fn;
    },
    collect: () => collectValidation(input),
  };
}

test("native complete evidence is read twice and passes without executing or publishing anything", () => {
  for (const name of ["documentation", "staticDemo"]) {
    const f = fixture(name);
    const result = f.collect();
    assert.equal(result.result, "observed-pass");
    assert.deepEqual(result.observation.runs, [f.candidate.run.id]);
    const listings = f.calls.filter((path) =>
      path.startsWith(`actions/workflows/${f.workflow.id}/runs?`),
    );
    assert.equal(listings.length, 2);
    assert.match(
      listings[0],
      new RegExp(`head_sha=${f.pull.head.sha}&per_page=100&page=1$`),
    );
    assert.equal(f.calls.filter((path) => path.includes("/jobs?")).length, 2);
    assert.equal(
      f.calls.filter((path) => path === `pulls/${f.pull.number}`).length,
      2,
    );
    assert.equal(f.calls.length, 14);
  }
});

test("missing repositories, unqualified main, conflicting merges and inactive or foreign workflows are refused", () => {
  for (const mutate of [
    (f) => {
      f.pull.head.repo = null;
    },
    (f) => {
      f.main.object.sha = "a".repeat(40);
    },
    (f) => {
      f.pull.base.sha = "a".repeat(40);
    },
    (f) => {
      f.pull.mergeable = null;
    },
    (f) => {
      f.workflow.state = "disabled_manually";
    },
    (f) => {
      f.workflow.path = ".github/workflows/other.yml";
    },
  ]) {
    const f = fixture();
    mutate(f);
    assert.equal(f.collect().result, "indeterminate");
    assert.ok(f.calls.length <= 3);
  }
});

test("unsupported merged changes and missing local objects never accept native green jobs", () => {
  const unsupported = fixture();
  unsupported.local.paths.push("workbench/package.json");
  assert.equal(unsupported.collect().result, "unsupported");
  assert.equal(unsupported.calls.length, 3);
  const missing = fixture();
  missing.input.readGit = () => {
    throw new Error("missing objects");
  };
  assert.equal(missing.collect().result, "indeterminate");
});

test("run enumeration refuses truncation, duplicate IDs, wrong head/workflow and unresolved early identity", () => {
  for (const mutate of [
    (r) => {
      r.total_count++;
    },
    (r) => {
      r.total_count = 21;
    },
    (r) => {
      r.workflow_runs.push(r.workflow_runs[0]);
      r.total_count = 2;
    },
    (r) => {
      r.workflow_runs[0].head_sha = "a".repeat(40);
    },
    (r) => {
      r.workflow_runs[0].workflow_id++;
    },
    (r) => {
      r.workflow_runs[0].referenced_workflows = [];
    },
  ]) {
    const f = fixture();
    f.hook((path, response) => {
      if (path.includes("/runs?")) mutate(response);
      return response;
    });
    assert.equal(f.collect().result, "indeterminate");
  }
});

test("only conclusively identified foreign PR or historical merge runs may be excluded", () => {
  for (const kind of ["foreign", "historical", "unresolved"]) {
    const f = fixture();
    const other = structuredClone(f.candidate.run);
    other.id++;
    other.run_number++;
    for (const reference of other.referenced_workflows) {
      if (kind === "foreign") reference.ref = "refs/pull/999/merge";
      if (kind === "historical") {
        reference.path = reference.path.replace(reference.sha, "a".repeat(40));
        reference.sha = "a".repeat(40);
      }
    }
    if (kind === "unresolved") other.referenced_workflows = [];
    f.runs.push(other);
    const result = f.collect();
    assert.equal(
      result.result,
      kind === "unresolved" ? "indeterminate" : "observed-pass",
    );
    assert.ok(
      !f.calls.some((path) => path.startsWith(`actions/runs/${other.id}`)),
    );
  }
});

test("a new attempt or changed run record cannot silently replace the opening inventory", () => {
  for (const field of ["run_attempt", "run_number", "workflow_id", "status"]) {
    const f = fixture();
    f.hook((path, response) => {
      if (path.startsWith("actions/runs/")) {
        if (field === "status") response.status = "in_progress";
        else response[field]++;
      }
      return response;
    });
    assert.equal(f.collect().result, "indeterminate");
  }
});

test("job or step changes in the repeated exact-attempt read refuse the snapshot", () => {
  for (const mutate of [
    (r) => {
      r.jobs[0].conclusion = "failure";
    },
    (r) => {
      r.jobs[0].steps[0].conclusion = "failure";
    },
    (r) => {
      r.jobs[0].steps[0].number = 999;
    },
    (r) => {
      r.jobs.pop();
      r.total_count--;
    },
    (r) => {
      r.total_count++;
    },
  ]) {
    const f = fixture();
    let reads = 0;
    f.hook((path, response) => {
      if (path.includes("/jobs?") && ++reads === 2) mutate(response);
      return response;
    });
    assert.equal(f.collect().result, "indeterminate");
  }
});

test("new runs and changed closing PR/main/workflow boundaries refuse the snapshot", () => {
  for (const endpoint of ["listing", "pull", "main", "workflow"]) {
    const f = fixture();
    let reads = 0;
    f.hook((path, response) => {
      const relevant =
        endpoint === "listing"
          ? path.includes("/runs?")
          : endpoint === "pull"
            ? path.startsWith("pulls/")
            : endpoint === "main"
              ? path === "git/ref/heads/main"
              : path === "actions/workflows/ci.yml";
      if (relevant && ++reads === 2) {
        if (endpoint === "listing") {
          const next = structuredClone(response.workflow_runs[0]);
          next.id++;
          next.run_number++;
          response.workflow_runs.push(next);
          response.total_count++;
        } else if (endpoint === "pull")
          response.merge_commit_sha = "a".repeat(40);
        else if (endpoint === "main") response.object.sha = "a".repeat(40);
        else response.id++;
      }
      return response;
    });
    assert.equal(f.collect().result, "indeterminate");
  }
});

test("read failures and shared time/request budgets cannot produce a partial pass", () => {
  const failed = fixture();
  failed.input.get = () => {
    throw new Error("transport failure");
  };
  assert.equal(failed.collect().result, "indeterminate");
  const slow = fixture();
  let time = 0;
  slow.input.now = () => (time += 10000);
  assert.match(slow.collect().reason, /60-second/);
  const many = fixture();
  for (let i = 1; i < 20; i++) {
    const next = structuredClone(many.candidate);
    next.run.id += i;
    next.run.run_number += i;
    for (const job of next.jobs) job.run_id = next.run.id;
    many.runs.push(next.run);
    many.records.set(next.run.id, next);
  }
  assert.match(many.collect().reason, /120-request/);
  assert.equal(many.calls.length, 120);
});

test("a contradictory latest-run detail cannot be hidden by a matching attempt endpoint", () => {
  const f = fixture();
  f.hook((path, response) => {
    if (path === `actions/runs/${f.candidate.run.id}`) {
      response.status = "in_progress";
      response.conclusion = null;
    }
    return response;
  });
  assert.equal(f.collect().result, "indeterminate");
});

test("endpoint-specific timestamps may differ but repeated attempt timestamps must agree", () => {
  const f = fixture();
  f.hook((path, response) => {
    if (path.includes("/attempts/") && !path.includes("/jobs?"))
      response.updated_at = "2026-12-05T15:05:34Z";
    return response;
  });
  assert.equal(f.collect().result, "observed-pass");
  const changed = fixture();
  let reads = 0;
  changed.hook((path, response) => {
    if (
      path.includes("/attempts/") &&
      !path.includes("/jobs?") &&
      ++reads === 2
    )
      response.updated_at = "2026-12-05T15:05:34Z";
    return response;
  });
  assert.equal(changed.collect().result, "indeterminate");
});

test("native fork evidence with empty pull arrays admits main and excludes the other PR", () => {
  const f = fixture("fork", forks.main);
  assert.deepEqual(f.candidate.run.pull_requests, []);
  f.runs.push(structuredClone(forks.shortcut.candidate.run));
  const result = f.collect();
  assert.equal(result.result, "observed-pass");
  assert.deepEqual(result.observation.runs, [47573924354]);
  assert.equal(
    f.calls.some((path) => path.startsWith("actions/runs/47573907369")),
    false,
  );
  const shortcut = fixture("fork", forks.shortcut);
  assert.equal(shortcut.collect().result, "indeterminate");
});

test("fork repository identities must be valid and consistent", () => {
  for (const mutate of [
    (p) => {
      p.head.repo = null;
    },
    (p) => {
      p.head.repo.id = 0;
    },
    (p) => {
      p.base.repo.id = null;
    },
    (p) => {
      p.head.repo.full_name = "bad/name/extra";
    },
    (p) => {
      p.head.repo.id = p.base.repo.id;
    },
    (p) => {
      p.head.repo.full_name = p.base.repo.full_name;
    },
    (p) => {
      p.head.repo.fork = false;
    },
  ]) {
    const f = fixture("fork", forks.main);
    mutate(f.pull);
    assert.equal(f.collect().result, "indeterminate");
  }
});

test("replaced fork repository or renamed source during collection refuses observation", () => {
  for (const change of [
    (p) => {
      p.head.repo.id++;
    },
    (p) => {
      p.base.repo.id++;
    },
    (p) => {
      p.head.repo.full_name = "another/fork";
    },
    (p) => {
      p.head.ref = "another-branch";
    },
  ]) {
    const f = fixture("fork", forks.main);
    let reads = 0;
    f.hook((path, response) => {
      if (path === `pulls/${f.pull.number}` && ++reads === 2) change(response);
      return response;
    });
    assert.equal(f.collect().result, "indeterminate");
  }
});

test("selected run repository identities must agree across list, detail and attempt", () => {
  for (const endpoint of ["all", "list", "detail", "attempt"]) {
    for (const field of ["repository", "head_repository"]) {
      const f = fixture("fork", forks.main);
      f.hook((path, response) => {
        if (path.includes("/jobs?")) return response;
        if (
          (endpoint === "all" || endpoint === "list") &&
          path.includes("/runs?")
        )
          response.workflow_runs[0][field].id++;
        if (
          (endpoint === "all" || endpoint === "detail") &&
          path === `actions/runs/${f.candidate.run.id}`
        )
          response[field].id++;
        if (
          (endpoint === "all" || endpoint === "attempt") &&
          path === `actions/runs/${f.candidate.run.id}/attempts/1`
        )
          response[field].id++;
        return response;
      });
      assert.equal(
        f.collect().result,
        "indeterminate",
        `${endpoint}: ${field}`,
      );
    }
  }
});
