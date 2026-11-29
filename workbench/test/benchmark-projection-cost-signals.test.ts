import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import test from "node:test";

const runner = new URL(
  "../src/benchmark/projection-cost/process.ts",
  import.meta.url,
).href;
const signals = new URL(
  "../src/benchmark/projection-cost/signals.ts",
  import.meta.url,
).href;

test(
  "parent SIGINT and SIGTERM reap an owned child before propagating and restore handlers",
  {
    skip: process.platform === "win32",
    timeout: 20000,
  },
  async () => {
    for (const signal of ["SIGINT", "SIGTERM"] as const) {
      const directory = await mkdtemp(
        join(tmpdir(), "projection-cost-signal-"),
      );
      const code = `
      import { processSlot } from ${JSON.stringify(runner)};
      import { withCampaignSignals, CampaignInterrupted } from ${JSON.stringify(signals)};
      import { writeFile } from 'node:fs/promises';
      import { join } from 'node:path';
      const dir = process.argv[1];
      const before = [process.listenerCount('SIGINT'), process.listenerCount('SIGTERM')];
      const child = "process.on('SIGTERM',()=>{});require('node:fs').writeFileSync(require('node:path').join(process.argv[1],'ready'),'yes');setInterval(()=>{},1000)";
      let caught;
      try { await withCampaignSignals((abort) => processSlot(['-e', child, dir], dir, 10000, abort, process.execPath)); }
      catch (error) { if (!(error instanceof CampaignInterrupted)) throw error; caught = error.signal; }
      const after = [process.listenerCount('SIGINT'), process.listenerCount('SIGTERM')];
      await writeFile(join(dir,'finished.json'), JSON.stringify({caught,before,after}));
      process.exitCode = caught === 'SIGINT' ? 130 : 143;
    `;
      const parent = spawn(
        process.execPath,
        ["--import", "tsx", "--input-type=module", "-e", code, directory],
        {
          stdio: ["ignore", "pipe", "pipe"],
        },
      );
      let errors = "";
      parent.stderr.on("data", (chunk) => (errors += chunk));
      parent.stdout.resume();
      const closed = new Promise<number | null>((resolve, reject) => {
        parent.once("error", reject);
        parent.once("close", (code) => resolve(code));
      });
      let childPid: number | undefined;
      const watchdog = setTimeout(() => parent.kill("SIGKILL"), 12000);
      try {
        const deadline = performance.now() + 5000;
        while (true) {
          try {
            childPid = JSON.parse(
              await readFile(join(directory, "started.json"), "utf8"),
            ).pid;
            await readFile(join(directory, "ready"));
            break;
          } catch {
            if (performance.now() >= deadline)
              throw new Error(`Synthetic child did not start: ${errors}`);
            await delay(20);
          }
        }
        assert(childPid);
        parent.kill(signal);
        assert.equal(await closed, signal === "SIGINT" ? 130 : 143, errors);
        const finished = JSON.parse(
          await readFile(join(directory, "finished.json"), "utf8"),
        );
        assert.equal(finished.caught, signal);
        assert.deepEqual(finished.after, finished.before);
        const processRecord = JSON.parse(
          await readFile(join(directory, "process.json"), "utf8"),
        );
        assert.equal(processRecord.killed, true);
        assert.equal(processRecord.cleanup, "closeObserved");
        assert.throws(() => process.kill(childPid!, 0), { code: "ESRCH" });
      } finally {
        clearTimeout(watchdog);
        parent.kill("SIGKILL");
        if (childPid) {
          try {
            process.kill(childPid, "SIGKILL");
          } catch {
            /* Already reaped. */
          }
        }
        await closed;
        await rm(directory, { recursive: true, force: true });
      }
    }
  },
);
