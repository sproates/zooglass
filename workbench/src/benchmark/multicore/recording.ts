/** Only pure entity evaluation is considered transferable. Nested stage/commit timings aren't summed. */
export const settings = `<?xml version="1.0" encoding="UTF-8"?>
<configuration version="2.0" label="Multicore feasibility">
  <event name="jdk.MethodTrace">
    <setting name="enabled">true</setting><setting name="threshold">0 ns</setting>
    <setting name="stackTrace">false</setting>
    <setting name="filter">io.zooglass.runtime.BoundView::evaluate</setting>
  </event>
  <event name="jdk.ExecutionSample"><setting name="enabled">true</setting><setting name="period">1 ms</setting></event>
</configuration>`;
interface Event {
  type: string;
  values: {
    startTime: string;
    duration?: string;
    method?: { type: { name: string }; name: string; descriptor: string };
    stackTrace?: {
      frames: { method: { type: { name: string }; name: string } }[];
    };
  };
}
export function durationMs(value: string) {
  const match = /^PT(\d+)(?:\.(\d{1,9}))?S$/.exec(value);
  if (!match) throw new Error("Invalid bounded JFR duration");
  return Number(match[1]) * 1000 + Number(`0.${match[2] ?? 0}`) * 1000;
}
interface Window {
  startEpochMs: number;
  endEpochMs: number;
}
const evaluateDescriptor =
  "(Lio/zooglass/runtime/Publication;Ltools/jackson/databind/JsonNode;Lio/zooglass/runtime/StateImage$StoredView;ILjava/lang/Long;JLio/zooglass/runtime/PublicationExplanation$Target;)Lio/zooglass/runtime/BoundView$Evaluation;";

// Preserve the sub-millisecond part that Date.parse discards.
function epochMs(value: string) {
  const match =
    /^(.*T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})$/.exec(value);
  if (!match) throw new Error("Invalid JFR timestamp");
  const epoch =
    Date.parse(match[1] + match[3]) + Number(`0.${match[2] ?? 0}`) * 1000;
  if (!Number.isFinite(epoch)) throw new Error("Invalid JFR timestamp");
  return epoch;
}
// Use mutually exclusive stack contexts. A copy nested inside delivery or
// evaluation stays attributed to that context. No context is a CPU-time counter.
function sampleBucket(names: string[]) {
  if (!names.length) return "unknown";
  if (names.some((n) => n.includes("BoundView.evaluate"))) return "evaluation";
  if (
    names.some(
      (n) => n.includes("publishChanges") || n.includes("SnapshotBroadcaster"),
    )
  )
    return "delivery";
  if (
    names.some(
      (n) =>
        n.includes("ViewCoordinator.install") ||
        n.includes("InMemoryState.install"),
    )
  )
    return "install";
  if (
    names.some(
      (n) =>
        n.includes("ViewTransitions.stage") || n.includes("stageAndInstall"),
    )
  ) {
    return names.some(
      (n) => n.includes("Map.copyOf") || n.includes("HashMap.putMapEntries"),
    )
      ? "stagingMapCopy"
      : "staging";
  }
  if (
    names.some((n) =>
      /jackson.*(?:[sS]erializ|writeValue|readValue|readTree)/.test(n),
    )
  )
    return "serialisation";
  return "other";
}
export function analyse(
  json: unknown,
  expected: number,
  elapsedMs: number,
  window?: Window,
) {
  const events = (json as { recording: { events: Event[] } }).recording?.events;
  if (!Array.isArray(events)) throw new Error("Missing JFR events");
  if (
    !Number.isFinite(elapsedMs) ||
    elapsedMs <= 0 ||
    !Number.isSafeInteger(expected) ||
    expected < 1
  ) {
    throw new Error("Invalid measured batch");
  }
  if (
    window &&
    (!Number.isFinite(window.startEpochMs) ||
      !Number.isFinite(window.endEpochMs) ||
      window.endEpochMs < window.startEpochMs ||
      Math.abs(window.endEpochMs - window.startEpochMs - elapsedMs) > 5)
  ) {
    throw new Error("Wall clock drift prevents JFR attribution");
  }
  let excludedSamples = 0;
  let calls = 0,
    evaluationMs = 0;
  const samples: Record<string, number> = {
    evaluation: 0,
    staging: 0,
    stagingMapCopy: 0,
    install: 0,
    delivery: 0,
    serialisation: 0,
    other: 0,
    unknown: 0,
  };
  for (const { type, values } of events) {
    const startMs = window ? epochMs(values.startTime) : undefined;
    if (type === "jdk.MethodTrace") {
      const m = values.method;
      if (
        m?.type.name !== "io/zooglass/runtime/BoundView" ||
        m.name !== "evaluate" ||
        m.descriptor !== evaluateDescriptor
      ) {
        throw new Error("Unexpected traced method signature");
      }
      const duration = durationMs(values.duration!);
      // Date.now boundaries have millisecond resolution. The recorder was started
      // after warm-up and stopped before snapshots; all traced calls must fit.
      if (
        window &&
        startMs !== undefined &&
        (startMs < window.startEpochMs - 1 ||
          startMs + duration > window.endEpochMs + 1)
      ) {
        throw new Error("Traced method outside measured batch");
      }
      calls++;
      evaluationMs += duration;
    } else if (type === "jdk.ExecutionSample") {
      if (
        window &&
        startMs !== undefined &&
        (startMs < window.startEpochMs || startMs >= window.endEpochMs)
      ) {
        excludedSamples++;
        continue;
      }
      const names =
        values.stackTrace?.frames.map(
          (f) => `${f.method.type.name}.${f.method.name}`,
        ) ?? [];
      samples[sampleBucket(names)]++;
    }
  }
  if (
    calls !== expected ||
    !Number.isFinite(evaluationMs) ||
    evaluationMs < 0 ||
    evaluationMs > elapsedMs
  ) {
    throw new Error(
      `Method evidence doesn't match measured cohort: ${calls}/${expected}, ${evaluationMs}/${elapsedMs} ms`,
    );
  }
  return {
    calls,
    evaluationMs,
    samples,
    excludedSamples,
    evaluationElapsedFraction: evaluationMs / elapsedMs,
    optimisticFourWorkerReduction: (0.75 * evaluationMs) / elapsedMs,
    limitation:
      "Illustrative four-worker Amdahl scenario for this traced method only. It assumes four independent runnable entities, ignores overhead and overlap with commits, and does not bound the whole proposed scheduler. Samples locate work, not CPU seconds or elapsed fractions.",
  };
}
