import type { IncomingMessage } from "node:http";
import type { Duplex } from "node:stream";
import { randomUUID } from "node:crypto";
import { WebSocket, WebSocketServer } from "ws";
import { Decimal, parseJson } from "../../../json/lossless.js";
import type { Command, fleetReporting } from "./reporting.js";

const maxBytes = 1024;

function decode(text: string) {
  const value = parseJson(text, maxBytes, 16);
  if (
    !value ||
    typeof value !== "object" ||
    Array.isArray(value) ||
    value instanceof Decimal
  ) {
    return;
  }
  const { runId, revision, kind, carId, interval } = value;
  if (typeof runId !== "string" || !(revision instanceof Decimal)) {
    return;
  }
  const count = Object.keys(value).length;
  let command: Command;
  if (kind === "restore" && count === 3) {
    command = { kind };
  } else if (kind === "delay" && typeof carId === "string" && count === 4) {
    command = { kind, carId };
  } else if (kind === "set" && typeof carId === "string" && count === 5) {
    const limit = interval instanceof Decimal ? interval.text : undefined;
    if (interval === "silent") {
      command = { kind, carId, interval };
    } else if (limit === "1" || limit === "6") {
      command = { kind, carId, interval: limit === "1" ? 1 : 6 };
    } else {
      return;
    }
  } else {
    return;
  }
  return { runId, revision: revision.text, command };
}

/** One command revision per admission, shared by every tab of this run. */
export function operatorControls(fleet: ReturnType<typeof fleetReporting>) {
  const runId = randomUUID();
  let revision = 0;
  const server = new WebSocketServer({ noServer: true, maxPayload: maxBytes });
  const snapshot = () => ({ runId, revision, ...fleet.state() });
  let previous = JSON.stringify(snapshot());

  function send(peer: WebSocket, text: string) {
    if (peer.readyState !== WebSocket.OPEN || peer.bufferedAmount > 65536) {
      peer.terminate();
      return;
    }
    peer.send(text, (error) => {
      if (error) {
        peer.terminate();
      }
    });
  }

  function changed() {
    const text = JSON.stringify(snapshot());
    if (text !== previous) {
      previous = text;
      for (const peer of server.clients) {
        send(peer, text);
      }
    }
  }

  function receive(peer: WebSocket, text: string) {
    let request;
    try {
      request = decode(text);
    } catch {
      // Reject malformed JSON, including repeated keys, without echoing input.
    }
    const result = !request
      ? "invalid"
      : request.runId !== runId || request.revision !== String(revision)
        ? "stale"
        : fleet.request(request.command);
    if (result === "accepted") {
      revision++;
      changed();
    } else {
      send(peer, JSON.stringify({ ...snapshot(), rejected: result }));
    }
  }

  function upgrade(request: IncomingMessage, socket: Duplex, head: Buffer) {
    server.handleUpgrade(request, socket, head, (peer) => {
      peer.on("error", () => peer.terminate());
      peer.on("message", (data, binary) => {
        if (peer.readyState !== WebSocket.OPEN) {
          return;
        }
        if (binary) {
          peer.terminate();
          return;
        }
        receive(peer, data.toString());
      });
      send(peer, JSON.stringify(snapshot()));
    });
  }

  return {
    runId,
    upgrade,
    changed,
    close() {
      for (const peer of server.clients) {
        peer.terminate();
      }
      return new Promise<void>((resolve) => server.close(() => resolve()));
    },
  };
}
