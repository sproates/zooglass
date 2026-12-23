import { decode } from "./src/protocol.js";
import { validate, matches, type ViewerOptions } from "./src/options.js";
import { Store, type Issue, type ViewerState } from "./src/store.js";

export { Decimal } from "../node/src/lossless.js";
export {
  approximate,
  toSafeInteger,
  type Payload,
  type Resource,
  type Snapshot,
} from "./src/protocol.js";
export type { Entry, Issue, ViewerState } from "./src/store.js";
export type { ViewerOptions } from "./src/options.js";

export interface Viewer {
  getState(): ViewerState;
  subscribe(listener: () => void): () => void;
  start(): void;
  dispose(): void;
}

function closeIssue(code: number): Issue {
  switch (code) {
    case 1008:
      return "policy";
    case 1009:
      return "size";
    case 1013:
      return "overload";
    default:
      return "transport";
  }
}

/** One public-data connection. Loss clears the group and ends this viewer. */
export function createViewer(options: ViewerOptions): Viewer {
  const { pairs, url } = validate(options);
  const store = new Store(pairs);
  const { getState, subscribe } = store;
  const sizes = pairs.map(() => 0);
  let socket: WebSocket | undefined;
  let timer: number | undefined;
  let totalDeadline = 0;
  let deadline = Infinity;

  function finish(issue: Issue | null) {
    const retired = socket;
    socket = undefined;
    clearTimeout(timer);
    if (retired) {
      retired.onopen = null;
      retired.onmessage = null;
      retired.onclose = null;
      retired.onerror = null;
      retired.close();
    }
    store.clear(issue);
  }

  function expired() {
    if (performance.now() < deadline) {
      return false;
    }
    finish("timeout");
    return true;
  }

  function checkDeadline() {
    if (socket && !expired()) {
      timer = setTimeout(
        checkDeadline,
        Math.ceil(deadline - performance.now()),
      );
    }
  }

  function boundStartup() {
    clearTimeout(timer);
    deadline = Math.min(totalDeadline, performance.now() + 10_000);
    checkDeadline();
  }

  function requestNext() {
    if (!socket) {
      return;
    }
    const index = getState().resources.findIndex(
      (entry) => entry.phase === "pending",
    );
    if (index < 0) {
      return;
    }
    boundStartup();
    if (!socket) {
      return;
    }
    try {
      socket.send(JSON.stringify({ action: "subscribe", ...pairs[index] }));
    } catch {
      finish("transport");
      return;
    }
    store.replace(index, "awaitingAck");
  }

  function receive(raw: unknown) {
    const message = decode(raw);
    if (expired()) {
      return;
    }
    if ("issue" in message) {
      finish(message.issue);
      return;
    }
    const pair = "ack" in message ? message.ack : message.update;
    const index = pairs.findIndex((item) => matches(item, pair));
    const entry = getState().resources[index];
    if ("ack" in message) {
      if (entry?.phase !== "awaitingAck") {
        finish("protocol");
        return;
      }
      store.replace(index, "awaitingBaseline");
      return;
    }
    if (
      !entry ||
      (entry.current
        ? message.update.version <= entry.current.version
        : entry.phase !== "awaitingBaseline")
    ) {
      finish("protocol");
      return;
    }
    sizes[index] = message.bytes;
    if (sizes.reduce((total, bytes) => total + bytes, 0) > 8 * 1024 * 1024) {
      finish("capacity");
      return;
    }
    const baseline = !entry.current;
    if (baseline && getState().pendingCount === 1) {
      clearTimeout(timer);
      deadline = Infinity;
    }
    store.replace(index, "current", message.update);
    if (baseline) {
      requestNext();
    }
  }

  function start() {
    const { connection } = getState();
    if (connection === "stopped" || connection === "disposed") {
      throw new Error("Viewer has ended");
    }
    if (connection !== "idle") {
      return;
    }
    const started = performance.now();
    totalDeadline = started + 30_000;
    store.connecting();
    if (getState().connection === "disposed") {
      return;
    }
    deadline = started + 10_000;
    if (expired()) {
      return;
    }
    try {
      const active = new WebSocket(url);
      socket = active;
      checkDeadline();
      if (!socket) {
        return;
      }
      active.onopen = () => {
        if (socket === active && !expired()) {
          requestNext();
        }
      };
      active.onmessage = (event) => {
        if (socket === active && !expired()) {
          receive(event.data);
        }
      };
      active.onerror = () => {
        if (socket === active && !expired()) {
          finish("transport");
        }
      };
      active.onclose = (event) => {
        if (socket === active && !expired()) {
          finish(closeIssue(event.code));
        }
      };
    } catch {
      finish("transport");
    }
  }

  function dispose() {
    if (getState().connection !== "disposed") {
      finish(null);
    }
  }

  return { getState, subscribe, start, dispose };
}
