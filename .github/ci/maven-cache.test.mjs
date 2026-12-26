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
import {
  configure,
  warm,
  transientTransfers,
  seedPrefix,
} from "./maven-cache.mjs";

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
  // Candidate HA uses only the prepared runtime and JDK tools, never Maven.
  const [javaBuild, candidateHa] = workflows[0].split("\n  candidate-ha:\n");
  assert.match(candidateHa, /uses: actions\/setup-java@v6/);
  assert.doesNotMatch(candidateHa, /setup-maven|mvnw|cache: maven/);
  for (const workflow of [javaBuild, ...workflows.slice(1)])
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
            "-Pci-dependencies",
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

const warmEnvironment = {
  GITHUB_ACTIONS: "true",
  GITHUB_REF: "refs/heads/main",
  GITHUB_WORKSPACE: "/checkout",
};
const transferFailure = (status) =>
  `[ERROR] Could not transfer artifact org.example:parent:pom:1 from/to central (https://repo.maven.apache.org/maven2): status code: ${status}, reason phrase: unavailable\n`;

test("transient transfer retries only the failed stage, with backoff and forced resolution", () => {
  const calls = [],
    delays = [];
  warm(
    warmEnvironment,
    "linux",
    (_command, args) => {
      calls.push(args);
      return calls.length < 3
        ? { status: 1, stderr: transferFailure(429) }
        : { status: 0 };
    },
    { wait: (ms) => delays.push(ms), log: () => {} },
  );
  assert.equal(calls.length, 5);
  assert.deepEqual(delays, [15000, 30000]);
  assert.deepEqual(calls[1], [...calls[0], "-U"]);
  assert.deepEqual(calls[2], calls[1]);
  assert.ok(calls[3].includes("../adapters/kafka/preparation/pom.xml"));
});

test("transient retries stop after the third failure", () => {
  let count = 0;
  const delays = [];
  assert.throws(
    () =>
      warm(
        warmEnvironment,
        "linux",
        () => {
          count++;
          return { status: 1, stdout: transferFailure(503) };
        },
        { wait: (ms) => delays.push(ms), log: () => {} },
      ),
    /warming failed/,
  );
  assert.equal(count, 3);
  assert.deepEqual(delays, [15000, 30000]);
});

test("permanent, mixed and unrecognised failures never retry", () => {
  for (const stderr of [
    transferFailure(404),
    transferFailure(401),
    transferFailure(503) + transferFailure(404),
    transferFailure(503) + "[ERROR] Checksum validation failed\n",
    "[ERROR] Could not find artifact org.example:version-503:pom:1\n",
    "[ERROR] Compilation failure\n",
  ]) {
    let count = 0;
    assert.throws(
      () =>
        warm(
          warmEnvironment,
          "linux",
          () => {
            count++;
            return { status: 1, stderr };
          },
          { wait: () => assert.fail("must not wait"), log: () => {} },
        ),
      /warming failed/,
    );
    assert.equal(count, 1);
  }
});

test("the observed parent-POM 429 and cached transfer diagnostics are retryable", () => {
  const root =
    "Could not transfer artifact org.springframework.boot:spring-boot-starter-parent:pom:4.1.1 from/to central (https://repo.maven.apache.org/maven2): status code: 429, reason phrase: Too Many Requests (429)";
  const detail = `Non-resolvable parent POM for io.zooglass:zooglass:0.1.0-SNAPSHOT: ${root} and 'parent.relativePath' points at no local POM @ line 7, column 13`;
  assert.equal(
    transientTransfers(
      `[FATAL] ${detail}\n[ERROR] [ERROR] Some problems were encountered while processing the POMs:\n[ERROR] The build could not read 1 project -> [Help 1]\n[ERROR] The project io.zooglass:zooglass has 1 error\n[ERROR] ${detail}\n[ERROR] Re-run Maven using the -X switch.\n`,
    ),
    true,
  );
  assert.equal(
    transientTransfers(
      `[ERROR] Failure was cached in the local repository. Original error: ${root}`,
    ),
    true,
  );
  for (const status of [429, 502, 503, 504])
    assert.equal(transientTransfers(transferFailure(status)), true);
  assert.equal(
    transientTransfers(
      "[ERROR] Could not transfer artifact x from/to central (https://example.org/status code: 503): connection refused",
    ),
    false,
  );
});

test("process failures never retry even when output mentions a transient transfer", () => {
  for (const result of [
    { status: null, signal: "SIGTERM" },
    {
      status: null,
      error: Object.assign(new Error("output overflow"), { code: "ENOBUFS" }),
    },
    {
      status: null,
      error: Object.assign(new Error("missing executable"), { code: "ENOENT" }),
    },
  ]) {
    let count = 0;
    assert.throws(() =>
      warm(
        warmEnvironment,
        "linux",
        () => {
          count++;
          return { ...result, stderr: transferFailure(503) };
        },
        { wait: () => assert.fail("must not wait"), log: () => {} },
      ),
    );
    assert.equal(count, 1);
  }
});

test("failed attempts cannot carry project artifacts into a retry", (t) => {
  const root = mkdtempSync(join(tmpdir(), "maven-failed-poison-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  let count = 0;
  assert.throws(
    () =>
      warm(
        { ...warmEnvironment, GITHUB_WORKSPACE: root },
        "linux",
        () => {
          count++;
          mkdirSync(join(root, ".ci-maven/repository/io/zooglass"), {
            recursive: true,
          });
          return { status: 1, stderr: transferFailure(429) };
        },
        { wait: () => assert.fail("must not wait"), log: () => {} },
      ),
    /project artifacts/,
  );
  assert.equal(count, 1);
});

test("a later reactor retry does not rerun successful stages", () => {
  for (const failedStage of [1, 2]) {
    const calls = [];
    let failed = false;
    warm(
      warmEnvironment,
      "linux",
      (_command, args) => {
        calls.push(args);
        if (calls.length === failedStage + 1 && !failed) {
          failed = true;
          return { status: 1, stdout: transferFailure(502) };
        }
        return { status: 0 };
      },
      { wait: () => {}, log: () => {} },
    );
    assert.equal(calls.length, 4);
    assert.deepEqual(calls[failedStage + 1], [...calls[failedStage], "-U"]);
  }
});

test("a changed dependency key can restore an existing external seed without saving PR artifacts", () => {
  const action = file("../actions/setup-maven/action.yml");
  assert.match(action, /uses: actions\/cache\/restore@v5/);
  assert.match(action, /key: \$\{\{ steps.java.outputs.cache-primary-key \}\}/);
  assert.match(action, /restore-keys: \$\{\{ steps.seed.outputs.prefix \}\}/);
  assert.doesNotMatch(action, /uses: actions\/cache(?:\/save)?@/);
  assert.match(action, /steps.java.outputs.cache-hit != 'true'/);
  assert.ok(
    action.indexOf("actions/cache/restore@v5") <
      action.indexOf("discard restored project artifacts"),
  );
  assert.match(action, /value: \$\{\{ steps.java.outputs.cache-hit \}\}/);
});

test("changed POM hashes reuse only the same platform's Maven seed", () => {
  for (const platform of [
    "Linux-x64",
    "Linux-arm64",
    "macOS-arm64",
    "Windows-x64",
  ]) {
    const base = `setup-java-${platform}-maven-`;
    assert.equal(seedPrefix(base + "a".repeat(64)), base);
    assert.equal(seedPrefix(base + "b".repeat(64)), base);
  }
  for (const key of [
    "",
    "setup-java-Linux-x64-gradle-" + "a".repeat(64),
    "setup-java-Linux-x64-maven-wrapper-" + "a".repeat(64),
    "setup-java-Linux-x64-maven-short",
    "setup-java-unknown-x64-maven-" + "a".repeat(64),
  ]) {
    assert.throws(() => seedPrefix(key), /Unrecognised/);
  }
});

test("a complete cache miss still configures a fresh build repository", (t) => {
  const root = mkdtempSync(join(tmpdir(), "maven-cold-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const repository = configure({
    GITHUB_ACTIONS: "true",
    GITHUB_WORKSPACE: root,
    GITHUB_ENV: join(root, "environment"),
  });
  assert.equal(repository, join(root, ".ci-maven/repository"));
  assert.match(
    readFileSync(join(root, "environment"), "utf8"),
    /-Dmaven.repo.local=/,
  );
  assert.equal(existsSync(repository), false);
});

test("core warming includes the dynamically selected test provider without running tests", () => {
  const calls = [];
  warm(warmEnvironment, "linux", (_command, args) => {
    calls.push(args);
    return { status: 0 };
  });
  assert.ok(calls[0].includes("-Pci-dependencies"));
  assert.ok(
    calls.slice(1).every((args) => !args.includes("-Pci-dependencies")),
  );
  for (const args of calls)
    assert.ok(
      args.every((arg) => !/^(?:test|verify|install|package)$/.test(arg)),
    );
});

test("provider warming is opt-in and follows the managed test versions", () => {
  const pom = file("../../zooglass/pom.xml");
  const profile = pom.match(
    /<profile>\s*<id>ci-dependencies<\/id>[\s\S]*?<\/profile>/,
  )?.[0];
  assert.ok(profile);
  assert.doesNotMatch(profile, /<activation>|<activeByDefault>/);
  assert.match(
    profile,
    /<artifactId>surefire-junit-platform<\/artifactId>\s*<version>\$\{maven-surefire-plugin.version\}<\/version>/,
  );
  assert.match(
    profile,
    /<artifactId>junit-platform-launcher<\/artifactId>\s*<scope>test<\/scope>/,
  );
});

test("RabbitMQ standalone preparation reuses the shared verified seed", () => {
  const workflow = file("../workflows/ci.yml");
  assert.match(
    workflow,
    /qualification\/prepare.py[^\n]*--seed "\$GITHUB_WORKSPACE\/\.ci-maven\/repository"/,
  );
  assert.match(
    workflow,
    /python3 adapters\/rabbitmq\/qualification\/test_prepare.py/,
  );
});

test("HA preparation uses the warmed dependency plugin without prefix discovery", () => {
  const workflow = file("../workflows/zooglass.yml");
  const goal = workflow.match(
    /(\S+:build-classpath)\s+-Dmdep.includeScope=test/,
  );
  assert.equal(
    goal?.[1],
    "org.apache.maven.plugins:maven-dependency-plugin:3.9.0:build-classpath",
  );
});
