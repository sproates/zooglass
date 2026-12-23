import {
  Decimal,
  approximate,
  toSafeInteger,
  type Snapshot,
} from "../../clients/browser/dist/browser/zooglass-browser.js";
import type { ViewSnapshot } from "../vehicle-tracker/src/subscription-client.js";

/** Preserve the existing JSON observation contract for these bounded fixtures. */
export function present(snapshot: Snapshot): ViewSnapshot {
  const {
    viewId,
    entityId,
    version,
    data,
    status,
    provenance,
    publicationSequences,
  } = snapshot;
  const odds = (data.market as { odds?: unknown } | undefined)?.odds;
  return JSON.parse(
    JSON.stringify(
      {
        viewId,
        entityId,
        version,
        data,
        status,
        provenance,
        publicationSequences,
      },
      function (this: unknown, key, value) {
        if (typeof value === "bigint") {
          const number = Number(value);
          if (!Number.isSafeInteger(number)) {
            throw new RangeError("Demo counter exceeds the safe integer range");
          }
          return number;
        }
        if (value instanceof Decimal) {
          if (this === odds && ["home", "draw", "away"].includes(key)) {
            return approximate(value);
          }
          return toSafeInteger(value);
        }
        return value;
      },
    ),
  );
}
