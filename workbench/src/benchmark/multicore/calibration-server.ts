import { createServer } from "node:http";
import { once } from "node:events";
import { WebSocketServer, type WebSocket } from "ws";
import { expectedValue, source, type Shape } from "./workload.js";
import { Precomputed } from "./precomputed.js";

/** Wire-size-matched fixture, never a replacement runtime or correctness oracle. */
export async function startCalibrationFixture(shape: Shape) {
  const cache =
    shape === "balanced-history" ? new Precomputed(shape) : undefined;
  const server = createServer((request, response) => {
    const id = new URL(request.url!, "http://localhost").searchParams.get(
      "entityId",
    )!;
    response.setHeader("content-type", "application/json");
    response.end(JSON.stringify(snapshot(id)));
  });
  const sockets = new WebSocketServer({ server, maxPayload: 1024 * 1024 });
  const state = new Map<string, { sequence: number; version: number }>();
  const viewers = new Map<WebSocket, Set<string>>();
  let version = 0;
  function snapshot(id: string) {
    const s = state.get(id)!;
    return {
      viewId: "state",
      entityId: id,
      version: s.version,
      data: {
        value: cache
          ? cache.prefix(id, s.sequence).values
          : expectedValue(shape, id, s.sequence),
      },
      provenance: { value: source(id) },
      publicationSequences: {
        value: cache
          ? cache.prefix(id, s.sequence).sequences
          : shape === "balanced-latest"
            ? [s.sequence]
            : Array.from({ length: s.sequence }, (_, i) => i + 1),
      },
      status: {
        publication: "ready",
        missingFields: [],
        missingRequiredFields: [],
        fields: {
          value: {
            freshness: "unspecified",
            receivedAtMillis: null,
            inputs: ["multicore"],
          },
        },
        inputs: {
          multicore: {
            state: "observed",
            mode: "untracked",
            epoch: "run",
            sourceEntityId: id,
            startSequence: null,
            observedThrough: null,
            watermarkThrough: null,
            completeThrough: null,
            completeness: "unknown",
            admissionFloor: Math.max(1, s.sequence - 63),
            sourceContractViolated: false,
            missingRanges: [],
          },
        },
      },
    };
  }
  sockets.on("connection", (socket, request) => {
    socket.on("error", () => {});
    socket.on("message", (bytes) => {
      const p = JSON.parse(bytes.toString());
      if (request.url === "/views/live") {
        const subscriptions = viewers.get(socket) ?? new Set<string>();
        subscriptions.add(p.entityId);
        viewers.set(socket, subscriptions);
        socket.send(
          JSON.stringify({
            type: "subscribed",
            recovery: "freshSnapshot",
            viewId: "state",
            entityId: p.entityId,
          }),
        );
        socket.send(
          JSON.stringify({ type: "view-update", ...snapshot(p.entityId) }),
        );
      } else {
        const id = p.sourceEntityId;
        state.set(id, { sequence: p.publicationSequence, version: ++version });
        for (const [viewer, ids] of viewers)
          if (ids.has(id))
            viewer.send(
              JSON.stringify({ type: "view-update", ...snapshot(id) }),
            );
        socket.send(
          JSON.stringify({
            status: "applied",
            reason: "memory",
            stream: source(id),
            publicationSequence: p.publicationSequence,
            version,
            changedViews: ["state"],
            targets: [
              {
                viewId: "state",
                entityId: id,
                status: "accepted",
                reason: null,
                changedFields: ["value"],
                fields: [
                  {
                    field: "value",
                    status: "accepted",
                    reason: null,
                    changed: true,
                  },
                ],
              },
            ],
          }),
        );
      }
    });
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const address = server.address();
  if (!address || typeof address === "string")
    throw new Error("Missing fixture address");
  return {
    baseUrl: `http://127.0.0.1:${address.port}`,
    close: async () => {
      for (const client of sockets.clients) client.terminate();
      await new Promise<void>((resolve, reject) =>
        sockets.close((error) => (error ? reject(error) : resolve())),
      );
      await new Promise<void>((resolve, reject) =>
        server.close((error) => (error ? reject(error) : resolve())),
      );
    },
  };
}
