import { drivingApplication } from "../continuous/application.js";
import {
  interactiveMapConfiguration,
  type FleetMapConfiguration,
} from "../fleet-assets.js";
import { setTimeout as wait } from "node:timers/promises";
import {
  connectClient,
  closeClient,
  closeAll,
} from "../../../execution/sockets.js";
import { publishAndCheckReceipt } from "../../../execution/publication-receipt.js";
import {
  startZooGlassSession,
  type ZooGlassSession,
} from "../../../service/zooglass-session.js";
import { loadCars } from "../continuous/journeys.js";
import { operatorConfiguration } from "./configuration.js";
import { fleetReporting } from "./reporting.js";
import { operatorHost } from "./host.js";

export async function startOperatorSession(
  parent: AbortSignal,
  map?: FleetMapConfiguration,
) {
  const service = await startZooGlassSession({
    configuration: operatorConfiguration(),
    signal: parent,
  });
  return runFleet(service, map);
}

/** Takes ownership of the service, including on partial startup. */
export async function runFleet(
  service: Pick<ZooGlassSession, "baseUrl" | "signal" | "close">,
  map?: FleetMapConfiguration,
) {
  const lifetime = new AbortController();
  const signal = AbortSignal.any([service.signal, lifetime.signal]);
  const sources = new Map<string, WebSocket>();
  let host: Awaited<ReturnType<typeof operatorHost>> | undefined;
  async function cleanup() {
    lifetime.abort();
    try {
      const closing = Array.from(sources.values(), (socket) =>
        closeClient(socket),
      );
      if (host) {
        closing.push(host.close());
      }
      await closeAll(closing);
    } finally {
      await service.close();
    }
  }

  try {
    const cars = await loadCars();
    const url = service.baseUrl.replace("http:", "ws:") + "/events";
    for (const car of cars) {
      const socket = await connectClient(url, signal, false);
      sources.set(car.id, socket);
      socket.addEventListener(
        "close",
        () => lifetime.abort(new Error("Lost source for " + car.id)),
        { once: true },
      );
    }
    const fleet = fleetReporting(cars, async (event) => {
      const socket = sources.get(event.entityId)!;
      if (socket.readyState !== WebSocket.OPEN) {
        throw new Error("Source closed for " + event.entityId);
      }
      await publishAndCheckReceipt(socket, event, signal);
    });
    const application =
      map && (await drivingApplication(cars, map, "operator"));
    await fleet.step();
    host = await operatorHost(fleet, service.baseUrl, signal, application);
    signal.throwIfAborted();
    const active = host;
    async function drive() {
      while (true) {
        try {
          await wait(1000, undefined, { signal });
        } catch (error) {
          throw signal.reason ?? error;
        }
        await fleet.step();
        active.changed();
      }
    }
    const done = drive().finally(cleanup);
    return { origin: active.origin, done };
  } catch (error) {
    await cleanup();
    throw error;
  }
}

export async function runOperatorDemo() {
  const controller = new AbortController();
  const stop = () => controller.abort();
  process.on("SIGINT", stop);
  process.on("SIGTERM", stop);
  try {
    const session = await startOperatorSession(
      controller.signal,
      interactiveMapConfiguration(),
    );
    console.log(
      "Open the Fleet operator map at " +
        session.origin +
        " (loopback only). Ctrl+C stops the session.",
    );
    await session.done;
  } catch (error) {
    if (!controller.signal.aborted) {
      throw error;
    }
  } finally {
    process.off("SIGINT", stop);
    process.off("SIGTERM", stop);
  }
}
