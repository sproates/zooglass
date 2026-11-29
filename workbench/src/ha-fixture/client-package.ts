import { cp, mkdir } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

/** Resolve the executed package, not a guessed workspace path or npm symlink. */
export const clientPackageRoot = dirname(
  dirname(
    fileURLToPath(import.meta.resolve("@zooglass/node/internal/lossless")),
  ),
);

/** Sidecars run outside the checkout and need real package files. */
export async function stageClientPackage(fixture: string): Promise<void> {
  const target = join(fixture, "node_modules/@zooglass/node");
  await mkdir(target, { recursive: true });
  await cp(
    join(clientPackageRoot, "package.json"),
    join(target, "package.json"),
  );
  await mkdir(join(target, "dist"), { recursive: true });
  await cp(
    join(clientPackageRoot, "dist/lossless.js"),
    join(target, "dist/lossless.js"),
  );
}
