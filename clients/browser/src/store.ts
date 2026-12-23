import type { Resource, Snapshot } from "./protocol.js";

export type Issue =
  | "transport"
  | "timeout"
  | "overload"
  | "policy"
  | "accessDenied"
  | "accessUnavailable"
  | "request"
  | "protocol"
  | "size"
  | "capacity";

export type Entry = Resource &
  Readonly<{
    phase:
      "pending" | "awaitingAck" | "awaitingBaseline" | "current" | "cleared";
    current: Snapshot | null;
    saved: Snapshot | null;
  }>;

export type ViewerState = Readonly<{
  connection:
    | "idle"
    | "connecting"
    | "open"
    | "recovering"
    | "exhausted"
    | "stopped"
    | "disposed";
  issue: Issue | null;
  resources: readonly Entry[];
  pendingCount: number;
}>;

type Listener = () => void;

function notify(listener: Listener) {
  try {
    listener();
  } catch {
    console.error("ZooGlass viewer listener failed");
  }
}

function state(
  connection: ViewerState["connection"],
  resources: Entry[],
  issue: Issue | null = null,
): ViewerState {
  return Object.freeze({
    connection,
    issue,
    resources: Object.freeze(resources),
    pendingCount: resources.filter((entry) => !entry.current).length,
  });
}

export class Store {
  private readonly listeners = new Set<Listener>();
  private value: ViewerState;

  constructor(
    private readonly pairs: readonly Resource[],
    private readonly onClear?: Listener,
  ) {
    this.value = state("idle", this.empty("pending"));
  }

  private empty(phase: "pending" | "cleared") {
    return this.pairs.map((pair) =>
      Object.freeze({ ...pair, phase, current: null, saved: null }),
    );
  }

  readonly getState = () => this.value;

  readonly subscribe = (listener: Listener) => {
    if (
      this.value.connection === "disposed" ||
      typeof listener !== "function"
    ) {
      throw new Error("Cannot subscribe to viewer");
    }
    const registration = () => listener();
    this.listeners.add(registration);
    notify(registration);
    return () => {
      this.listeners.delete(registration);
    };
  };

  private commit(next: ViewerState) {
    this.value = next;
    if (
      this.onClear &&
      (next.connection === "stopped" || next.connection === "disposed")
    ) {
      notify(this.onClear);
    }
    for (const listener of [...this.listeners]) {
      if (this.value !== next) {
        break;
      }
      if (this.listeners.has(listener)) {
        notify(listener);
      }
    }
  }

  connecting() {
    const entries = this.value.resources.map((entry) =>
      Object.freeze({ ...entry, phase: "pending" as const }),
    );
    this.commit(state("connecting", entries, this.value.issue));
  }

  interrupt(
    connection: "recovering" | "exhausted",
    issue: Issue,
    retain: boolean,
  ) {
    const resources = this.value.resources.map((entry) =>
      Object.freeze({
        ...entry,
        phase: "cleared" as const,
        current: null,
        saved: retain ? (entry.current ?? entry.saved) : null,
      }),
    );
    this.commit(state(connection, resources, issue));
  }

  replace(
    index: number,
    phase: Entry["phase"],
    current: Snapshot | null = null,
  ) {
    const resources = [...this.value.resources];
    resources[index] = Object.freeze({
      ...resources[index],
      phase,
      current,
      saved: current ? null : resources[index].saved,
    });
    this.commit(state("open", resources));
  }

  clear(issue: Issue | null) {
    this.commit(
      state(issue ? "stopped" : "disposed", this.empty("cleared"), issue),
    );
    if (!issue) {
      this.listeners.clear();
    }
  }
}
