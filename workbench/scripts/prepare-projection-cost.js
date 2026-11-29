// Explicit artifact preparation only. Tests and campaign execution never invoke Maven.
import { homedir } from "node:os";
import { execFileSync, spawnSync } from "node:child_process";
import {
  mkdir,
  copyFile,
  readdir,
  readFile,
  writeFile,
  chmod,
  realpath,
} from "node:fs/promises";
import { resolve, join, dirname, relative, isAbsolute } from "node:path";
import { fileURLToPath } from "node:url";
import {
  artifacts,
  hash,
  classpath,
  hostClass,
} from "../src/benchmark/projection-cost/artifact.ts";

import {
  cleanSource,
  noJavaOverrides,
} from "../src/benchmark/projection-cost/environment.ts";

const [originalArg, projectedArg, outputArg, ...extra] = process.argv.slice(2);
if (!originalArg || !projectedArg || !outputArg || extra.length)
  throw new Error(
    "Usage: prepare-projection-cost <clean-original-checkout> <clean-projected-checkout> <new-output-directory>",
  );
const source = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const output = resolve(outputArg),
  original = resolve(originalArg),
  projected = resolve(projectedArg);
const git = (cwd, ...args) =>
  execFileSync("git", args, { cwd, encoding: "utf8" }).trim();
const sourceCommit = git(source, "rev-parse", "HEAD");
cleanSource(source);
noJavaOverrides();
for (const checkout of [source, original, projected]) {
  const location = relative(
    await realpath(checkout),
    join(await realpath(dirname(output)), output.split("/").at(-1)),
  );
  if (location !== ".." && !location.startsWith("../") && !isAbsolute(location))
    throw new Error("Preparation output must be outside all source checkouts");
}
const javaSettings = spawnSync(
  "java",
  ["-XshowSettings:properties", "-version"],
  { encoding: "utf8", timeout: 10_000 },
);
const javaHome = /^\s*java.home = (.+)$/m.exec(javaSettings.stderr ?? "")?.[1];
if (javaSettings.status !== 0 || !javaHome)
  throw new Error("Cannot identify JVM home");
const javaPath = await realpath(join(javaHome, "bin/java"));
const javaVersion = spawnSync(javaPath, ["-version"], {
  encoding: "utf8",
  timeout: 10_000,
});
if (javaVersion.status !== 0) throw new Error("Cannot identify JVM version");
const java = {
  path: javaPath,
  sha256: hash(await readFile(javaPath)),
  version: javaVersion.stdout + javaVersion.stderr,
};
function identity(checkout, expectedTree) {
  if (git(checkout, "status", "--porcelain"))
    throw new Error("Runtime checkout must be clean");
  const commit = git(checkout, "rev-parse", "HEAD"),
    tree = git(checkout, "rev-parse", "HEAD^{tree}");
  if (tree !== expectedTree)
    throw new Error("Runtime source tree differs from reviewed arm");
  return { commit, tree };
}
const origins = {
  original: identity(original, "9543ab05a7e9bd637734a2a4dadb491050b9272e"),
  projected: identity(projected, "7e1139595ea5fbc59b79cfcdab325f1688017320"),
};
if (origins.original.commit !== "a9a1a9c0160857b4cb47ae156bc8969a019f6ea2")
  throw new Error("Wrong original commit");
await mkdir(output); // Preparation also refuses to reuse output.
const repository = join(homedir(), ".m2/repository");
function maven(checkout, pom, ...goals) {
  execFileSync(
    join(checkout, "zooglass/mvnw"),
    [
      "-B",
      "-f",
      pom,
      `-Dmaven.repo.local=${repository}`,
      "-DskipTests",
      ...goals,
    ],
    { cwd: checkout, stdio: "inherit", timeout: 15 * 60_000 },
  );
}
async function capture(path, filename) {
  const target = join(output, filename);
  await copyFile(path, target);
  await chmod(target, 0o444);
  return { path: target, sha256: hash(await readFile(target)) };
}
const runtimes = {};
for (const [arm, checkout] of [
  ["original", original],
  ["projected", projected],
]) {
  maven(checkout, join(checkout, "zooglass/pom.xml"), "clean", "install");
  const name = (await readdir(join(checkout, "zooglass/target"))).filter(
    (name) => name.endsWith("-runtime.jar"),
  );
  if (name.length !== 1)
    throw new Error("Expected one fresh runtime classifier");
  runtimes[arm] = {
    ...(await capture(
      join(checkout, "zooglass/target", name[0]),
      `${arm}-runtime.jar`,
    )),
    ...origins[arm],
  };
  const after = identity(checkout, origins[arm].tree);
  if (after.commit !== origins[arm].commit)
    throw new Error("Runtime source changed during build");
}
// The last clean install is the exact reviewed projected runtime. Verify it on
// both sides of harness compilation; immutable third-party dependencies use the cache.
async function checkInstalledRuntime() {
  const installed = join(
    repository,
    "io/zooglass/zooglass/0.1.0-SNAPSHOT/zooglass-0.1.0-SNAPSHOT-runtime.jar",
  );
  if (hash(await readFile(installed)) !== runtimes.projected.sha256)
    throw new Error("Installed runtime differs from fresh candidate");
}
await checkInstalledRuntime();
const modulePom = join(source, "zooglass/projection-proof/pom.xml");
maven(
  source,
  modulePom,
  "clean",
  "package",
  "dependency:copy-dependencies",
  "-DincludeScope=runtime",
  "-DexcludeArtifactIds=zooglass",
);
await checkInstalledRuntime();
const harness = await capture(
  join(
    source,
    "zooglass/projection-proof/target/zooglass-projection-proof.jar",
  ),
  "harness.jar",
);
await mkdir(join(output, "dependencies"));
const dependencies = [];
const dependencyDir = join(
  source,
  "zooglass/projection-proof/target/dependency",
);
for (const name of (await readdir(dependencyDir)).sort()) {
  if (!name.endsWith(".jar")) throw new Error("Unexpected dependency file");
  dependencies.push(
    await capture(join(dependencyDir, name), `dependencies/${name}`),
  );
}
cleanSource(source);
if (git(source, "rev-parse", "HEAD") !== sourceCommit)
  throw new Error("Harness source changed during preparation");
const manifest = {
  format: "projection-cost-artifacts/v1",
  sourceCommit,
  java,
  harness,
  dependencies,
  runtimes,
};
const manifestPath = join(output, "prepared.json");
await writeFile(manifestPath, JSON.stringify(manifest, null, 2) + "\n", {
  flag: "wx",
});
await artifacts(manifestPath);
const verification = {};
for (const arm of ["original", "projected"]) {
  const args = [
    "-Xms512m",
    "-Xmx512m",
    "-cp",
    classpath(manifest, arm),
    hostClass,
    "--verify",
  ];
  const stdout = execFileSync(java.path, args, {
    encoding: "utf8",
    timeout: 60_000,
    maxBuffer: 4 * 1024 * 1024,
  });
  const path = join(output, `verify-${arm}.json`);
  const value = {
    format: "projection-cost-verification/v1",
    arm,
    harnessSha256: harness.sha256,
    runtimeSha256: runtimes[arm].sha256,
    dependencies: dependencies.map((item) => item.sha256),
    exitCode: 0,
    stdout,
  };
  await writeFile(path, JSON.stringify(value) + "\n", { flag: "wx" });
  verification[arm] = { path, sha256: hash(await readFile(path)) };
}
await writeFile(
  join(output, "ready.json"),
  JSON.stringify(
    {
      prepared: manifestPath,
      preparedSha256: hash(await readFile(manifestPath)),
      verification,
    },
    null,
    2,
  ) + "\n",
  { flag: "wx" },
);
console.log(
  `Prepared and correctness-checked both arms: ${join(output, "ready.json")}`,
);
