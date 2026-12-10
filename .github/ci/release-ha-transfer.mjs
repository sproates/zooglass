import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import {
  lstat,
  readdir,
  readFile,
  writeFile,
  appendFile,
} from "node:fs/promises";
import { resolve, join } from "node:path";
import { pathToFileURL } from "node:url";

export const roots = [
  "zooglass/embedded/target/release-candidate",
  "zooglass/target/operational-inputs",
];
export const manifestPath = "zooglass/target/release-ha-transfer.json";
const hash = (bytes) => createHash("sha256").update(bytes).digest("hex");

async function inventory(root) {
  const files = {};
  async function visit(relative) {
    const path = join(root, relative);
    const stat = await lstat(path);
    if (stat.isSymbolicLink())
      throw new Error(`Symlink in release transfer: ${relative}`);
    if (stat.isDirectory()) {
      for (const name of (await readdir(path)).sort())
        await visit(`${relative}/${name}`);
    } else if (stat.isFile()) files[relative] = hash(await readFile(path));
    else throw new Error(`Non-file in release transfer: ${relative}`);
  }
  for (const relative of roots) {
    if (!(await lstat(join(root, relative))).isDirectory())
      throw new Error("Missing transfer directory");
    await visit(relative);
    if (!Object.keys(files).some((path) => path.startsWith(`${relative}/`)))
      throw new Error("Empty transfer directory");
  }
  return files;
}

export async function recordTransfer(root, sourceCommit) {
  if (
    typeof sourceCommit !== "string" ||
    sourceCommit.length !== 40 ||
    !/^[a-f0-9]{40}$/.test(sourceCommit)
  )
    throw new Error("Invalid source commit");
  const manifest = { format: 1, sourceCommit, files: await inventory(root) };
  const bytes = JSON.stringify(manifest, null, 2) + "\n";
  await writeFile(join(root, manifestPath), bytes);
  return hash(bytes);
}

export async function verifyTransfer(root, sourceCommit, pin) {
  if (
    typeof pin !== "string" ||
    pin.length !== 64 ||
    !/^[a-f0-9]{64}$/.test(pin)
  )
    throw new Error("Invalid transfer pin");
  const bytes = await readFile(join(root, manifestPath));
  if (hash(bytes) !== pin)
    throw new Error("Transfer manifest differs from pin");
  const manifest = JSON.parse(bytes);
  if (
    Object.keys(manifest).sort().join() !== "files,format,sourceCommit" ||
    manifest.format !== 1 ||
    manifest.sourceCommit !== sourceCommit
  )
    throw new Error("Transfer source or schema mismatch");
  if (JSON.stringify(manifest.files) !== JSON.stringify(await inventory(root)))
    throw new Error("Transfer inventory mismatch");
  return hash(await readFile(join(root, roots[1], "manifest.json")));
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(resolve(process.argv[1])).href
) {
  const root = process.cwd();
  const source = execFileSync("git", ["rev-parse", "HEAD"], {
    encoding: "utf8",
  }).trim();
  const mode = process.argv[2];
  if (!["record", "verify"].includes(mode))
    throw new Error("Expected record or verify PIN");
  const value =
    mode === "record"
      ? await recordTransfer(root, source)
      : await verifyTransfer(root, source, process.argv[3]);
  const name = mode === "record" ? "transfer-sha256" : "prepared-sha256";
  if (process.env.GITHUB_OUTPUT)
    await appendFile(process.env.GITHUB_OUTPUT, `${name}=${value}\n`);
  else console.log(`${name}=${value}`);
}
