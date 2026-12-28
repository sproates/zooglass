import * as L from "/vendor/leaflet/leaflet-src.esm.js";
import { addMapTiles, type MapConfiguration } from "../fleet/map-tiles.js";
import type { Entry } from "/clients/browser/dist/browser/zooglass-browser.js";
import { reading } from "./reading.js";

export interface Car {
  id: string;
  name: string;
  bounds: [number, number][];
}

export function fleetMap(
  cars: Car[],
  config: MapConfiguration,
  select: (id: string) => void,
) {
  const map = L.map("map", { attributionControl: false }).setView(
    [36.146, -5.355],
    15,
  );
  const tiles = addMapTiles(map, config);
  const markers = new Map<string, L.Marker>();
  function fit() {
    map.fitBounds(L.latLngBounds(cars.flatMap((car) => car.bounds)), {
      paddingTopLeft: [40, 90],
      paddingBottomRight: [40, 50],
      maxZoom: 16,
    });
  }
  document.getElementById("fit")!.addEventListener("click", fit);
  let frame = 0;
  const resize = new ResizeObserver(() => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => map.invalidateSize());
  });
  resize.observe(document.getElementById("map")!);
  fit();
  window.addEventListener("pagehide", (event) => {
    if (!event.persisted) {
      resize.disconnect();
      cancelAnimationFrame(frame);
      tiles.close();
      map.remove();
    }
  });
  return (entries: readonly Entry[], selected: string) => {
    cars.forEach((car, index) => {
      const point = reading(entries.find((entry) => entry.entityId === car.id));
      let marker = markers.get(car.id);
      if (!point) {
        marker?.remove();
        markers.delete(car.id);
        return;
      }
      if (!marker) {
        marker = L.marker([point.lat, point.lng], {
          icon: L.divIcon({
            className: "car",
            html: `<span>${index + 1}</span>`,
            iconSize: [36, 44],
            iconAnchor: [18, 44],
          }),
          keyboard: true,
          autoPanOnFocus: false,
          title: car.name,
        }).addTo(map);
        marker.on("click", () => select(car.id));
        markers.set(car.id, marker);
      }
      const node = marker.getElement()!;
      node.classList.toggle("selected", selected === car.id);
      if (
        node.dataset.sequence === String(point.report) &&
        node.dataset.state === point.label
      ) {
        return;
      }
      if (node.dataset.sequence !== String(point.report)) {
        marker.setLatLng([point.lat, point.lng]);
        node.dataset.sequence = String(point.report);
      }
      node.dataset.entityId = car.id;
      node.dataset.state = point.label;
      node.setAttribute("aria-label", `Inspect ${car.name}, ${point.label}`);
      node.classList.toggle("stale", point.label === "Stale");
      node.classList.toggle(
        "unknown",
        point.label === "Unknown" || point.label === "Disconnected",
      );
    });
  };
}
