import { connect } from "./connection.js";
import { fleetMap, type Car } from "./map.js";
import { createPanel } from "./panel.js";
import type { MapConfiguration } from "../fleet/map-tiles.js";

async function load<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) {
    throw new Error(path + " unavailable");
  }
  return response.json();
}
const [cars, config] = await Promise.all([
  load<Car[]>("/cars.json"),
  load<MapConfiguration>("/map-config.json"),
]);
let selected = cars[0].id;
let limit = "3";
let frame = 0;
function redraw() {
  if (frame) {
    return;
  }
  frame = requestAnimationFrame(() => {
    frame = 0;
    const model = channel.read();
    const entries = model.state?.resources ?? [];
    map(
      entries.filter((entry) => entry.viewId === "fleet-" + limit + "s"),
      selected,
    );
    panel.render(selected, limit, model);
  });
}
function select(id: string) {
  selected = id;
  panel.expand();
  // Command targets and eligibility must change before the next input event.
  panel.render(selected, limit, channel.read());
  redraw();
}
document.getElementById("workspace")!.hidden = false;
const channel = connect(
  cars.map((car) => car.id),
  redraw,
);
const panel = createPanel(
  cars,
  select,
  (value) => {
    limit = value;
    redraw();
  },
  channel.send,
);
const map = fleetMap(cars, config, select);
channel.resume();
redraw();
