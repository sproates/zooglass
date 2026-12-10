import { clientPackageRoot } from "../ha-fixture/client-package.js";
import { createHash } from "node:crypto";
import { execFile } from "node:child_process";
import { access, readFile, readdir, writeFile } from "node:fs/promises";
import { dirname, isAbsolute, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { createRequire } from "node:module";
import { haImages } from "../ha-fixture/images.js";
export const workbenchRoot = fileURLToPath(new URL("../../", import.meta.url));
export const preparedPath = join(workbenchRoot, "dist/ha-prepared.json");
const components = ["ha-cases", "ha-fixture", "service/ha", "json"];
export async function sha256(path: string): Promise<string> {
  return createHash("sha256")
    .update(await readFile(path))
    .digest("hex");
}
async function files(root: string, extension?: string): Promise<string[]> {
  const result: string[] = [];
  for (const item of await readdir(root, { withFileTypes: true })) {
    const path = join(root, item.name);
    if (item.isDirectory()) result.push(...(await files(path, extension)));
    else if (item.isFile() && (!extension || item.name.endsWith(extension)))
      result.push(path);
    else if (item.isSymbolicLink())
      throw new Error("Prepared artifact trees cannot contain symlinks");
  }
  return result.sort();
}
export interface PreparedIdentity {
  format: 2;
  node: string;
  platform: string;
  arch: string;
  head: string;
  images: typeof haImages;
  files: Record<string, string>;
  service: { path: string; sha256: string };
  faultAgent: null | { path: string; sha256: string; manifestSha256: string };
}
/** An explicit candidate is always pinned; malformed overrides never select the snapshot. */
export async function serviceIdentity(
  environment: NodeJS.ProcessEnv = process.env,
): Promise<PreparedIdentity["service"]> {
  const candidate = environment.ZOOGLASS_RELEASE_JAR;
  const pin = environment.ZOOGLASS_RELEASE_JAR_SHA256;
  if (candidate !== undefined || pin !== undefined) {
    if (
      !candidate ||
      !isAbsolute(candidate) ||
      !pin ||
      pin.length !== 64 ||
      !/^[a-f0-9]{64}$/.test(pin)
    )
      throw new Error(
        "ZOOGLASS_RELEASE_JAR requires an absolute path and ZOOGLASS_RELEASE_JAR_SHA256 requires its lowercase SHA-256 pin",
      );
    const service = { path: candidate, sha256: pin };
    await verifyServiceIdentity(service);
    return service;
  }
  const path = join(workbenchRoot, "../zooglass/target/zooglass.jar");
  return { path, sha256: await sha256(path) };
}

/** Re-read the actual artifact; retained preparation metadata alone is not evidence. */
export async function verifyServiceIdentity(
  service: PreparedIdentity["service"],
): Promise<void> {
  if ((await sha256(service.path)) !== service.sha256)
    throw new Error("HA service JAR differs from its pinned SHA-256 identity");
}

/** Candidate agents are explicitly separate; never discover a snapshot agent for a release. */
export function faultAgentSelection(
  service: PreparedIdentity["service"],
  environment: NodeJS.ProcessEnv = process.env,
): { path: string; arguments: string[]; explicit: boolean } | undefined {
  const directory = environment.ZOOGLASS_HA_FAULT_AGENT_DIRECTORY;
  const release =
    environment.ZOOGLASS_RELEASE_JAR !== undefined ||
    environment.ZOOGLASS_RELEASE_JAR_SHA256 !== undefined;
  if (directory !== undefined) {
    if (!isAbsolute(directory))
      throw new Error("ZOOGLASS_HA_FAULT_AGENT_DIRECTORY must be absolute");
    return {
      path: join(directory, "ha-fault-agent.jar"),
      arguments: [
        "--service-jar",
        service.path,
        "--service-sha256",
        service.sha256,
        "--output",
        directory,
      ],
      explicit: true,
    };
  }
  if (release) return undefined;
  return {
    path: join(
      workbenchRoot,
      "../zooglass/target/ha-fault-agent/ha-fault-agent.jar",
    ),
    arguments: [],
    explicit: false,
  };
}

async function identity(): Promise<PreparedIdentity> {
  if (process.versions.node.split(".")[0] !== "26")
    throw new Error("Node.js 26 is required");
  const hashes: Record<string, string> = {};
  for (const component of components) {
    const sources = await files(join(workbenchRoot, "src", component), ".ts");
    for (const source of sources) {
      const output = source
        .replace(
          `${join(workbenchRoot, "src")}/`,
          `${join(workbenchRoot, "dist")}/`,
        )
        .replace(/\.ts$/, ".js");
      await access(output);
      for (const path of [source, output])
        hashes[relative(workbenchRoot, path)] = await sha256(path);
    }
  }
  for (const name of [
    "src/lossless.ts",
    "dist/lossless.js",
    "package.json",
    "package-lock.json",
    "tsconfig.json",
  ]) {
    hashes[`dependency/@zooglass/node/${name}`] = await sha256(
      join(clientPackageRoot, name),
    );
  }
  const require = createRequire(import.meta.url),
    ws = dirname(require.resolve("ws/package.json"));
  for (const path of await files(ws))
    hashes[`dependency/ws/${relative(ws, path)}`] = await sha256(path);
  for (const path of [
    "package-lock.json",
    "tsconfig.json",
    "scripts/prepare-ha.js",
  ]) {
    hashes[path] = await sha256(join(workbenchRoot, path));
  }
  const service = await serviceIdentity();
  const selection = faultAgentSelection(service);
  const agent = selection?.path;
  let faultAgent: PreparedIdentity["faultAgent"] = null;
  let hasAgent = agent !== undefined;
  try {
    if (agent) await access(agent);
  } catch (error) {
    if (
      (error as NodeJS.ErrnoException).code === "ENOENT" &&
      !selection?.explicit
    )
      hasAgent = false;
    else throw error;
  }
  if (hasAgent && agent && selection) {
    await promisify(execFile)(
      "python3",
      [
        join(workbenchRoot, "../zooglass/scripts/prepare-ha-fault-agent.py"),
        "--verify",
        ...selection.arguments,
      ],
      { timeout: 60000 },
    );
    const manifest = JSON.parse(
      await readFile(join(dirname(agent), "manifest.json"), "utf8"),
    );
    if (manifest.serviceSha256 !== service.sha256)
      throw new Error(
        "HA fault agent was prepared for a different service JAR",
      );
    faultAgent = {
      path: agent,
      sha256: await sha256(agent),
      manifestSha256: await sha256(join(dirname(agent), "manifest.json")),
    };
  }
  const git = await promisify(execFile)("git", ["rev-parse", "HEAD"], {
    cwd: workbenchRoot,
    timeout: 5000,
  });
  return {
    format: 2,
    node: process.version,
    platform: process.platform,
    arch: process.arch,
    head: git.stdout.trim(),
    images: haImages,
    files: hashes,
    service,
    faultAgent,
  };
}
export async function recordPreparation(): Promise<PreparedIdentity> {
  const prepared = await identity();
  await writeFile(preparedPath, JSON.stringify(prepared, null, 2) + "\n");
  return prepared;
}
export async function verifyPreparation(
  requireAgent = false,
): Promise<PreparedIdentity> {
  const recorded = JSON.parse(
    await readFile(preparedPath, "utf8"),
  ) as PreparedIdentity;
  const actual = await identity();
  if (JSON.stringify(recorded) !== JSON.stringify(actual))
    throw new Error(
      "HA prepared artifacts or sources changed; explicitly run prepare:ha again",
    );
  if (requireAgent && !actual.faultAgent)
    throw new Error(
      "Cases 3, 7 and 8 require the explicitly prepared HA fault agent",
    );
  return actual;
}
