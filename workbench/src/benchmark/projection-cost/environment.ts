import { execFileSync } from "node:child_process";
import { requireValue as check } from "./protocol.js";
export function noJavaOverrides() {
  for (const name of ["JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "_JAVA_OPTIONS"])
    check(!process.env[name], `Unset ${name} before preparation or execution`);
}
export function cleanSource(cwd?: string) {
  const status = execFileSync(
    "git",
    ["status", "--porcelain", "--untracked-files=all"],
    { cwd, encoding: "utf8" },
  );
  check(
    !status.trim(),
    "Commit and freeze source before preparation or execution",
  );
}
