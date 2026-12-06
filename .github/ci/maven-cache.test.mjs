import test from "node:test";
import assert from "node:assert/strict";
import {
  mkdtempSync,
  mkdirSync,
  readFileSync,
  writeFileSync,
  existsSync,
  rmSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { configure, warm } from "./maven-cache.mjs";

const file = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("all Java validation jobs use the shared dependency cache policy", () => {
  const workflows = [
    file("../workflows/zooglass.yml"),
    file("../workflows/workbench.yml"),
    file("../workflows/ci.yml"),
  ];
  assert.equal(
    workflows.join("\n").match(/uses: \.\/\.github\/actions\/setup-maven/g)
      ?.length ?? 0,
    8,
  );
  for (const workflow of workflows)
    assert.doesNotMatch(workflow, /uses: actions\/setup-java/);
  // Keep the browser JVM home alignment; the Maven repository is independently shared.
  assert.equal(
    workflows[1].match(/MAVEN_OPTS: -Duser.home=\/github\/home/g)?.length,
    2,
  );
  const action = file("../actions/setup-maven/action.yml");
  assert.match(action, /cache-path: \.ci-maven\/repository/);
  assert.match(action, /default: "true"/);
  assert.match(action, /cache-read-only: \$\{\{ inputs.read-only \}\}/);
  for (const workflow of workflows)
    assert.doesNotMatch(workflow, /read-only: "false"/);
  for (const input of [
    "**/pom.xml",
    "**/.mvn/wrapper/maven-wrapper.properties",
    "**/.mvn/extensions.xml",
    ".github/actions/setup-maven/action.yml",
    ".github/ci/maven-cache.mjs",
    ".github/workflows/maven-cache.yml",
  ]) {
    assert.ok(action.includes(input), `Missing cache identity input: ${input}`);
  }
});

test("CI repository selection preserves external dependencies and discards project installs", (t) => {
  const root = mkdtempSync(join(tmpdir(), "maven-cache-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const repository = join(root, ".ci-maven/repository");
  for (const name of ["io/zooglass/runtime", "org/springframework/parent"]) {
    mkdirSync(join(repository, name), { recursive: true });
    writeFileSync(join(repository, name, "artifact"), "sentinel");
  }
  const envFile = join(root, "environment");
  const environment = {
    GITHUB_ACTIONS: "true",
    GITHUB_WORKSPACE: root,
    GITHUB_ENV: envFile,
    MAVEN_OPTS: "-Duser.home=/github/home -Xmx1g",
  };
  assert.equal(configure(environment), repository);
  assert.equal(existsSync(join(repository, "io/zooglass")), false);
  assert.equal(
    readFileSync(
      join(repository, "org/springframework/parent/artifact"),
      "utf8",
    ),
    "sentinel",
  );
  assert.equal(
    readFileSync(envFile, "utf8"),
    `MAVEN_OPTS=-Duser.home=/github/home -Xmx1g -Dmaven.repo.local=${repository}\n`,
  );
  assert.throws(
    () => configure({ ...environment, GITHUB_ACTIONS: "false" }),
    /restricted/,
  );
  assert.throws(
    () => configure({ ...environment, MAVEN_OPTS: "bad\nOTHER=value" }),
    /single line/,
  );
});

test("warmer is restricted to main and invokes dependency resolution only on each platform", () => {
  const environment = {
    GITHUB_ACTIONS: "true",
    GITHUB_REF: "refs/heads/main",
    GITHUB_WORKSPACE: "/checkout",
  };
  const calls = [];
  const execute = (...args) => {
    calls.push(args);
    return { status: 0 };
  };
  for (const platform of ["linux", "darwin", "win32"])
    warm(environment, platform, execute);
  assert.deepEqual(
    calls.map(([command]) => command),
    [
      "./mvnw",
      "./mvnw",
      "./mvnw",
      "./mvnw",
      "./mvnw",
      "./mvnw",
      "mvnw.cmd",
      "mvnw.cmd",
      "mvnw.cmd",
    ],
  );
  for (const [index, [, args, options]] of calls.entries()) {
    assert.deepEqual(
      args,
      index % 3 === 0
        ? [
            "--batch-mode",
            "org.apache.maven.plugins:maven-dependency-plugin:3.9.0:go-offline",
          ]
        : [
            "--batch-mode",
            "-f",
            index % 3 === 1
              ? "../adapters/kafka/preparation/pom.xml"
              : "../adapters/rabbitmq/preparation/pom.xml",
            "org.apache.maven.plugins:maven-dependency-plugin:3.9.0:go-offline",
            "-DexcludeReactor=true",
          ],
    );
    assert.equal(options.cwd, join("/checkout", "zooglass"));
    assert.equal(options.env, environment);
  }
  for (const call of calls.slice(6)) assert.equal(call[2].shell, true);
  assert.throws(
    () =>
      warm(
        { ...environment, GITHUB_REF: "refs/pull/1/merge" },
        "linux",
        execute,
      ),
    /trusted main/,
  );
  assert.equal(calls.length, 9);
  assert.throws(
    () => warm(environment, "linux", () => ({ status: 1 })),
    /warming failed/,
  );
  const workflow = file("../workflows/maven-cache.yml");
  assert.match(workflow, /read-only: "false"/);
  assert.match(workflow, /branches: \[main\]/);
  assert.match(workflow, /if: github.ref == 'refs\/heads\/main'/);
  assert.doesNotMatch(workflow, /pull_request_target|secrets:|contents: write/);
  assert.match(workflow, /os: \[ubuntu-latest, macos-latest, windows-latest\]/);
});

test("a warmer cannot save project artifacts even after dependency resolution succeeds", (t) => {
  const root = mkdtempSync(join(tmpdir(), "maven-poison-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const environment = {
    GITHUB_ACTIONS: "true",
    GITHUB_REF: "refs/heads/main",
    GITHUB_WORKSPACE: root,
  };
  for (const producingCall of [1, 2, 3]) {
    let count = 0;
    assert.throws(
      () =>
        warm(environment, "linux", () => {
          if (++count === producingCall) {
            mkdirSync(join(root, ".ci-maven/repository/io/zooglass"), {
              recursive: true,
            });
          }
          return { status: 0 };
        }),
      /must not contain project artifacts/,
    );
    assert.equal(count, producingCall);
    rmSync(join(root, ".ci-maven/repository/io/zooglass"), { recursive: true });
  }
});

test("any failed dependency resolution prevents saving a partial warm result", () => {
  const environment = {
    GITHUB_ACTIONS: "true",
    GITHUB_REF: "refs/heads/main",
    GITHUB_WORKSPACE: "/checkout",
  };
  for (const failingCall of [1, 2, 3]) {
    let count = 0;
    assert.throws(
      () =>
        warm(environment, "linux", () => ({
          status: ++count === failingCall ? 1 : 0,
        })),
      /warming failed/,
    );
    assert.equal(count, failingCall);
  }
});
