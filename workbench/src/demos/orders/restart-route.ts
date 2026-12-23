import type { createBrowserDataRoute } from "../../browser/browser-data-route.js";

export type ViewerRoute = Pick<
  ReturnType<typeof createBrowserDataRoute>,
  "upgrade"
>;

/** Keep a planned JVM restart from consuming every browser retry on immediate 503s. */
export function restartRoute(signal: AbortSignal) {
  const waiting = new Set<(route?: ViewerRoute) => void>();
  let finished = false;

  function finish(route?: ViewerRoute) {
    finished = true;
    signal.removeEventListener("abort", abort);
    for (const release of waiting) release(route);
  }
  const abort = () => finish();
  signal.addEventListener("abort", abort, { once: true });

  const upgrade: ViewerRoute["upgrade"] = (request, socket, head) => {
    if (finished || signal.aborted || waiting.size >= 16) {
      socket.destroy();
      return;
    }
    // Hold only the handshake, never subscriptions or snapshots. Leave room
    // for the upstream upgrade inside the viewer's ten-second open deadline.
    const timer = setTimeout(drop, 8000);
    function drop() {
      release();
    }
    function release(route?: ViewerRoute) {
      if (!waiting.delete(release)) return;
      clearTimeout(timer);
      socket.off("close", drop);
      if (!route || signal.aborted || socket.destroyed) {
        socket.destroy();
        return;
      }
      route.upgrade(request, socket, head);
    }
    waiting.add(release);
    socket.once("close", drop);
  };
  return { upgrade, finish };
}
