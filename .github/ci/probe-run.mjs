import { execFileSync } from "node:child_process";
import { assessRun, collectRun } from "./run-provenance.mjs";

const [repository, rawId] = process.argv.slice(2);
if (
  !/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repository ?? "") ||
  !/^[1-9][0-9]*$/.test(rawId ?? "")
)
  throw new Error("Usage: node .github/ci/probe-run.mjs OWNER/REPO RUN_ID");
const id = Number(rawId);
if (!Number.isSafeInteger(id)) throw new Error("Invalid run ID");
const get = (path) =>
  JSON.parse(
    execFileSync("gh", ["api", `repos/${repository}/${path}`], {
      encoding: "utf8",
      timeout: 30000,
      maxBuffer: 4 * 1024 * 1024,
    }),
  );
const { run, jobs, identity } = collectRun(get, id, repository);
const result = assessRun(
  run,
  jobs,
  get(`git/commits/${identity.merge}`),
  get(`pulls/${identity.number}`),
  repository,
);
// This is an observation, not a status publisher. A future publisher also needs race/latest-run qualification.
console.log(JSON.stringify({ run: id, ...result }, null, 2));
