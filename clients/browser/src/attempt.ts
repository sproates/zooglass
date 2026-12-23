import { Alarm } from "./alarm.js";
import { decode, type Resource } from "./protocol.js";
import { matches } from "./options.js";
import type { Store, Issue } from "./store.js";

export function closeIssue(code: number): Issue {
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

interface AttemptOptions {
  url: string;
  pairs: readonly Resource[];
  sizes: number[];
  store: Store;
  totalDeadline: number;
  ready(): void;
  failed(issue: Issue, closing?: WebSocket): void;
}

/** A single subscription generation. Only a possible close code survives retirement. */
export function attempt({
  url,
  pairs,
  sizes,
  store,
  totalDeadline,
  ready,
  failed,
}: AttemptOptions) {
  const { getState } = store;
  const alarm = new Alarm();
  let socket: WebSocket | undefined;
  let deadline = Infinity;

  function retire() {
    const retired = socket;
    socket = undefined;
    alarm.cancel();
    if (retired) {
      retired.onopen = null;
      retired.onmessage = null;
      retired.onclose = null;
      retired.onerror = null;
    }
    return retired;
  }

  function finish(issue: Issue, awaitClose = false) {
    const retired = retire();
    if (!awaitClose) {
      retired?.close();
    }
    failed(issue, awaitClose ? retired : undefined);
  }

  function expired() {
    if (performance.now() < deadline) {
      return false;
    }
    finish("timeout");
    return true;
  }

  function arm(from: number) {
    deadline = Math.min(totalDeadline, from + 10_000);
    alarm.at(deadline, () => finish("timeout"));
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
    arm(performance.now());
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
      alarm.cancel();
      deadline = Infinity;
      ready();
    }
    store.replace(index, "current", message.update);
    if (baseline && getState().pendingCount > 0) {
      requestNext();
    }
  }

  function start(started: number) {
    deadline = Math.min(totalDeadline, started + 10_000);
    if (expired()) {
      return;
    }
    let active: WebSocket;
    try {
      active = new WebSocket(url);
    } catch {
      finish("transport");
      return;
    }
    socket = active;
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
      if (socket === active) {
        finish("transport", true);
      }
    };
    active.onclose = (event) => {
      if (socket === active) {
        finish(closeIssue(event.code));
      }
    };
    arm(started);
  }

  return { start, cancel: () => retire()?.close() };
}
