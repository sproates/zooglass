import { reportAge } from "./report-age.js";
import * as L from "/vendor/leaflet/leaflet-src.esm.js";
import { addMapTiles, type MapConfiguration } from "../fleet/map-tiles.js";

interface Car {
  id: string;
  name: string;
  roads: string[];
  bounds: [number, number][];
}
interface Position {
  sequence: number;
  latitude: number;
  longitude: number;
  observedAt: number;
}
const cars: Car[] = await fetch("/cars.json").then((response) =>
  response.ok
    ? response.json()
    : Promise.reject(new Error("Car catalogue unavailable")),
);
const configuration: MapConfiguration = await fetch("/map-config.json").then(
  (response) =>
    response.ok
      ? response.json()
      : Promise.reject(new Error("Map configuration unavailable")),
);
const map = L.map("map", { attributionControl: false }).setView(
  [36.146, -5.355],
  15,
);
const tiles = addMapTiles(map, configuration);
const markers = new Map<string, L.Marker>();
const positions = new Map<string, Position>();
let selected: string | undefined;
let fitted = false;
let socket: WebSocket | undefined;
let retry: ReturnType<typeof setTimeout> | undefined;
let stopped = false;
let connected = false;
let awaiting = new Set(cars.map((car) => car.id));
let latestNotice = 0;
let noticeUntil = 0;
const status = document.getElementById("connection")!;
const selection = document.getElementById("selection")!;

function fit() {
  if (!positions.size) {
    return;
  }
  map.fitBounds(L.latLngBounds(cars.flatMap((car) => car.bounds)), {
    paddingTopLeft: [40, 70],
    paddingBottomRight: [40, 80],
    maxZoom: 16,
  });
}
document.getElementById("fit")!.addEventListener("click", fit);

function render() {
  for (const car of cars) {
    const position = positions.get(car.id);
    if (!position) {
      continue;
    }
    let marker = markers.get(car.id);
    if (!marker) {
      marker = L.marker([position.latitude, position.longitude], {
        icon: L.divIcon({
          className: "car",
          html: `<span>${cars.indexOf(car) + 1}</span>`,
          iconSize: [36, 44],
          iconAnchor: [18, 44],
        }),
        title: car.name,
        keyboard: true,
        autoPanOnFocus: false,
      }).addTo(map);
      marker.on("click", () => {
        selected = car.id;
        render();
      });
      markers.set(car.id, marker);
    }
    marker.setLatLng([position.latitude, position.longitude]);
    const element = marker.getElement()!;
    const age = reportAge(
      position.observedAt,
      Date.now(),
      connected && !awaiting.has(car.id),
    );
    element.classList.toggle("stale", age.stale);
    element.dataset.observedAt = String(position.observedAt);
    element.dataset.entityId = car.id;
    element.dataset.sequence = String(position.sequence);
    element.setAttribute("aria-label", `Inspect ${car.name}`);
    element.classList.toggle("selected", selected === car.id);
    if (selected === car.id) {
      selection.hidden = false;
      selection.textContent = `${car.name} · ${age.text} · report ${position.sequence}`;
    }
  }
  if (Date.now() > noticeUntil) {
    document.getElementById("notice")!.textContent =
      "Six simulated cars · grey markers show older reports, not current locations.";
  }
  if (!fitted && positions.size === cars.length) {
    fitted = true;
    fit();
  }
}

function connect() {
  clearTimeout(retry);
  if (stopped || document.hidden) {
    return;
  }
  const previous = socket;
  socket = undefined;
  previous?.close();
  connected = false;
  awaiting = new Set(cars.map((car) => car.id));
  render();
  status.textContent = "Connecting…";
  const current = new WebSocket(`ws://${location.host}/views/live`);
  socket = current;
  current.onopen = () => {
    if (socket !== current) {
      return;
    }
    connected = true;
    render();
    status.textContent = "Receiving positions";
    for (const car of cars) {
      current.send(
        JSON.stringify({
          action: "subscribe",
          viewId: "driving",
          entityId: car.id,
        }),
      );
    }
  };
  current.onmessage = (event) => {
    if (socket !== current) {
      return;
    }
    try {
      const message = JSON.parse(event.data);
      if (
        message.type !== "view-update" ||
        message.viewId !== "driving" ||
        !cars.some((car) => car.id === message.entityId)
      ) {
        return;
      }
      const data = message.data;
      if (!data || typeof data !== "object" || Array.isArray(data)) {
        return;
      }

      const position = data.position;
      if (position === undefined) {
        // The full snapshot supersedes even a marker retained across a disconnect.
        positions.delete(message.entityId);
        markers.get(message.entityId)?.remove();
        markers.delete(message.entityId);
        if (selected === message.entityId) {
          selected = undefined;
          selection.hidden = true;
          selection.textContent = "";
        }
      } else {
        if (
          !position ||
          ![
            position.sequence,
            position.latitude,
            position.longitude,
            position.observedAt,
          ].every(Number.isFinite) ||
          Math.abs(position.latitude) > 90 ||
          Math.abs(position.longitude) > 180
        ) {
          return;
        }
        positions.set(message.entityId, position);
      }
      awaiting.delete(message.entityId);
      const notice = data.notice;
      if (
        notice &&
        Number.isFinite(notice.at) &&
        notice.at > latestNotice &&
        Date.now() - notice.at < 12000 &&
        typeof notice.text === "string"
      ) {
        latestNotice = notice.at;
        noticeUntil = notice.at + 12000;
        const car = cars.find((car) => car.id === message.entityId)!;
        document.getElementById("notice")!.textContent =
          `Simulator · ${car.name}: ${notice.text}`;
      }
      render();
    } catch {
      status.textContent = "Invalid position received";
    }
  };
  current.onclose = () => {
    if (socket !== current || stopped) {
      return;
    }
    connected = false;
    render();
    status.textContent = "Disconnected · retrying";
    retry = setTimeout(connect, 1500);
  };
  current.onerror = () => current.close();
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    connect();
  } else {
    clearTimeout(retry);
    socket?.close();
  }
});
window.addEventListener("pageshow", () => {
  if (!socket || socket.readyState > WebSocket.OPEN) {
    connect();
  }
});
let resizeFrame: number | undefined;
const resize = new ResizeObserver(() => {
  if (stopped || resizeFrame !== undefined) {
    return;
  }
  // Tile loading can change the footer height and resize the map again. Let
  // observer delivery finish before Leaflet updates tiles and their status.
  resizeFrame = requestAnimationFrame(() => {
    resizeFrame = undefined;
    map.invalidateSize();
  });
});
resize.observe(document.getElementById("map")!);
connect();

const ageTimer = setInterval(render, 1000);
window.addEventListener("pagehide", (event) => {
  clearTimeout(retry);
  socket?.close();
  connected = false;
  render();
  if (!event.persisted) {
    stopped = true;
    clearInterval(ageTimer);
    resize.disconnect();
    if (resizeFrame !== undefined) {
      cancelAnimationFrame(resizeFrame);
      resizeFrame = undefined;
    }
    tiles.close();
    map.remove();
  }
});
