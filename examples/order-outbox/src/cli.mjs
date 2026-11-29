import { open } from "node:fs/promises";
import { constants } from "node:fs";
import { resolve } from "node:path";
import { initialise } from "./database.mjs";
import { OrderStore } from "./store.mjs";
import { dispatchOnce } from "./dispatch.mjs";
const usage =
  "Usage: node src/cli.mjs init|apply|dispatch|inspect|pause|resume|retry APP_DB CONFIG [COMMAND_FILE|CONTINUITY|ROW_ID]";
async function readJson(path, limit) {
  const file = await open(path, constants.O_RDONLY | constants.O_NONBLOCK);
  try {
    if (!(await file.stat()).isFile())
      throw new Error("Input must be a regular JSON file");
    const buffer = Buffer.alloc(limit + 1);
    let size = 0;
    while (size < buffer.length) {
      const { bytesRead } = await file.read(
        buffer,
        size,
        buffer.length - size,
        size,
      );
      if (!bytesRead) break;
      size += bytesRead;
    }
    if (size > limit) throw new Error("JSON input byte limit exceeded");
    try {
      return JSON.parse(
        new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
          buffer.subarray(0, size),
        ),
      );
    } catch {
      throw new Error("Invalid JSON input");
    }
  } finally {
    await file.close();
  }
}
async function main() {
  const [operation, path, configPath, ...extra] = process.argv.slice(2);
  const arities = {
    init: 0,
    apply: 1,
    dispatch: 0,
    inspect: 0,
    pause: 0,
    resume: 1,
    retry: 1,
  };
  if (
    !Object.hasOwn(arities, operation) ||
    !path ||
    !configPath ||
    extra.length !== arities[operation]
  )
    throw new Error(usage);
  const config = await readJson(configPath, 16384);
  const input =
    operation === "apply" ? await readJson(extra[0], 4096) : undefined;
  const filename = resolve(path);
  if (operation === "init") {
    initialise(filename, config);
    return { kind: "initialized", paused: true };
  }
  const store = new OrderStore(filename, config);
  const controller = new AbortController();
  const abort = () => controller.abort();
  process.once("SIGINT", abort);
  process.once("SIGTERM", abort);
  try {
    switch (operation) {
      case "apply":
        return store.apply(input);
      case "dispatch":
        return await dispatchOnce(
          store,
          process.env.ZOOGLASS_OPERATOR_TOKEN,
          controller.signal,
        );
      case "inspect":
        return store.inspect();
      case "pause":
        store.pause();
        return { kind: "paused" };
      case "resume":
        store.resume(extra[0]);
        return { kind: "resumed" };
      case "retry":
        if (!/^[1-9]\d*$/.test(extra[0])) throw new Error("Invalid row ID");
        store.retry(Number(extra[0]));
        return { kind: "pending", id: Number(extra[0]) };
    }
  } finally {
    process.removeListener("SIGINT", abort);
    process.removeListener("SIGTERM", abort);
    store.close();
  }
}
try {
  console.log(JSON.stringify(await main(), null, 2));
} catch (error) {
  console.error(error instanceof Error ? error.message : "Example failed");
  process.exitCode = 1;
}
