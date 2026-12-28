import { addBrowserClient } from "../../viewer-assets.js";
import { readFile } from "node:fs/promises";
import { fleetAssets, type FleetMapConfiguration } from "../fleet-assets.js";
import type { BrowserApplication } from "../../../browser/browser-host.js";
import type { Car } from "./journeys.js";

export async function drivingApplication(
  cars: Car[],
  map?: FleetMapConfiguration,
  mode: "continuous" | "operator" = "continuous",
): Promise<BrowserApplication> {
  const assets = await fleetAssets(map);
  const root = new URL(
    "../../../../../demos/vehicle-tracker/",
    import.meta.url,
  );
  if (mode === "operator") {
    await addBrowserClient(assets, root);
    assets.set("/operator.css", [
      "text/css",
      await readFile(new URL("pages/operator/styles.css", root)),
    ]);
    for (const file of ["connection", "map", "panel", "reading"]) {
      assets.set("/driving/" + file + ".js", [
        "text/javascript",
        await readFile(new URL("dist/operator/" + file + ".js", root)),
      ]);
    }
  }
  for (const [url, file, mime] of [
    ["/", `pages/${mode}/index.html`, "text/html"],
    ["/driving/startup.js", "pages/continuous/startup.js", "text/javascript"],
    ["/driving.css", "pages/continuous/styles.css", "text/css"],
    ["/driving/report-age.js", "dist/driving/report-age.js", "text/javascript"],
    ["/driving/bootstrap.js", "dist/driving/bootstrap.js", "text/javascript"],
    [
      "/driving/app.js",
      mode === "operator" ? "dist/operator/app.js" : "dist/driving/app.js",
      "text/javascript",
    ],
  ]) {
    assets.set(url, [mime, await readFile(new URL(file, root))]);
  }

  assets.set("/cars.json", [
    "application/json",
    Buffer.from(
      JSON.stringify(
        cars.map((car) => ({
          id: car.id,
          name: car.name,
          roads: car.route.roads,
          bounds: [
            [
              Math.min(...car.route.points.map((p) => p[0])),
              Math.min(...car.route.points.map((p) => p[1])),
            ],
            [
              Math.max(...car.route.points.map((p) => p[0])),
              Math.max(...car.route.points.map((p) => p[1])),
            ],
          ],
        })),
      ),
    ),
  ]);
  return {
    clientId: "driving",
    assets,
    imageOrigins: map?.tileUrl.startsWith("https:")
      ? [new URL(map.tileUrl).origin]
      : [],
  };
}
