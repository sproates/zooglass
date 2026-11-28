import { run } from "./runner.js";
const args = process.argv.slice(2);
if (args.length !== 2)
  throw new Error(
    'Usage: tsx src/benchmark/multicore/cli.ts OUTPUT "observed host conditions"',
  );
const cancellation = new AbortController();
const stop = () => cancellation.abort(new Error("Feasibility interrupted"));
process.once("SIGINT", stop);
process.once("SIGTERM", stop);
try {
  console.log(
    JSON.stringify(await run(args[0], args[1], cancellation.signal), null, 2),
  );
} finally {
  process.off("SIGINT", stop);
  process.off("SIGTERM", stop);
}
