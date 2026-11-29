import { thresholds } from "./correction-schedule.js";
import { run } from "./runner.js";
const args = process.argv.slice(2);
if (args.length !== 2)
  throw new Error(
    'Usage: tsx src/benchmark/multicore/cli.ts OUTPUT "observed host conditions"',
  );
// The runner cancels work at minute 19 and asks every owned process to stop.
// Bound the command even if a local OS resource fails to close after escalation.
const watchdog = setTimeout(() => {
  process.stderr.write(
    "Measurement hard deadline exceeded during cleanup; inspect the recorded process IDs.\n",
  );
  process.exit(1);
}, thresholds.workMs + thresholds.cleanupMs).unref();
const cancellation = new AbortController();
const stop = () => cancellation.abort(new Error("Feasibility interrupted"));
process.once("SIGINT", stop);
process.once("SIGTERM", stop);
try {
  console.log(
    JSON.stringify(await run(args[0], args[1], cancellation.signal), null, 2),
  );
} finally {
  clearTimeout(watchdog);
  process.off("SIGINT", stop);
  process.off("SIGTERM", stop);
}
