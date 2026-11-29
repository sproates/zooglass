import { createHash } from "node:crypto";
import { readFile, realpath, stat } from "node:fs/promises";
import { isAbsolute } from "node:path";
import { buffer } from "node:stream/consumers";
import { fromBufferPromise } from "yauzl";
import { noJavaOverrides } from "./environment.js";
import { spawnSync } from "node:child_process";
import { readJson } from "./evidence.js";
import { requireValue as check, type Arm } from "./protocol.js";

export const hash = (bytes: Uint8Array | string) =>
  createHash("sha256").update(bytes).digest("hex");
export interface Artifact {
  path: string;
  sha256: string;
}
export interface PreparedArtifacts {
  format: "projection-cost-artifacts/v1";
  sourceCommit: string;
  java: Artifact & { version: string };
  harness: Artifact;
  dependencies: Artifact[];
  runtimes: Record<Arm, Artifact & { commit: string; tree: string }>;
}
const originalCommit = "a9a1a9c0160857b4cb47ae156bc8969a019f6ea2";
// The preparation script verifies a candidate tree against the reviewed commit.
export const reviewedCandidate = "ee7cc87";
export const hostClass = "io.zooglass.delivery.ProjectionProofHost";
interface Jar {
  classes: Set<string>;
  manifest: Map<string, string>;
}
async function inspect(artifact: Artifact): Promise<Jar> {
  check(
    artifact &&
      typeof artifact.path === "string" &&
      isAbsolute(artifact.path) &&
      !artifact.path.includes(":") &&
      /^[a-f0-9]{64}$/.test(artifact.sha256),
    "Invalid artifact identity",
  );
  check(
    (await stat(artifact.path)).size <= 64 * 1024 * 1024,
    "JAR exceeds size bound",
  );
  const bytes = await readFile(artifact.path);
  check(
    bytes.length <= 64 * 1024 * 1024 && hash(bytes) === artifact.sha256,
    "Prepared artifact hash mismatch",
  );
  const zip = await fromBufferPromise(bytes);
  const names = new Set<string>(),
    classes = new Set<string>();
  const manifest = new Map<string, string>();
  try {
    for await (const entry of zip.eachEntry()) {
      const name = entry.fileName;
      check(
        names.size < 65536 && !names.has(name),
        "Duplicate or excessive JAR entries",
      );
      names.add(name);
      check(
        !name.startsWith("BOOT-INF/") && !name.endsWith(".jar"),
        "Expected thin classpath artifacts",
      );
      if (name.endsWith(".class")) {
        const normalized = name.replace(/^META-INF\/versions\/\d+\//, "");
        if (normalized !== "module-info.class") classes.add(normalized);
      }
      if (name.toUpperCase() === "META-INF/MANIFEST.MF") {
        check(
          name === "META-INF/MANIFEST.MF" &&
            entry.uncompressedSize <= 65536 &&
            manifest.size === 0,
          "Ambiguous JAR manifest",
        );
        const text = (await buffer(await zip.openReadStreamPromise(entry)))
          .toString("utf8")
          .replace(/\r?\n /g, "");
        for (const line of text.split(/\r?\n/)) {
          if (!line) break;
          const match = /^([\w-]+): (.*)$/.exec(line);
          check(
            match && !manifest.has(match[1].toLowerCase()),
            "Invalid JAR manifest",
          );
          manifest.set(match[1].toLowerCase(), match[2]);
        }
      }
    }
  } finally {
    zip.close();
  }
  check(
    !manifest.has("class-path") && !manifest.has("launcher-agent-class"),
    "Unexpected implicit classpath or agent",
  );
  return { classes, manifest };
}
export async function artifacts(path: string): Promise<PreparedArtifacts> {
  const raw = (await readJson(path)) as PreparedArtifacts;
  check(
    raw &&
      raw.format === "projection-cost-artifacts/v1" &&
      Array.isArray(raw.dependencies) &&
      raw.dependencies.length > 0 &&
      raw.dependencies.length <= 128 &&
      raw.runtimes,
    "Invalid prepared manifest",
  );
  check(
    raw.runtimes.original?.commit === originalCommit &&
      /^[a-f0-9]{40}$/.test(raw.runtimes.projected?.commit) &&
      raw.runtimes.original.tree ===
        "9543ab05a7e9bd637734a2a4dadb491050b9272e" &&
      raw.runtimes.projected.tree ===
        "7e1139595ea5fbc59b79cfcdab325f1688017320" &&
      [
        "ee7cc875b20ee23e9fb2d1cee56773d1f98aacc7",
        "f3f106ad53d2b225496e7235dc05d623c5fd5270",
      ].includes(raw.runtimes.projected.commit) &&
      /^[a-f0-9]{40}$/.test(raw.sourceCommit),
    "Invalid prepared source provenance",
  );
  check(
    raw.runtimes.original.sha256 !== raw.runtimes.projected.sha256,
    "Runtime arms must have distinct bytes",
  );
  const common = [raw.harness, ...raw.dependencies];
  const all = [...common, raw.runtimes.original, raw.runtimes.projected];
  const realPaths = await Promise.all(all.map((item) => realpath(item.path)));
  check(new Set(realPaths).size === all.length, "Duplicate classpath artifact");
  const sizes = await Promise.all(
    all.map(async (item) => (await stat(item.path)).size),
  );
  check(
    sizes.reduce((total, size) => total + size, 0) <= 256 * 1024 * 1024,
    "Classpath exceeds bounded inventory",
  );
  const jars: Jar[] = [];
  for (const item of all) jars.push(await inspect(item));
  check(
    jars[0].manifest.get("main-class") === hostClass &&
      jars[0].manifest.get("projection-proof-protocol") === "v1" &&
      jars[0].classes.has(hostClass.replaceAll(".", "/") + ".class"),
    "Wrong projection harness",
  );
  for (const name of jars[0].classes)
    check(
      /^io\/zooglass\/delivery\/Projection(ProofHost|Fixture|Sink|Counters|Batch)(\$[^/]*)?\.class$/.test(
        name,
      ),
      "Harness contains production or dependency classes",
    );
  const owners = new Set<string>();
  for (const jar of jars.slice(0, common.length))
    for (const name of jar.classes) {
      check(!owners.has(name), `Conflicting dependency class: ${name}`);
      check(
        !name.startsWith("io/zooglass/") || jar === jars[0],
        "Dependency embeds runtime classes",
      );
      owners.add(name);
    }
  for (const jar of jars.slice(common.length)) {
    check(
      jar.classes.has("io/zooglass/runtime/ViewCoordinator.class") &&
        jar.classes.has("io/zooglass/delivery/SnapshotBroadcaster.class"),
      "Missing production runtime classes",
    );
    for (const name of jar.classes)
      check(!owners.has(name), `Runtime class collision: ${name}`);
    check(
      !jar.classes.has("io/zooglass/delivery/ParallelOutput.class"),
      "Parallel-output runtime is not an admitted arm",
    );
  }
  noJavaOverrides();
  check(
    raw.java &&
      isAbsolute(raw.java.path) &&
      /^[a-f0-9]{64}$/.test(raw.java.sha256) &&
      (await stat(raw.java.path)).size <= 64 * 1024 * 1024 &&
      hash(await readFile(raw.java.path)) === raw.java.sha256,
    "JVM executable changed",
  );
  const version = spawnSync(raw.java.path, ["-version"], {
    encoding: "utf8",
    timeout: 10_000,
    maxBuffer: 65536,
  });
  check(
    version.status === 0 &&
      version.stdout + version.stderr === raw.java.version,
    "JVM version changed",
  );
  return raw;
}
export function classpath(prepared: PreparedArtifacts, arm: Arm) {
  return [prepared.harness, prepared.runtimes[arm], ...prepared.dependencies]
    .map((item) => item.path)
    .join(":");
}

export async function readyArtifacts(path: string) {
  const ready = (await readJson(path)) as {
    prepared: string;
    preparedSha256: string;
    verification: Record<Arm, Artifact>;
  };
  check(
    ready && isAbsolute(ready.prepared) && ready.verification,
    "Missing correctness readiness",
  );
  check(
    (await stat(ready.prepared)).size <= 1024 * 1024,
    "Prepared manifest exceeds size bound",
  );
  const bytes = await readFile(ready.prepared);
  check(
    bytes.length <= 1024 * 1024 && hash(bytes) === ready.preparedSha256,
    "Prepared manifest changed",
  );
  const prepared = await artifacts(ready.prepared);
  for (const arm of ["original", "projected"] as const) {
    const proof = ready.verification[arm];
    check(
      proof &&
        isAbsolute(proof.path) &&
        (await stat(proof.path)).size <= 1024 * 1024,
      "Missing correctness proof",
    );
    const evidence = await readFile(proof.path);
    check(hash(evidence) === proof.sha256, "Correctness proof changed");
    const verified = JSON.parse(evidence.toString("utf8"));
    const expectedOutput = [
      "balanced-history verified: 512 receipts, 512 frames, 16 terminal snapshots",
      "hot-history verified: 512 receipts, 512 frames, 1 terminal snapshots",
      "balanced-latest verified: 512 receipts, 512 frames, 16 terminal snapshots",
    ].join("\n");
    check(
      typeof verified.stdout === "string" &&
        verified.stdout.trim().replaceAll("\r\n", "\n") === expectedOutput,
      "Correctness proof did not verify all full-size shapes",
    );
    check(
      verified.format === "projection-cost-verification/v1" &&
        verified.arm === arm &&
        verified.exitCode === 0 &&
        verified.harnessSha256 === prepared.harness.sha256 &&
        verified.runtimeSha256 === prepared.runtimes[arm].sha256 &&
        JSON.stringify(verified.dependencies) ===
          JSON.stringify(prepared.dependencies.map((item) => item.sha256)),
      "Correctness proof does not match artifacts",
    );
  }
  return prepared;
}
