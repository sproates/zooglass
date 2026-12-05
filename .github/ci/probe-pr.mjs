import { execFileSync } from "node:child_process";
import { collectValidation } from "./collect-validation.mjs";
import { gitEvidence } from "./git-evidence.mjs";

const [repository, rawNumber, trustedCommit, ...extra] = process.argv.slice(2);
if (
  extra.length ||
  !/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repository ?? "") ||
  !/^[1-9][0-9]*$/.test(rawNumber ?? "") ||
  !Number.isSafeInteger(Number(rawNumber)) ||
  !/^[0-9a-f]{40}$/.test(trustedCommit ?? "")
)
  throw new Error(
    "Usage: node .github/ci/probe-pr.mjs OWNER/REPO PR_NUMBER QUALIFIED_MAIN_SHA",
  );
let result;
try {
  const readGit = gitEvidence(process.cwd());
  result = collectValidation({
    repository,
    number: Number(rawNumber),
    trustedCommit,
    readGit,
    get: (path) =>
      JSON.parse(
        execFileSync(
          "gh",
          ["api", "--method", "GET", `repos/${repository}/${path}`],
          {
            encoding: "utf8",
            timeout: 15000,
            maxBuffer: 2 * 1024 * 1024,
            stdio: ["ignore", "pipe", "pipe"],
          },
        ),
      ),
  });
} catch {
  result = {
    result: "indeterminate",
    reason: "Complete trusted local Git objects are required",
  };
}
console.log(JSON.stringify(result, null, 2));
// Success means evidence was observed, never permission to publish or merge.
process.exitCode = result.result === "observed-pass" ? 0 : 1;
