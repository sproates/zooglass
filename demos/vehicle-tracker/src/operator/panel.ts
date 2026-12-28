import type { Command, Interval, OperatorModel } from "./connection.js";
import type { Car } from "./map.js";
import { reading } from "./reading.js";

const byId = (id: string) => document.getElementById(id)!;
const button = (id: string) => byId(id) as HTMLButtonElement;
const labels = { "1": "Every tick", "6": "Every 6 ticks", silent: "Silent" };

function text(id: string, value: string) {
  const node = byId(id);
  if (node.textContent !== value) {
    node.textContent = value;
  }
}

function message({ available, sending, state, control }: OperatorModel) {
  if (!available) {
    return control
      ? "Controls disconnected. Reconnecting…"
      : "Connecting to operator…";
  }
  if (state?.connection === "stopped") {
    return "Views stopped. Reload to reconnect.";
  }
  if (!state || state.connection !== "open" || state.pendingCount) {
    return "Reporting controls need a live position feed.";
  }
  if (sending) {
    return "Sending change…";
  }
  const action = control?.pending;
  if (!action) {
    return "";
  }
  const name =
    action.kind === "restore"
      ? "Restore all feeds"
      : action.carId.replace("car-", "Car ") +
        " · " +
        (action.kind === "delay"
          ? "Delay next report"
          : labels[action.interval]);
  return name + " pending for tick " + control?.effectiveTick;
}

function compare(model: OperatorModel, id: string) {
  const [short, long] = ["short", "long"].map((key, i) => {
    const point = reading(
      model.state?.resources.find(
        (entry) =>
          entry.viewId === (i ? "fleet-10s" : "fleet-3s") &&
          entry.entityId === id,
      ),
    );
    const label = point?.label ?? "Waiting";
    text(key, label);
    byId(key).dataset.state = label;
    text(key + "-id", point ? "Report " + point.report : "No position");
    return point;
  });
  let explanation = "Waiting for both views.";
  if (short && long) {
    if (!model.live) {
      explanation =
        "Waiting for live updates. Saved reports may be out of date.";
    } else if (short.report !== long.report) {
      explanation = "The views are showing different reports.";
    } else if (short.label === "Stale" && long.label === "Fresh") {
      explanation =
        "Same position. Too old for the 3-second limit, still fresh at 10 seconds.";
    } else if (short.label === "Stale" && long.label === "Stale") {
      explanation =
        "Both limits have expired. The marker shows the last known position.";
    } else if (short.label === "Fresh" && long.label === "Fresh") {
      explanation =
        "Both views are fresh. Try every 6 ticks to see the shorter limit expire.";
    } else {
      explanation = "Each view reports its own freshness.";
    }
  }
  text("explain", explanation);
}

export function createPanel(
  cars: Car[],
  select: (id: string) => void,
  setLimit: (value: string) => void,
  send: (command: Command) => void,
) {
  let carId = cars[0].id;
  // Keep the focused button in the tab order while a request is pending.
  function bind(target: HTMLButtonElement, command: () => Command) {
    target.onclick = () => {
      if (target.getAttribute("aria-disabled") === "false") {
        send(command());
      }
    };
  }

  const tabs = cars.map((car, index) => {
    const tab = document.createElement("button");
    tab.append(String(index + 1), document.createElement("small"));
    tab.onclick = () => select(car.id);
    byId("cars").append(tab);
    return tab;
  });

  const limits = Array.from(
    document.querySelectorAll<HTMLButtonElement>("[data-limit]"),
  );
  for (const limit of limits) {
    limit.onclick = () => setLimit(limit.dataset.limit!);
  }
  const intervals = Array.from(
    document.querySelectorAll<HTMLButtonElement>("[data-interval]"),
  );
  for (const choice of intervals) {
    const interval: Interval =
      choice.dataset.interval === "silent"
        ? "silent"
        : choice.dataset.interval === "6"
          ? 6
          : 1;
    bind(choice, () => ({ kind: "set", carId, interval }));
  }
  bind(button("delay"), () => ({ kind: "delay", carId }));
  bind(button("restore"), () => ({ kind: "restore" }));
  function expand(open = true) {
    byId("panel").hidden = !open;
    text("toggle", open ? "Hide details" : "Show details");
    button("toggle").setAttribute("aria-expanded", String(open));
  }
  button("toggle").onclick = () => expand(byId("panel").hidden);

  function render(selected: string, limit: string, model: OperatorModel) {
    carId = selected;
    const { control, state, enabled, live } = model;
    text(
      "connection",
      live
        ? "Live positions"
        : state?.connection === "exhausted"
          ? "Disconnected"
          : state?.connection === "stopped"
            ? "Views stopped"
            : state?.connection === "recovering"
              ? "Disconnected · retrying"
              : "Connecting…",
    );
    byId("connection").dataset.live = String(live);
    byId("retry-views").hidden = state?.connection !== "exhausted";
    text("feedback", message(model));
    text(
      "declined",
      model.declined
        ? "Change declined. Check the current settings and try again."
        : "",
    );
    const feeds = control?.feeds ?? [];
    tabs.forEach((tab, index) => {
      const feed = feeds[index];
      const car = cars[index];
      const label = !feed
        ? "…"
        : feed.heldReport
          ? "Delay"
          : feed.interval === 1
            ? "1 tick"
            : feed.interval === 6
              ? "6 ticks"
              : "Silent";
      if (tab.lastElementChild!.textContent !== label) {
        tab.lastElementChild!.textContent = label;
      }
      tab.setAttribute("aria-label", car.name + ", " + label);
      tab.setAttribute("aria-pressed", String(car.id === selected));
      tab.dataset.changed = String(
        !!feed && (feed.interval !== 1 || !!feed.heldReport),
      );
    });
    for (const item of limits) {
      item.setAttribute("aria-pressed", String(item.dataset.limit === limit));
    }
    text("name", cars.find((car) => car.id === selected)!.name);
    compare(model, selected);
    const feed = feeds.find((item) => item.carId === selected);
    const holding = feeds.some((item) => item.heldReport);
    for (const choice of intervals) {
      choice.setAttribute(
        "aria-pressed",
        String(choice.dataset.interval === String(feed?.interval)),
      );
      choice.setAttribute(
        "aria-disabled",
        String(!enabled || !!feed?.heldReport),
      );
    }
    button("restore").setAttribute(
      "aria-disabled",
      String(!enabled || holding),
    );
    button("delay").setAttribute(
      "aria-disabled",
      String(!enabled || !!feed?.heldReport || feed?.interval !== 1),
    );
    text(
      "restore-note",
      holding ? "Restore unlocks when all delayed reports are sent." : "",
    );
    const last = feed?.released;
    text(
      "delay-note",
      feed?.heldReport
        ? `Simulator holding report ${feed.heldReport}. Changes resume after release.`
        : feed?.interval !== 1
          ? "Choose Every tick to delay a report."
          : "Hold one report for five ticks while newer reports arrive.",
    );
    text(
      "last-release",
      last
        ? `Simulator sent report ${last.report} after report ${last.after}.`
        : "",
    );
  }
  return { render, expand };
}
