import { execFileSync } from "node:child_process";

const shaPattern = /^[0-9a-f]{40}$/;
function sha(value) {
  if (!shaPattern.test(value ?? ""))
    throw new Error("Expected a complete Git SHA");
  return value;
}

// The object database and this code must be trusted. Never checkout PR code,
// execute its filters, honor replacement objects or fetch missing objects here.
export function gitEvidence(cwd) {
  const read = (...args) =>
    new TextDecoder("utf-8", { fatal: true }).decode(
      execFileSync(
        "git",
        [
          "--no-pager",
          "--no-replace-objects",
          "--no-lazy-fetch",
          "-c",
          "core.fsmonitor=false",
          ...args,
        ],
        {
          cwd,
          timeout: 10000,
          maxBuffer: 2 * 1024 * 1024,
          stdio: ["ignore", "pipe", "pipe"],
          env: {
            ...process.env,
            GIT_OPTIONAL_LOCKS: "0",
            GIT_NO_REPLACE_OBJECTS: "1",
            GIT_NO_LAZY_FETCH: "1",
          },
        },
      ),
    );
  if (read("rev-parse", "--is-shallow-repository").trim() !== "false")
    throw new Error("Complete local Git history is required");
  const commit = (revision) => {
    const header = read("cat-file", "commit", sha(revision))
      .split("\n\n", 1)[0]
      .split("\n");
    return {
      sha: revision,
      parents: header
        .filter((line) => line.startsWith("parent "))
        .map((line) => ({ sha: sha(line.slice(7)) })),
    };
  };
  const paths = (base, head) =>
    read(
      "diff",
      "--no-ext-diff",
      "--no-textconv",
      "--no-renames",
      "--no-relative",
      "--ignore-submodules=none",
      "--name-only",
      "-z",
      sha(base),
      sha(head),
      "--",
    )
      .split("\0")
      .filter(Boolean);
  const policyTree = (revision) => {
    const id = sha(
      read("rev-parse", "--verify", `${sha(revision)}:.github`).trim(),
    );
    if (read("cat-file", "-t", id).trim() !== "tree")
      throw new Error("Missing workflow policy tree");
    return id;
  };
  return (trusted, head, merge) => {
    const tested = commit(merge);
    if (
      tested.parents.length !== 2 ||
      tested.parents[0].sha !== sha(trusted) ||
      tested.parents[1].sha !== sha(head)
    )
      throw new Error(
        "Synthetic merge does not bind the qualified base and PR head",
      );
    if (policyTree(merge) !== policyTree(trusted))
      throw new Error("Tested workflow policy differs from qualified revision");
    const bases = read("merge-base", "--all", sha(trusted), sha(head))
      .trim()
      .split("\n");
    if (bases.length !== 1) throw new Error("Ambiguous merge base");
    return {
      commit: tested,
      paths: [
        ...new Set([...paths(sha(bases[0]), head), ...paths(trusted, merge)]),
      ].sort(),
    };
  };
}
