import { scenarioEpoch } from "../../../service/runtime-configuration.js";
import type { RuntimeConfiguration } from "../../../service/runtime-contract.js";

export const positionLimits = [
  { id: "fleet-3s", staleAfterMillis: 3000 },
  { id: "fleet-10s", staleAfterMillis: 10000 },
] as const;

export function operatorConfiguration(): RuntimeConfiguration {
  return {
    contractVersion: 2,
    storage: "memory",
    maxStreams: 6,
    identityWindow: 64,
    maxHistoryEntries: 1,
    sources: [{ id: "fleet", epoch: scenarioEpoch }],
    views: positionLimits.map(({ id, staleAfterMillis }) => ({
      id,
      fields: {
        position: {
          sourceId: "fleet",
          type: "position",
          mode: "latestBySequence",
          freshness: { mode: "receiptAge", staleAfterMillis },
        },
      },
    })),
  };
}
