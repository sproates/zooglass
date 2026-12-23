import {
  createViewer,
  type Viewer,
  type ViewerState,
} from "../../clients/browser/dist/browser/zooglass-browser.js";
import type { ViewSnapshot } from "../vehicle-tracker/src/subscription-client.js";
import { present } from "./presentation.js";

interface Screen {
  connected: boolean;
  connection: string;
  snapshots: Map<string, ViewSnapshot>;
  resources: ViewerState["resources"];
  accept(snapshot: ViewSnapshot): void;
}

interface DemoOptions {
  name: "order" | "sports";
  views: readonly string[];
  ids: readonly string[];
  model: Screen;
  redraw(): void;
  onAttempt?(): void;
  onLost?(): void;
  onSnapshot?(snapshot: ViewSnapshot): void;
  onReady?(): void;
}

/** Page lifetime, presentation and Workbench observations stay outside the viewer. */
export function connectDemo({
  name,
  views,
  ids,
  model,
  redraw,
  onAttempt,
  onLost,
  onSnapshot,
  onReady,
}: DemoOptions) {
  const resources = views.flatMap((viewId) =>
    ids.map((entityId) => ({ viewId, entityId })),
  );
  const retry = document.querySelector<HTMLButtonElement>("#retry-views")!;
  let viewer: Viewer | undefined;
  let generation = 0;
  let observationIndex = 0;

  function report(event: string, detail: object = {}) {
    document.dispatchEvent(
      new CustomEvent(name + "-observation", {
        detail: {
          type: "observation",
          event,
          connectionGeneration: generation,
          observationIndex: ++observationIndex,
          ...detail,
        },
      }),
    );
  }

  function show(message: string, live = false) {
    model.connected = live;
    model.connection = message;
    redraw();
  }

  function bind(session: Viewer) {
    let previous = session.getState();
    session.subscribe(() => {
      const state = session.getState();
      if (
        viewer !== session ||
        state === previous ||
        state.connection === "disposed"
      )
        return;
      const before = previous;
      previous = state;
      model.resources = state.resources;
      retry.hidden = state.connection !== "exhausted";
      if (state.connection === "connecting") {
        generation++;
        observationIndex = 0;
        onAttempt?.();
        show("Connecting · awaiting fresh snapshots");
        return;
      }
      if (state.connection !== "open") {
        if (
          before.connection === "open" ||
          before.connection === "connecting"
        ) {
          report("closed");
          onLost?.();
        }
        if (state.connection === "stopped") {
          model.snapshots.clear();
          show("Updates stopped · " + state.issue);
        } else {
          const saved = model.snapshots.size ? " · saved snapshots" : "";
          show(
            "Disconnected" +
              saved +
              (state.connection === "exhausted"
                ? " · retry limit reached"
                : " · retrying"),
          );
        }
        return;
      }
      if (before.connection === "connecting") report("opened");
      for (const [index, entry] of state.resources.entries()) {
        if (entry === before.resources[index]) continue;
        if (entry.phase === "awaitingBaseline") {
          report("subscribed", {
            viewId: entry.viewId,
            entityId: entry.entityId,
          });
        }
        if (!entry.current) continue;
        let snapshot: ViewSnapshot;
        try {
          snapshot = present(entry.current);
          model.accept(snapshot);
        } catch {
          session.dispose();
          model.resources = [];
          model.snapshots.clear();
          show("Updates stopped · invalid demo data");
          return;
        }
        onSnapshot?.(snapshot);
        report("view-update", snapshot);
        if (viewer !== session) return;
        if (state.pendingCount === 0 && before.pendingCount !== 0) {
          show("Receiving live snapshots", true);
          onReady?.();
        } else redraw();
      }
    });
    session.start();
  }

  let hiddenByPage = false;
  function resume() {
    if (hiddenByPage || document.hidden || viewer) return;
    viewer = createViewer({
      access: "open",
      resources,
      retainOnDisconnect: true,
    });
    bind(viewer);
  }
  function suspend() {
    const old = viewer;
    viewer = undefined;
    old?.dispose();
    if (old) onLost?.();
    model.resources = [];
    retry.hidden = true;
    show("Disconnected · page suspended");
  }
  const visibility = () => (document.hidden ? suspend() : resume());
  function hide(event: PageTransitionEvent) {
    hiddenByPage = true;
    if (event.persisted) suspend();
    else close();
  }
  function restore() {
    hiddenByPage = false;
    resume();
  }
  function close() {
    document.removeEventListener("visibilitychange", visibility);
    window.removeEventListener("pagehide", hide);
    window.removeEventListener("pageshow", restore);
    retry.onclick = null;
    suspend();
  }
  retry.onclick = () => viewer?.retry();
  document.addEventListener("visibilitychange", visibility);
  window.addEventListener("pagehide", hide);
  window.addEventListener("pageshow", restore);
  resume();
  return { close };
}
