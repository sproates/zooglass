import { run } from "./runner.js";
import { CampaignInterrupted } from "./signals.js";
const [prepared, output, hostNote, ...extra] = process.argv.slice(2);
if (!prepared || !output || !hostNote || extra.length) {
  console.error(
    "Usage: projection-cost <ready.json> <new-output-directory> <power/contention-note>",
  );
  process.exitCode = 1;
} else {
  try {
    const result = await run(output, prepared, hostNote);
    console.log(JSON.stringify(result, null, 2));
    if (result.status !== "complete") process.exitCode = 2;
  } catch (error) {
    console.error(error instanceof Error ? error.message : error);
    process.exitCode =
      error instanceof CampaignInterrupted
        ? error.signal === "SIGINT"
          ? 130
          : 143
        : 1;
  }
}
