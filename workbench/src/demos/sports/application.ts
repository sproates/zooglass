import { addViewerAssets } from "../viewer-assets.js";
import { readFile } from "node:fs/promises";
import type { BrowserApplication } from "../../browser/browser-host.js";

/** Passive assets only; service management and source routes are not exposed. */
export async function sportsApplication(
  interactive = false,
): Promise<BrowserApplication> {
  const root = new URL("../../../../demos/live-sports/", import.meta.url);
  const assets = new Map<string, readonly [string, Buffer]>();
  for (const [path, file, mime] of [
    ["/", "pages/index.html", "text/html"],
    ["/styles.css", "pages/styles.css", "text/css"],
    ["/startup.js", "pages/startup.js", "text/javascript"],
    ...["app", "model", "view"].map((name) => [
      `/live-sports/src/${name}.js`,
      `dist/live-sports/src/${name}.js`,
      "text/javascript",
    ]),
    [
      "/vehicle-tracker/src/playback-controls.js",
      "dist/vehicle-tracker/src/playback-controls.js",
      "text/javascript",
    ],
  ])
    assets.set(path, [mime, await readFile(new URL(file, root))]);
  await addViewerAssets(assets, root);
  if (interactive) {
    const page = assets.get("/")!;
    assets.set("/", [
      page[0],
      Buffer.from(
        page[1]
          .toString()
          .replace("Continuous demo", "Interactive demo")
          .replace("<body>", '<body data-interactive="true">'),
      ),
    ]);
  } else {
    const page = assets.get("/")!;
    assets.set("/", [
      page[0],
      Buffer.from(
        page[1]
          .toString()
          .replace(/<section\s+id="playback"[\s\S]*?<\/section>/, ""),
      ),
    ]);
  }
  return { clientId: "sports", assets };
}
