import { run } from "./runner.js";
import { limits } from "./protocol.js";
import { CampaignInterrupted } from "./signals.js";

const [output, proof, runtime, note, ...extra] = process.argv.slice(2);
if (!output || !proof || !runtime || !note || extra.length)
  throw new Error(
    "Usage: output-proof <new-output-dir> <prepared-proof.jar> <matching-runtime.jar> <host-note>",
  );
const hardDeadline = setTimeout(() => {
  console.error("Output proof hard deadline exceeded; cleanup is not verified");
  process.exit(1); // The runner's active-child exit hook sends SIGKILL.
}, limits.invocationMs);
try {
  const result = await run(output, proof, runtime, note);
  console.log(JSON.stringify(result));
} catch (error) {
  if (!(error instanceof CampaignInterrupted)) throw error;
  console.error(error.message);
  process.exitCode = error.signal === "SIGINT" ? 130 : 143;
} finally {
  clearTimeout(hardDeadline);
}
