import {
  createViewer,
  type Viewer,
  type ViewerState,
} from "/clients/browser/dist/browser/zooglass-browser.js";

export type Interval = 1 | 6 | "silent";
export type Command =
  | { kind: "set"; carId: string; interval: Interval }
  | { kind: "delay"; carId: string }
  | { kind: "restore" };
export interface ControlState {
  runId: string;
  revision: number;
  ready: boolean;
  feeds: {
    carId: string;
    interval: Interval;
    heldReport?: number;
    released?: { report: number; after: number };
  }[];
  pending?: Command;
  effectiveTick?: number;
  rejected?: string;
}

export interface OperatorModel {
  control?: ControlState;
  state?: ViewerState;
  live: boolean;
  available: boolean;
  sending: boolean;
  declined: boolean;
  enabled: boolean;
}

export function connect(ids: string[], redraw: () => void) {
  let socket: WebSocket | undefined;
  let control: ControlState | undefined;
  let viewer: Viewer | undefined;
  let state: ViewerState | undefined;
  let timer: number | undefined;
  let replyDeadline: number | undefined;
  let available = false;
  let sending = false;
  let declined = false;
  let hidden = false;
  let mismatch = false;
  let failures = 0;

  function startViews(runId: string) {
    const session = createViewer({
      access: "open",
      retainOnDisconnect: true,
      endpoint: `ws://${location.host}/views/live/${runId}`,
      resources: ["fleet-3s", "fleet-10s"].flatMap((viewId) =>
        ids.map((entityId) => ({ entityId, viewId })),
      ),
    });
    viewer = session;
    session.subscribe(() => {
      if (session === viewer) {
        state = session.getState();
        redraw();
      }
    });
    session.start();
  }

  function suspend() {
    clearTimeout(replyDeadline);
    clearTimeout(timer);
    const previous = socket;
    socket = undefined;
    previous?.close();
    available = false;
    sending = false;
    const session = viewer;
    viewer = undefined;
    session?.dispose();
    state = undefined;
    redraw();
  }

  // A lost reply leaves the outcome unknown. Reconnect to read authoritative
  // state without submitting the command a second time.
  function expectReply(peer: WebSocket) {
    clearTimeout(replyDeadline);
    replyDeadline = window.setTimeout(() => {
      if (socket === peer) {
        peer.close();
      }
    }, 10000);
  }

  function resume() {
    if (socket || hidden || document.hidden || mismatch) {
      return;
    }
    clearTimeout(timer);
    const peer = new WebSocket("ws://" + location.host + "/operator");
    socket = peer;
    expectReply(peer);
    peer.onmessage = (event) => {
      if (socket !== peer) {
        return;
      }
      clearTimeout(replyDeadline);
      let next: ControlState;
      try {
        next = JSON.parse(event.data);
        if (
          typeof next.runId !== "string" ||
          !Number.isSafeInteger(next.revision) ||
          !Array.isArray(next.feeds) ||
          next.feeds.length !== ids.length ||
          !ids.every((id, index) => next.feeds[index]?.carId === id)
        ) {
          throw new Error("Unexpected fleet state");
        }
      } catch {
        peer.close();
        return;
      }
      if (control && next.runId !== control.runId) {
        mismatch = true;
        suspend();
        location.reload();
        return;
      }
      // A rejection is local to this tab. Fleet broadcasts must not erase it.
      if (next.rejected) {
        declined = true;
      }
      control = next;
      sending = false;
      available = true;
      failures = 0;
      if (!viewer) {
        startViews(next.runId);
      }
      redraw();
    };
    peer.onerror = () => peer.close();
    peer.onclose = () => {
      if (socket !== peer) {
        return;
      }
      clearTimeout(replyDeadline);
      socket = undefined;
      available = false;
      sending = false;
      redraw();
      timer = window.setTimeout(
        resume,
        Math.min(1000 * 2 ** Math.min(failures++, 3), 8000),
      );
    };
  }

  window.addEventListener("pagehide", () => {
    hidden = true;
    suspend();
  });
  window.addEventListener("pageshow", () => {
    hidden = false;
    resume();
  });
  document.addEventListener("visibilitychange", () =>
    document.hidden ? suspend() : resume(),
  );
  document.getElementById("retry-views")!.addEventListener("click", () => {
    if (viewer?.getState().connection === "exhausted") {
      viewer.retry();
    }
  });
  const live = () => state?.connection === "open" && state.pendingCount === 0;
  const enabled = () =>
    available &&
    live() &&
    control?.ready &&
    !control.pending &&
    !sending &&
    socket?.readyState === WebSocket.OPEN;
  return {
    resume,
    read: (): OperatorModel => ({
      control,
      state,
      live: live(),
      available,
      sending,
      declined,
      enabled: !!enabled(),
    }),
    send(command: Command) {
      if (!enabled() || !control || !socket) {
        return;
      }
      declined = false;
      sending = true;
      expectReply(socket);
      socket.send(
        JSON.stringify({
          ...command,
          runId: control.runId,
          revision: control.revision,
        }),
      );
      redraw();
    },
  };
}
