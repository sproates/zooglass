import { existsSync, readFileSync } from "node:fs";
import test from "node:test";
import assert from "node:assert/strict";
import { selectChecks, suites, requiredResultErrors } from "./selection.mjs";
const selected = (paths) => suites.filter((name) => selectChecks(paths)[name]);
test("documentation anywhere is cheap, including archived images", () => {
  assert.deepEqual(
    selected([
      "README.md",
      "zooglass/README.md",
      "workbench/docs/source-map.md",
      "demos/vehicle-tracker/docs/run.png",
      "docs/diagrams/overview.svg",
    ]),
    [],
  );
});

test("demo-only CI prepares the JVM and assets before running the interactive terminal test", () => {
  const plan = selectChecks([
    "workbench/test/demo-unit/order-terminal.test.ts",
  ]);
  assert.deepEqual(
    suites.filter((suite) => plan[suite]),
    ["static", "demo"],
  );
  const workflow = readFileSync(
    new URL("../workflows/workbench.yml", import.meta.url),
    "utf8",
  );
  const steps = workflow.split("  ha-faults:")[0].split("\n      - ");
  function stepIndex(command, condition) {
    const index = steps.findIndex((step) => step.includes(command));
    assert.ok(index >= 0, `Missing ${command}`);
    assert.equal(
      steps[index].match(/^        if: (.+)$/m)?.[1],
      condition,
      command,
    );
    return index;
  }
  const demo = "fromJSON(inputs.plan).demo";
  const core = "fromJSON(inputs.plan).core";
  const service = `${core} || ${demo} || (fromJSON(inputs.plan).reconnect && !fromJSON(inputs.plan).browser)`;
  const setup = stepIndex("uses: ./.github/actions/setup-maven", service);
  const prepare = stepIndex("run: npm run prepare:service", service);
  const assets = stepIndex("run: npm run build:browser", demo);
  const test = stepIndex("test/demo-unit/*.test.ts", demo);
  assert.ok(setup < prepare && prepare < test && assets < test);
  stepIndex("run: npm run prepare:kafka", core);
  stepIndex("run: npm run prepare:rabbitmq", core);
  assert.match(
    workflow,
    /^  timeline:\n    if: fromJSON\(inputs.plan\)\.core$/m,
  );
});
test("Java assertions need Java; core policy needs real service tests", () => {
  assert.deepEqual(
    selected(["zooglass/src/test/java/io/zooglass/ViewStoreTests.java"]),
    ["java"],
  );
  assert.deepEqual(
    selected(["zooglass/src/main/java/io/zooglass/runtime/ClockRollback.java"]),
    ["java", "core"],
  );
});
test("protocol changes retain browser consumer verification", () => {
  assert.deepEqual(
    selected([
      "zooglass/src/main/java/io/zooglass/delivery/OutboundWriter.java",
    ]),
    ["java", "core", "browser"],
  );
});
test("UI changes check consumers but do not rerun Java tests", () => {
  assert.deepEqual(selected(["demos/vehicle-tracker/pages/basic/index.html"]), [
    "static",
    "core",
    "demo",
    "browser",
    "engines",
  ]);
});
test("mixed paths union checks; unknown modules, helpers and fixtures are conservative", () => {
  for (const path of [
    "zooglass/src/main/java/io/zooglass/NewStrategy.java",
    "workbench/test/support/new-helper.ts",
    "zooglass/src/main/resources/views.json",
    "workbench/package-lock.json",
    ".github/workflows/ci.yml",
    "old-location/app.ts",
  ]) {
    assert.deepEqual(selected([path]), suites);
  }
  assert.deepEqual(
    selected([
      "zooglass/src/main/java/io/zooglass/runtime/ViewTransitions.java",
      "demos/vehicle-tracker/src/view.ts",
    ]),
    ["java", "static", "core", "demo", "browser", "engines"],
  );
});
test("deleted and renamed paths remain inputs; executable JSON is not documentation", () => {
  assert.deepEqual(
    selected(["old-location/app.ts", "demos/vehicle-tracker/src/view.ts"]),
    suites,
  );
  assert.ok(
    selectChecks(["workbench/scenarios/vehicle-browser-basic.json"]).browser,
  );
});
test("forced full selection overrides empty and docs-only diffs", () => {
  for (const paths of [[], ["README.md"]]) {
    const plan = selectChecks(paths, { forceFull: true });
    assert.ok(suites.every((name) => plan[name]));
  }
});
test("gate rejects failed, cancelled, skipped and missing selected jobs", () => {
  const plan = selectChecks([
    "zooglass/src/main/java/io/zooglass/runtime/ViewTransitions.java",
  ]);
  const groups = {
    java: ["java"],
    standard: ["core", "demo", "static"],
    browser: ["browser"],
  };
  for (const result of ["failure", "cancelled", "skipped", undefined]) {
    assert.ok(
      requiredResultErrors(
        plan,
        { java: { result: "success" }, standard: { result } },
        groups,
      ).length,
    );
  }
  assert.deepEqual(
    requiredResultErrors(
      plan,
      { java: { result: "success" }, standard: { result: "success" } },
      groups,
    ),
    [],
  );
});

test("Workbench gate requires timeline and HA jobs whenever core is selected", () => {
  const workflow = readFileSync(
    new URL("../workflows/workbench.yml", import.meta.url),
    "utf8",
  );
  // Read the mapping actually passed to gate.mjs, rather than a test-only copy.
  const groups = JSON.parse(workflow.match(/GROUPS: '([^']+)'/)[1]);
  const successful = Object.fromEntries(
    Object.keys(groups).map((job) => [job, { result: "success" }]),
  );
  for (const job of ["timeline", "ha-faults"]) {
    for (const result of ["failure", "cancelled", "skipped", undefined]) {
      const results = { ...successful, [job]: { result } };
      if (result === undefined) delete results[job];
      assert.equal(
        requiredResultErrors({ core: true }, results, groups).length,
        1,
        `${job} must pass when core is selected`,
      );
    }
    assert.deepEqual(
      requiredResultErrors({ core: true }, successful, groups),
      [],
    );
    assert.deepEqual(
      requiredResultErrors(
        { static: true },
        { ...successful, [job]: { result: "skipped" } },
        groups,
      ),
      [],
    );
    const needs = workflow.match(/workbench-gate:\s+needs:\s*\[([^\]]+)\]/)[1];
    assert.ok(
      needs
        .split(",")
        .map((job) => job.trim())
        .includes(job),
    );
  }
});

test("accepted update-strategy namespace keeps core validation on new modules", () => {
  assert.deepEqual(
    selected([
      "zooglass/src/main/java/io/zooglass/strategy/update/LatestBySequence.java",
    ]),
    ["java", "core"],
  );
  assert.deepEqual(
    selected([
      "zooglass/src/main/java/io/zooglass/strategy/unknown/NewStrategy.java",
    ]),
    suites,
  );
});

test("unclassified text fixtures are not mistaken for documentation", () => {
  assert.deepEqual(selected(["workbench/test/fixtures/source.txt"]), suites);
});

test("current runtime and snapshot contract paths select their suites", () => {
  for (const [relative, expected] of [
    ["runtime/ViewCoordinator.java", ["java", "core", "browser"]],
    ["runtime/ClockRollback.java", ["java", "core"]],
    ["api/ViewSnapshot.java", ["java", "core", "browser"]],
    ["delivery/OutboundWriter.java", ["java", "core", "browser"]],
  ]) {
    const path = "zooglass/src/main/java/io/zooglass/" + relative;
    assert.ok(existsSync(new URL("../../" + path, import.meta.url)));
    assert.deepEqual(selected([path]), expected);
  }
});

test("client recovery acceptance selects the Java and socket consumers", () => {
  const acceptance = [
    "ROADMAP.md",
    "docs/design/client-delivery.md",
    "docs/testing.md",
    "workbench/test/concurrent-clients.test.ts",
    "workbench/test/support/live-client.ts",
    "zooglass/src/test/java/io/zooglass/runtime/ClientRecoveryAcceptanceTests.java",
    "zooglass/src/test/java/io/zooglass/runtime/SnapshotDeliveryTests.java",
  ];
  assert.deepEqual(selected(acceptance), [
    "java",
    "static",
    "core",
    "reconnect",
  ]);
  assert.deepEqual(selected(["workbench/test/resources/reconnect.test.ts"]), [
    "static",
    "reconnect",
  ]);
  assert.deepEqual(selected(["workbench/test/resources/reset.test.ts"]), [
    "static",
    "browser",
    "native",
  ]);
});

test("fact strategies and delivery queues select their service consumers", () => {
  const root = "zooglass/src/main/java/io/zooglass/";
  assert.deepEqual(selected([root + "strategy/fact/SumActiveFacts.java"]), [
    "java",
    "core",
  ]);
  assert.deepEqual(selected([root + "delivery/OutboundQueue.java"]), [
    "java",
    "core",
    "browser",
  ]);
});

test("Order UI and launcher retain consumer and lifecycle checks", () => {
  assert.deepEqual(selected(["demos/order-tracker/src/view.ts"]), [
    "static",
    "core",
    "demo",
    "browser",
    "engines",
  ]);
  assert.deepEqual(selected(["workbench/src/demos/orders/browser.ts"]), [
    "static",
    "core",
    "demo",
    "browser",
    "native",
    "engines",
  ]);
  assert.deepEqual(selected(["workbench/src/cli/demo.ts"]), [
    "static",
    "core",
    "demo",
    "browser",
    "native",
    "engines",
  ]);
});

test("Order interactive checks and shared source delivery retain browser consumers", () => {
  for (const file of [
    "interactive",
    "checkpoints",
    "source-session",
    "run",
    "recovery",
  ]) {
    assert.deepEqual(selected([`workbench/src/demos/orders/${file}.ts`]), [
      "static",
      "core",
      "demo",
      "browser",
      "native",
      "engines",
    ]);
  }
});

test("Sports source foundation and browser composition select their consumers", () => {
  for (const module of [
    "configuration",
    "timeline",
    "receipts",
    "source-session",
    "producer",
    "simulation",
    "main",
  ]) {
    assert.deepEqual(selected([`workbench/src/demos/sports/${module}.ts`]), [
      "static",
      "core",
    ]);
  }
  for (const module of ["browser", "interactive", "run", "checkpoints"])
    assert.deepEqual(selected([`workbench/src/demos/sports/${module}.ts`]), [
      "static",
      "core",
      "demo",
      "browser",
      "native",
      "engines",
    ]);
  assert.deepEqual(selected(["demos/live-sports/src/view.ts"]), [
    "static",
    "core",
    "demo",
    "browser",
    "engines",
  ]);
  assert.deepEqual(
    selected(["workbench/src/demos/sports/new-module.ts"]),
    suites,
  );
});

test("simulation host and timeline changes select shared static/core checks without browsers", () => {
  for (const path of [
    "zooglass/simulation-host/pom.xml",
    "zooglass/simulation-host/src/main/java/io/zooglass/simulation/TimelineHost.java",
    "workbench/src/timeline/runtime-turns.ts",
    "workbench/test/timeline/replay.test.ts",
    "workbench/test/packaging/timeline-artifacts.test.ts",
  ])
    assert.deepEqual(selected([path]), ["static", "core"], path);
});

test("timeline shards retain the complete suite and shared checks", () => {
  const workflow = readFileSync(
    new URL("../workflows/workbench.yml", import.meta.url),
    "utf8",
  );
  const timeline = workflow
    .split("  timeline:\n")[1]
    .split("\n  browser-host:")[0];
  assert.match(timeline, /fail-fast: false/);
  assert.match(timeline, /shard: \["1\/2", "2\/2"\]/);
  assert.match(timeline, /run: npm run prepare:timeline/);
  assert.match(
    timeline,
    /if: matrix.shard == '1\/2'\n        run: \|\n          npm run test:timeline-packaging\n          .*surefire:test/,
  );
  assert.match(
    timeline,
    /run: node --import tsx --test --test-shard=\$\{\{ matrix.shard \}\} test\/timeline\/\*\.test\.ts/,
  );
});

test("offline explanation modules use the timeline checks", () => {
  assert.deepEqual(selected(["workbench/src/explanation/reader.ts"]), [
    "static",
    "core",
  ]);
});

test("shared client package changes retain complete validation", () => {
  for (const path of [
    "clients/node/src/lossless.ts",
    "clients/node/package.json",
    "clients/node/test/json.test.mjs",
  ]) {
    assert.deepEqual(selected([path]), suites);
  }
});

test("every fresh Workbench job prepares the local client before running code", () => {
  const workflow = readFileSync(
    new URL("../workflows/workbench.yml", import.meta.url),
    "utf8",
  );
  const installs = [...workflow.matchAll(/      - run: npm ci\n/g)];
  assert.equal(installs.length, 6);
  for (const install of installs) {
    assert.ok(
      workflow
        .slice(install.index)
        .startsWith(
          "      - run: npm ci\n      - run: npm run prepare:client\n",
        ),
    );
  }
});

test("outbox example changes select complete validation", () => {
  for (const path of [
    "examples/order-outbox/src/store.mjs",
    "examples/order-outbox/package-lock.json",
    "examples/order-outbox/test/store.test.mjs",
  ]) {
    assert.deepEqual(selected([path]), suites);
  }
});

test("standalone Java client changes include core validation and explicit preparation", () => {
  assert.deepEqual(
    selected(["clients/java/src/main/java/io/zooglass/client/Producer.java"]),
    suites,
  );
  const workflow = readFileSync(
    new URL("../workflows/workbench.yml", import.meta.url),
    "utf8",
  );
  const core = workflow.split("  ha-faults:")[0];
  const preparation = core.indexOf("run: npm run prepare:kafka");
  assert.ok(
    preparation >= 0 && preparation < core.indexOf("npm run test:core"),
  );
});

test("Kafka input selects validation and uses separately prepared broker artifacts", () => {
  assert.deepEqual(
    selected([
      "adapters/kafka/src/main/java/io/zooglass/kafka/KafkaInput.java",
    ]),
    suites,
  );
  const workflow = readFileSync(
    new URL("../workflows/workbench.yml", import.meta.url),
    "utf8",
  );
  const core = workflow.split("  ha-faults:")[0];
  assert.ok(
    core.indexOf("docker pull apache/kafka@sha256:") <
      core.indexOf("run: npm run test:kafka"),
  );
  assert.match(core, /run: npm run prepare:kafka/);
});

test("RabbitMQ qualification selects its standalone required gate", () => {
  assert.deepEqual(
    selected(["adapters/rabbitmq/qualification/ClientProbe.java"]),
    ["rabbitmq"],
  );
  const plan = selectChecks(["adapters/rabbitmq/qualification/run.py"]);
  for (const result of ["failure", "cancelled", "skipped"]) {
    assert.equal(
      requiredResultErrors(
        plan,
        { rabbitmq: { result } },
        { rabbitmq: ["rabbitmq"] },
      ).length,
      1,
    );
  }
  assert.equal(
    requiredResultErrors(plan, {}, { rabbitmq: ["rabbitmq"] }).length,
    1,
  );
  assert.deepEqual(
    requiredResultErrors(
      plan,
      { rabbitmq: { result: "success" } },
      { rabbitmq: ["rabbitmq"] },
    ),
    [],
  );
  const workflow = readFileSync(
    new URL("../workflows/ci.yml", import.meta.url),
    "utf8",
  );
  assert.match(workflow, /needs: \[select, java, workbench, rabbitmq\]/);
  assert.match(workflow, /"rabbitmq":\["rabbitmq"\]/);
});

test("shared adapter storage checks Kafka and RabbitMQ durable boundaries", () => {
  assert.deepEqual(
    selected([
      "adapters/storage/src/main/java/io/zooglass/adapter/storage/JournalDatabase.java",
    ]),
    ["static", "core", "rabbitmq"],
  );
  assert.deepEqual(
    selected([
      "adapters/rabbitmq/src/main/java/io/zooglass/rabbitmq/InputMapping.java",
    ]),
    ["static", "core", "rabbitmq"],
  );
  const workflow = readFileSync(
    new URL("../workflows/ci.yml", import.meta.url),
    "utf8",
  );
  const rabbit = workflow
    .split("  rabbitmq:")[1]
    .split("  validation-gate:")[0];
  const prepare = rabbit.indexOf("run: sh adapters/rabbitmq/prepare.sh");
  const verify = rabbit.indexOf("run: python3 adapters/rabbitmq/run-tests.py");
  assert.ok(prepare >= 0 && verify >= 0 && prepare < verify);
});

test("RabbitMQ real-service checks follow explicit adapter and broker preparation", () => {
  for (const file of [
    "rabbitmq-recovery.test.ts",
    "rabbitmq-support.ts",
    "rabbitmq-fixture-process.ts",
  ]) {
    assert.deepEqual(selected(["workbench/test/adapters/" + file]), [
      "static",
      "core",
    ]);
  }
  const workflow = readFileSync(
    new URL("../workflows/workbench.yml", import.meta.url),
    "utf8",
  );
  const check = workflow.indexOf("run: npm run test:rabbitmq");
  for (const prerequisite of [
    "run: npm run prepare:rabbitmq",
    "run: npm run prepare:service",
    "docker pull rabbitmq@sha256:",
  ]) {
    const before = workflow.indexOf(prerequisite);
    assert.ok(before >= 0 && check > before);
  }
});

test("mixed-source walkthrough checks use both prepared adapters, profiles and brokers", () => {
  for (const path of [
    "workbench/test/adapters/mixed-orders.test.ts",
    "workbench/test/adapters/mixed-orders-support.ts",
    "examples/mixed-orders/rabbitmq.example.json",
    "examples/mixed-orders/inputs.json",
  ]) {
    assert.deepEqual(selected([path]), ["static", "core"]);
  }
  const workflow = readFileSync(
    new URL("../workflows/workbench.yml", import.meta.url),
    "utf8",
  ).split("  ha-faults:")[0];
  const check = workflow.indexOf("run: npm run test:mixed");
  for (const prerequisite of [
    "run: npm run prepare:service",
    "run: npm run prepare:kafka",
    "run: npm run prepare:rabbitmq",
    "docker pull apache/kafka@sha256:",
    "docker pull rabbitmq@sha256:",
  ]) {
    const before = workflow.indexOf(prerequisite);
    assert.ok(before >= 0 && check > before, prerequisite);
  }
});

test("release evidence indexes use focused checks without runtime suites", () => {
  assert.deepEqual(
    selected(["zooglass/embedded/releases/0.1.2.json", "README.md"]),
    [],
  );
  assert.deepEqual(
    selected([
      "zooglass/embedded/releases/0.1.2.json",
      "zooglass/src/test/java/io/zooglass/Test.java",
    ]),
    ["java"],
  );
  for (const path of [
    "zooglass/embedded/releases/config.json",
    "zooglass/embedded/releases/0.1.2/script.js",
    "zooglass/embedded/release.py",
    "zooglass/src/main/resources/views.json",
  ])
    assert.deepEqual(selected([path]), suites, path);
  assert.ok(
    suites.every(
      (name) =>
        selectChecks(["zooglass/embedded/releases/0.1.2.json"], {
          forceFull: true,
        })[name],
    ),
  );
});

test("documentation publisher changes use required offline checks without runtime suites", () => {
  assert.deepEqual(
    selected([
      "docs/publishing/export.py",
      "docs/publishing/catalogue.json",
      "docs/publishing/plans/0.1.3.json",
    ]),
    [],
  );
  assert.deepEqual(selected(["docs/publishing/unknown.sh"]), suites);
  const script = readFileSync(new URL("./docs.mjs", import.meta.url), "utf8");
  assert.match(script, /execFileSync\(\s*"python3"/);
  assert.ok(script.includes('"../../docs/publishing"'));
  assert.ok(script.includes('"test_*.py"'));
});
