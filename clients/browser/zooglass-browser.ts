import { Alarm } from "./src/alarm.js";
import { attempt, closeIssue } from "./src/attempt.js";
import { validate, type ViewerOptions } from "./src/options.js";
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
  retry(): void;
  dispose(): void;
}

const delays = [250, 500, 1000, 2000, 2000];

/** One access context and one fixed group. Only public viewers can reconnect. */
export function createViewer(options: ViewerOptions): Viewer {
  const { pairs, url, retainOnDisconnect, onClear } = validate(options);
  const store = new Store(pairs, onClear);
  const { getState, subscribe } = store;
  const sizes = pairs.map(() => 0);
  const alarm = new Alarm();
  let active: ReturnType<typeof attempt> | undefined;
  let closing: WebSocket | undefined;
  let retries = 0;
  let totalDeadline = Infinity;

  function ready() {
    totalDeadline = Infinity;
    retries = 0;
  }

  function connect() {
    const started = performance.now();
    if (started >= totalDeadline) {
      store.interrupt("exhausted", "timeout", retainOnDisconnect);
      return;
    }
    active = attempt({
      url,
      pairs,
      store,
      sizes,
      totalDeadline,
      ready,
      failed,
    });
    store.connecting();
    active?.start(started);
  }

  function classify(issue: Issue) {
    if (issue !== "transport" && issue !== "timeout" && issue !== "overload") {
      store.clear(issue);
      return;
    }
    const now = performance.now();
    if (now >= totalDeadline || retries === delays.length) {
      store.interrupt(
        "exhausted",
        now >= totalDeadline ? "timeout" : issue,
        retainOnDisconnect,
      );
      return;
    }
    const due = Math.min(totalDeadline, now + delays[retries++]);
    if (getState().connection !== "recovering" || getState().issue !== issue) {
      store.interrupt("recovering", issue, retainOnDisconnect);
    }
    if (getState().connection === "recovering") {
      alarm.at(due, connect);
    }
  }

  function waitForClose(socket: WebSocket) {
    closing = socket;
    const limit = Math.min(totalDeadline, performance.now() + 1000);
    const decide = (issue: Issue) => {
      if (closing !== socket) {
        return;
      }
      closing = undefined;
      socket.onclose = null;
      alarm.cancel();
      classify(issue);
    };
    socket.onclose = (event) =>
      decide(performance.now() < limit ? closeIssue(event.code) : "transport");
    store.interrupt("recovering", "transport", retainOnDisconnect);
    if (closing === socket) {
      alarm.at(limit, () => decide("transport"));
      socket.close();
    }
  }

  function failed(issue: Issue, socket?: WebSocket) {
    active = undefined;
    if (!retainOnDisconnect) {
      sizes.fill(0);
    }
    if (onClear) {
      socket?.close();
      store.clear(issue);
      return;
    }
    if (totalDeadline === Infinity) {
      totalDeadline = performance.now() + 30_000;
    }
    if (socket) {
      waitForClose(socket);
    } else {
      classify(issue);
    }
  }

  function begin() {
    retries = 0;
    totalDeadline = performance.now() + 30_000;
    connect();
  }

  function start() {
    const { connection } = getState();
    if (connection === "idle") {
      begin();
    } else if (
      connection === "stopped" ||
      connection === "disposed" ||
      connection === "exhausted"
    ) {
      throw new Error("Viewer has ended");
    }
  }

  function retry() {
    if (getState().connection !== "exhausted") {
      throw new Error("Viewer is not exhausted");
    }
    begin();
  }

  function dispose() {
    if (getState().connection === "disposed") {
      return;
    }
    alarm.cancel();
    active?.cancel();
    active = undefined;
    if (closing) {
      closing.onclose = null;
      closing.close();
      closing = undefined;
    }
    store.clear(null);
  }

  return { getState, subscribe, start, retry, dispose };
}
