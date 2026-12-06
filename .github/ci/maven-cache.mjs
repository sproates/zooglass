import { spawnSync } from "node:child_process";
import { appendFileSync, existsSync, rmSync } from "node:fs";
import { resolve, join } from "node:path";
import { pathToFileURL } from "node:url";

// Maven invocations run from different component directories. Use one absolute
// repository while the cache archive itself uses the checkout-relative path.
export function configure(environment) {
  if (
    environment.GITHUB_ACTIONS !== "true" ||
    !environment.GITHUB_WORKSPACE ||
    !environment.GITHUB_ENV
  ) {
    throw new Error(
      "Maven cache configuration is restricted to GitHub Actions",
    );
  }
  const repository = resolve(
    environment.GITHUB_WORKSPACE,
    ".ci-maven/repository",
  );
  if (/[\r\n"\s]/.test(repository)) {
    throw new Error(
      "CI Maven repository path must not contain whitespace or quotes",
    );
  }
  const options =
    `${environment.MAVEN_OPTS ?? ""} -Dmaven.repo.local=${repository}`.trim();
  if (/[\r\n]/.test(options))
    throw new Error("MAVEN_OPTS must be a single line");
  // Defence in depth: never let an old locally installed runtime/client satisfy
  // a build. Each job still prepares its own exact-checkout project artifacts.
  rmSync(join(repository, "io/zooglass"), { recursive: true, force: true });
  appendFileSync(environment.GITHUB_ENV, `MAVEN_OPTS=${options}\n`);
  return repository;
}

export function warm(
  environment,
  platform = process.platform,
  execute = spawnSync,
) {
  if (
    environment.GITHUB_ACTIONS !== "true" ||
    environment.GITHUB_REF !== "refs/heads/main" ||
    !environment.GITHUB_WORKSPACE
  ) {
    throw new Error("Dependency warming requires trusted main");
  }
  const goal =
    "org.apache.maven.plugins:maven-dependency-plugin:3.9.0:go-offline";
  // Resolve the adapter reactors' external dependencies without installing their client
  // artifact. The runtime classifier is deliberately not part of this warm set.
  const requests = [
    ["--batch-mode", goal],
    [
      "--batch-mode",
      "-f",
      "../adapters/kafka/preparation/pom.xml",
      goal,
      "-DexcludeReactor=true",
    ],
    [
      "--batch-mode",
      "-f",
      "../adapters/rabbitmq/preparation/pom.xml",
      goal,
      "-DexcludeReactor=true",
    ],
  ];
  for (const args of requests) {
    const result = execute(platform === "win32" ? "mvnw.cmd" : "./mvnw", args, {
      cwd: join(environment.GITHUB_WORKSPACE, "zooglass"),
      env: environment,
      stdio: "inherit",
      shell: platform === "win32",
    });
    if (result.error) throw result.error;
    if (result.status !== 0) throw new Error("Dependency warming failed");
    if (
      existsSync(
        join(environment.GITHUB_WORKSPACE, ".ci-maven/repository/io/zooglass"),
      )
    ) {
      throw new Error("Dependency cache must not contain project artifacts");
    }
  }
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(resolve(process.argv[1])).href
) {
  if (process.argv[2] === "--warm") warm(process.env);
  else if (process.argv.length === 2) configure(process.env);
  else throw new Error("Unknown Maven cache command");
}
