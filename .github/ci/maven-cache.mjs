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

// Match setup-java's published cache-primary-key format. A changed format must
// not broaden the restore search to another architecture, OS or cache kind.
export function seedPrefix(key) {
  const match =
    /^(setup-java-(?:Linux|macOS|Windows)-(?:x64|arm64)-maven-)[a-f0-9]{64}$/.exec(
      key,
    );
  if (!match) throw new Error("Unrecognised setup-java Maven cache identity");
  return match[1];
}

// Fail closed: only recognised HTTP transfer failures may be retried. Maven
// repeats the root error in its model/goal summary; ignore only known boilerplate.
export function transientTransfers(output) {
  const errors = output
    .replace(/\x1b\[[0-9;]*m/g, "")
    .split(/\r?\n/)
    .filter((line) => /\[(?:ERROR|FATAL)\]/.test(line))
    .map((line) => line.replace(/^(?:\[(?:ERROR|FATAL)\]\s*)+/, "").trim())
    .filter(
      (line) =>
        line &&
        !/^(?:Some problems were encountered while processing the POMs:|The build could not read \d+ projects?\b|The project .+ has \d+ errors?\b|To see the full stack trace|Re-run Maven|For more information|\[Help \d+\]|https?:\/\/cwiki\.apache\.org\/)/.test(
          line,
        ),
    );
  return (
    errors.length > 0 &&
    errors.every((line) => {
      if (!line.includes("Could not transfer artifact ")) return false;
      if (
        /Could not find artifact|checksum|PKIX|Unauthorized|Forbidden/i.test(
          line,
        )
      )
        return false;
      const transfers = line.split("Could not transfer artifact ").slice(1);
      return transfers.every((transfer) => {
        const statuses = [
          ...transfer.matchAll(/\): status code:\s*(\d{3})\b/g),
        ];
        return (
          statuses.length > 0 &&
          statuses.every((match) =>
            [429, 502, 503, 504].includes(Number(match[1])),
          )
        );
      });
    })
  );
}

const sleep = (ms) =>
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);

export function warm(
  environment,
  platform = process.platform,
  execute = spawnSync,
  { wait = sleep, log = (text) => process.stdout.write(text) } = {},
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
    ["--batch-mode", "-Pci-dependencies", goal],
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
    for (let attempt = 0; attempt < 3; attempt++) {
      const result = execute(
        platform === "win32" ? "mvnw.cmd" : "./mvnw",
        attempt === 0 ? args : [...args, "-U"],
        {
          cwd: join(environment.GITHUB_WORKSPACE, "zooglass"),
          env: environment,
          stdio: ["ignore", "pipe", "pipe"],
          encoding: "utf8",
          maxBuffer: 16 * 1024 * 1024,
          shell: platform === "win32",
        },
      );
      const output = (result.stdout ?? "") + "\n" + (result.stderr ?? "");
      if (output.trim()) log(output);
      if (
        existsSync(
          join(
            environment.GITHUB_WORKSPACE,
            ".ci-maven/repository/io/zooglass",
          ),
        )
      ) {
        throw new Error("Dependency cache must not contain project artifacts");
      }
      if (result.error) throw result.error;
      if (result.signal)
        throw new Error(`Dependency warming failed: signal ${result.signal}`);
      if (result.status === 0) break;
      if (attempt === 2 || !transientTransfers(output)) {
        throw new Error(`Dependency warming failed (exit ${result.status})`);
      }
      const delay = (attempt + 1) * 15000;
      log(
        `Transient Maven download failure; retry ${attempt + 2}/3 in ${delay / 1000}s.\n`,
      );
      wait(delay);
    }
  }
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(resolve(process.argv[1])).href
) {
  if (process.argv[2] === "--warm") warm(process.env);
  else if (process.argv[2] === "--seed-prefix") {
    appendFileSync(
      process.env.GITHUB_OUTPUT,
      `prefix=${seedPrefix(process.env.MAVEN_CACHE_PRIMARY_KEY)}\n`,
    );
  } else if (process.argv.length === 2) configure(process.env);
  else throw new Error("Unknown Maven cache command");
}
