# Live browser views · 23 December 2026

Keep the [experimental viewer](../../clients/browser/README.md) for pages
with a fixed set of subscriptions. Order and Sports no longer implement their
own recovery loops. Both met their existing startup expectations. Keep Fleet's
command-driven client for scenarios that explicitly connect, subscribe and
disconnect on cue.

## What the checks prove

Playwright 1.64.1 ran Chromium 156.0.8078.4, Firefox 157.0 and WebKit 27.2
headlessly on macOS arm64 with Node 26.14.0 and a prepared ZooGlass 0.1.4 JAR.
Each engine exercised these cases.

- The [plain order page](../../workbench/test/browser/browser-viewer.test.ts)
  loaded native modules from the service, received a real order, reconnected
  and cleared its details on navigation. Going back restored live data. The
  test also dispatches duplicate page events to check for extra sockets.
- The [protected page](../../workbench/test/browser/browser-viewer-protected.test.ts)
  cleared visible and hidden data after TLS interruption and denial. A queued
  paint could not restore it. A fresh session received the new value.
- The [Fleet fixture](../../workbench/test/browser/support/fleet-viewer.html)
  feeds the actual model and Leaflet map. A [scripted socket](../../workbench/test/browser/browser-viewer-fleet.test.ts)
  holds back individual baselines. An empty replacement removes the first
  car while its saved route and the other marker remain. The route then clears
  independently. The first car can move again before the second recovers.
  Separate [map](../../workbench/test/browser/fleet-map.test.ts) and
  [recovery](../../workbench/test/browser/fleet-recovery.test.ts) tests run
  the unchanged command harness against the service in Chromium.
- [Order](../../workbench/test/browser/order-browser.test.ts) and
  [Sports](../../workbench/test/browser/sports-browser.test.ts) reached live
  state, rendered responsive layouts and handled keyboard selection. The
  detailed scenario assertions still run in Chromium.

The [minimum browser targets](../../clients/browser/README.md#browser-support)
follow the demos. This sample does not certify older binaries, branded browsers
or physical phones. WebKit alone cannot verify Safari. Navigation can reload
the document or reuse it. Cache residency, OS suspension and background timer
behaviour remain unqualified. Protected visibility changes were scripted.

## Time to a complete group

Each cell shows median milliseconds **before → after** adoption. Each median
covers five fresh browser contexts against a running local demo. The clock
starts at navigation and stops when the page first reports “Receiving live
snapshots” after all 12 Order or 9 Sports baselines. It excludes JVM startup.
The second condition adds 50 ms to each outgoing subscribe call, leaving
other traffic alone. This isolates the serial cost without simulating a WAN.

| Engine | Order | Order + delay | Sports | Sports + delay |
| --- | ---: | ---: | ---: | ---: |
| Chromium | 55 → 56 | 689 → 689 | 37 → 71 | 521 → 538 |
| Firefox | 61 → 67 | 718 → 740 | 61 → 67 | 536 → 532 |
| WebKit | 60 → 60 | 679 → 679 | 61 → 62 | 527 → 526 |

All 120 loads finished within 750 ms. The biggest local median increase was
34 ms for Sports in Chromium. Five samples cannot establish a performance
trend. Both implementations subscribe serially. The new one waits for the
snapshot as well as the acknowledgement. A slow first snapshot can delay
every later pair. Keep serial startup for these screens and measure again
with real network latency before adopting larger groups.

## What application developers still write

The [design](../design/integrations/browser-viewer.md) removes socket timers,
protocol decoding and pending-pair bookkeeping from both screens. The two
110-line connection loops became one [page binding](../../demos/shared/viewer.ts)
(188 lines) and [numeric adapter](../../demos/shared/presentation.ts) (50 lines).
Including the app and model edits, demo TypeScript shrank by just five lines
(289 added, 294 removed). This excludes the library itself and Workbench,
whose demo hosts gained 78 net lines for assets and planned restart handling.

Applications still decide when to suspend, how to label saved values and
which numbers can lose precision. Fleet checks integer sequences and uses
approximate coordinates. Order retains an independent first-snapshot record
for its restart assertion. Ordinary consumers can read the current entry
directly. The viewer imports no demo or Workbench code at runtime.

## Repeat the checks

From Workbench with dependencies installed, the Node client built, all three
Playwright engines installed and a prepared service JAR in place, run

```sh
npm run build:browser
node --import tsx --test --test-concurrency=2 test/browser/browser-viewer*.test.ts test/browser/order-browser.test.ts test/browser/sports-browser.test.ts test/browser/fleet-map.test.ts test/browser/fleet-recovery.test.ts
node --import tsx scripts/viewer-startup.ts
```

For the comparison, run the same [measurement script](../../workbench/scripts/viewer-startup.ts)
in separate checkouts of `a1ce164` and `76d009b`, copying it into each
checkout's Workbench scripts directory. Build each checkout's browser assets
and use the same service JAR. The script prints samples and medians. CI checks
behaviour without imposing machine-specific timing thresholds.
