// JDK 25 filters by class and method name. Select the measured overloads by JVM
// descriptor when reading the trace; ViewCoordinator.apply also has a public wrapper.
export const settings = `<?xml version="1.0" encoding="UTF-8"?>
<configuration version="2.0" label="Multicore measurement correction">
  <event name="jdk.MethodTrace">
    <setting name="enabled">true</setting><setting name="threshold">0 ns</setting>
    <setting name="stackTrace">false</setting>
    <setting name="filter">io.zooglass.runtime.ViewCoordinator::apply;io.zooglass.runtime.ViewCoordinator::install;io.zooglass.runtime.BoundView::evaluate</setting>
  </event>
  <event name="jdk.ExecutionSample"><setting name="enabled">true</setting><setting name="period">1 ms</setting></event>
</configuration>`;
interface Event {
  type: string;
  values: {
    startTime: string;
    duration?: string;
    eventThread?: { javaThreadId: number };
    method?: { type: { name: string }; name: string; descriptor: string };
    stackTrace?: {
      frames: { method: { type: { name: string }; name: string } }[];
    };
  };
}
interface Window {
  startEpochMs: number;
  endEpochMs: number;
  guardStartEpochMs: number;
  guardEndEpochMs: number;
}
const descriptors = {
  apply:
    "(Lio/zooglass/runtime/Publication;Lio/zooglass/runtime/PublicationExplanation;)Lio/zooglass/runtime/PublicationOutcome;",
  install:
    "(Lio/zooglass/runtime/StateImage;JLjava/util/Map;Lio/zooglass/runtime/ViewTransitions$Result;Lio/zooglass/runtime/ReceiptClock$Sample;)V",
  evaluate:
    "(Lio/zooglass/runtime/Publication;Ltools/jackson/databind/JsonNode;Lio/zooglass/runtime/StateImage$StoredView;ILjava/lang/Long;JLio/zooglass/runtime/PublicationExplanation$Target;)Lio/zooglass/runtime/BoundView$Evaluation;",
};
type Method = keyof typeof descriptors;
function tracedMethod(method: Event["values"]["method"]): Method | "wrapper" {
  if (method?.type.name === "io/zooglass/runtime/ViewCoordinator") {
    if (
      method.name === "apply" &&
      method.descriptor ===
        "(Lio/zooglass/runtime/Publication;)Lio/zooglass/runtime/PublicationOutcome;"
    )
      return "wrapper";
    if (method.name === "apply" && method.descriptor === descriptors.apply)
      return "apply";
    if (method.name === "install" && method.descriptor === descriptors.install)
      return "install";
  }
  if (
    method?.type.name === "io/zooglass/runtime/BoundView" &&
    method.name === "evaluate" &&
    method.descriptor === descriptors.evaluate
  )
    return "evaluate";
  throw new Error("Unexpected traced method signature");
}
const nsPerMs = 1_000_000n;
function durationNs(value: string | undefined) {
  const match = /^PT(\d+)(?:\.(\d{1,9}))?S$/.exec(value ?? "");
  if (!match) throw new Error("Invalid bounded JFR duration");
  return (
    BigInt(match[1]) * 1_000_000_000n + BigInt((match[2] ?? "").padEnd(9, "0"))
  );
}
function timestampNs(value: string) {
  const match =
    /^(.*T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})$/.exec(value);
  if (!match) throw new Error("Invalid JFR timestamp");
  const second = Date.parse(match[1] + match[3]);
  if (!Number.isFinite(second)) throw new Error("Invalid JFR timestamp");
  return BigInt(second) * nsPerMs + BigInt((match[2] ?? "").padEnd(9, "0"));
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

interface Interval {
  start: bigint;
  end: bigint;
  thread: number;
}
const duration = (interval: Interval) => interval.end - interval.start;
const ms = (ns: bigint) => Number(ns) / Number(nsPerMs);
function byStart(a: Interval, b: Interval) {
  return a.start < b.start ? -1 : a.start > b.start ? 1 : 0;
}

export function analyse(
  json: unknown,
  expected: number,
  elapsedMs: number,
  window: Window,
) {
  const events = (json as { recording: { events: Event[] } })?.recording
    ?.events;
  if (!Array.isArray(events)) throw new Error("Missing JFR events");
  if (
    !Number.isSafeInteger(expected) ||
    expected < 1 ||
    !Number.isFinite(elapsedMs) ||
    elapsedMs <= 0
  ) {
    throw new Error("Invalid measured batch");
  }
  const { startEpochMs, endEpochMs, guardStartEpochMs, guardEndEpochMs } =
    window;
  if (
    ![startEpochMs, endEpochMs, guardStartEpochMs, guardEndEpochMs].every(
      Number.isSafeInteger,
    ) ||
    endEpochMs < startEpochMs ||
    startEpochMs - guardStartEpochMs < 95 ||
    guardEndEpochMs - endEpochMs < 95 ||
    Math.abs(endEpochMs - startEpochMs - elapsedMs) > 5
  ) {
    throw new Error(
      "Clock drift or missing measurement guards prevents JFR attribution",
    );
  }
  // Date.now has 1 ms resolution. The adjacent 100 ms quiet periods keep
  // unrelated calls out of this quantisation margin.
  const start = BigInt(startEpochMs) * nsPerMs;
  const end = BigInt(endEpochMs + 1) * nsPerMs;
  const beforeGuard = BigInt(guardStartEpochMs + 1) * nsPerMs;
  const afterGuard = BigInt(guardEndEpochMs) * nsPerMs;
  const intervals: Record<Method, Interval[]> = {
    apply: [],
    install: [],
    evaluate: [],
  };
  const excludedCalls = { apply: 0, install: 0, evaluate: 0 };
  let excludedSamples = 0;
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
    const at = timestampNs(values.startTime);
    if (type === "jdk.ExecutionSample") {
      if (at < start || at >= end) {
        excludedSamples++;
        continue;
      }
      const names =
        values.stackTrace?.frames.map(
          (f) => `${f.method.type.name}.${f.method.name}`,
        ) ?? [];
      samples[sampleBucket(names)]++;
      continue;
    }
    if (type !== "jdk.MethodTrace") throw new Error("Unexpected JFR event");
    const method = tracedMethod(values.method);
    if (method === "wrapper") continue;
    const finish = at + durationNs(values.duration);
    if (finish <= beforeGuard || at >= afterGuard) {
      excludedCalls[method]++;
      continue;
    }
    if (at < start || finish > end || at === finish)
      throw new Error("Partial or ambiguous measured method interval");
    const thread = values.eventThread?.javaThreadId;
    if (thread === undefined || !Number.isSafeInteger(thread) || thread <= 0)
      throw new Error("Missing Java thread identity");
    intervals[method].push({ start: at, end: finish, thread });
  }
  for (const [method, calls] of Object.entries(intervals)) {
    if (calls.length !== expected)
      throw new Error(
        `Cohort mismatch for ${method}: ${calls.length}/${expected}`,
      );
    calls.sort(byStart);
  }
  let applyNs = 0n,
    installNs = 0n,
    evaluateNs = 0n,
    broadNs = 0n;
  for (const [i, outer] of intervals.apply.entries()) {
    // Private apply runs inside the coordinator monitor. Globally disjoint
    // parents and exactly one child of each kind make this association unique.
    if (i && intervals.apply[i - 1].end > outer.start)
      throw new Error("Overlapping serial apply intervals");
    const evaluation = intervals.evaluate[i],
      install = intervals.install[i];
    if (
      evaluation.thread !== outer.thread ||
      install.thread !== outer.thread ||
      evaluation.start < outer.start ||
      evaluation.end > install.start ||
      install.end > outer.end
    ) {
      throw new Error("Unmatched or overlapping same-thread child intervals");
    }
    applyNs += duration(outer);
    evaluateNs += duration(evaluation);
    installNs += duration(install);
    broadNs += duration(outer) - duration(install);
  }
  if (ms(applyNs) > elapsedMs)
    throw new Error("Serial apply time exceeds measured batch");
  return {
    callsPerMethod: expected,
    applyMs: ms(applyNs),
    evaluationMs: ms(evaluateNs),
    installMs: ms(installNs),
    applyExcludingInstallMs: ms(broadNs),
    evaluationOnlyFourWorkerReduction: (0.75 * ms(evaluateNs)) / elapsedMs,
    idealFractionIfAllPreinstallTimeRemoved: ms(broadNs) / elapsedMs,
    excludedCalls,
    samples,
    excludedSamples,
    limitation:
      "Both scenarios use the profiled batch denominator. Pre-install time includes shared work; neither scenario establishes an achievable end-to-end reduction.",
  };
}
