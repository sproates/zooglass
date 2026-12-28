import { startBrowserHttpServer } from "../../../browser/browser-http-server.js";
import { createBrowserDataRoute } from "../../../browser/browser-data-route.js";
import { closeAll } from "../../../execution/sockets.js";
import { operatorControls } from "./controls.js";
import type { fleetReporting } from "./reporting.js";

export async function operatorHost(
  fleet: ReturnType<typeof fleetReporting>,
  baseUrl: string,
  signal: AbortSignal,
) {
  const host = await startBrowserHttpServer(
    {
      clientId: "fleet-operator",
      assets: new Map([
        [
          "/",
          [
            "text/plain; charset=utf-8",
            Buffer.from(
              "Fleet operator session. Live views at /views/live and controls at /operator. Map controls are not yet available.",
            ),
          ],
        ],
      ]),
    },
    "127.0.0.1",
  );
  const data = createBrowserDataRoute(baseUrl, signal);
  const controls = operatorControls(fleet);
  // Count pending data upgrades too, before opening an upstream socket.
  const routes = new Map([
    ["/operator", { active: 0, upgrade: controls.upgrade }],
    ["/views/live", { active: 0, upgrade: data.upgrade }],
  ]);
  host.server.on("upgrade", (request, socket, head) => {
    const route = routes.get(request.url ?? "");
    if (signal.aborted || !host.accepts(request) || !route) {
      socket.end("HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n");
      return;
    }
    if (route.active >= 8) {
      socket.end(
        "HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\n\r\n",
      );
      return;
    }
    route.active++;
    socket.once("close", () => {
      route.active--;
    });
    route.upgrade(request, socket, head);
  });
  return {
    origin: host.origin,
    changed: controls.changed,
    close: () => closeAll([controls.close(), data.close(), host.close()]),
  };
}
