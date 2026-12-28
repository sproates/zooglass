import { readFile } from "node:fs/promises";

/** Exact routes only. Both demo builds use the same browser module distribution. */
export async function addViewerAssets(
  assets: Map<string, readonly [string, Buffer]>,
  root: URL,
) {
  for (const file of ["viewer", "presentation"]) {
    const path = `/shared/${file}.js`;
    assets.set(path, [
      "text/javascript",
      await readFile(new URL("dist" + path, root)),
    ]);
  }
  await addBrowserClient(assets, root);
}

export async function addBrowserClient(
  assets: Map<string, readonly [string, Buffer]>,
  root: URL,
) {
  const distribution = new URL("../../clients/browser/dist/", root);
  for (const file of [
    "browser/zooglass-browser.js",
    "browser/src/alarm.js",
    "browser/src/attempt.js",
    "browser/src/options.js",
    "browser/src/protocol.js",
    "browser/src/store.js",
    "node/src/lossless.js",
  ]) {
    assets.set("/clients/browser/dist/" + file, [
      "text/javascript",
      await readFile(new URL(file, distribution)),
    ]);
  }
}
