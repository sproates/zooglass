import {
  approximate,
  toSafeInteger,
  Decimal,
  type Entry,
} from "/clients/browser/dist/browser/zooglass-browser.js";

export function reading(entry?: Entry) {
  const snapshot = entry?.current ?? entry?.saved;
  const value = snapshot?.data.position;
  if (
    !value ||
    typeof value !== "object" ||
    !("sequence" in value) ||
    !("latitude" in value) ||
    !("longitude" in value)
  ) {
    return;
  }
  const { sequence, latitude, longitude } = value;
  if (!(
    sequence instanceof Decimal &&
    latitude instanceof Decimal &&
    longitude instanceof Decimal
  )) {
    return;
  }
  let lat: number, lng: number, report: number;
  try {
    lat = approximate(latitude);
    lng = approximate(longitude);
    report = toSafeInteger(sequence);
  } catch {
    return;
  }
  if (Math.abs(lat) > 90 || Math.abs(lng) > 180 || report < 1) {
    return;
  }
  const status = snapshot?.status.fields.position?.freshness;
  return {
    report,
    lat,
    lng,
    label: !entry?.current
      ? "Disconnected"
      : status === "fresh"
        ? "Fresh"
        : status === "stale"
          ? "Stale"
          : "Unknown",
  };
}
