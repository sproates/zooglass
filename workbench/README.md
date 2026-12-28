# Workbench Scenario Simulator

**Workbench Scenario Simulator**, or **Workbench** for short, exercises how
ZooGlass and its clients behave as events arrive, views change and connections
come and go. A scenario describes the inputs, client actions and expected views
in one place. Workbench runs those actions against the real service and checks
what happened.

That makes it useful for exploring an idea as well as catching a regression.
For example, a scenario can send a newer vehicle position before an older one,
check both the latest position and received history, then disconnect a viewer
while the source continues. The service's response is the evidence; the scenario's
expected values are only used to check it.

Today Workbench supports connected CLI runs with Node WebSocket clients and a
vehicle browser demo with interactive controls and real data-route interruption. See
[browser verification environment](#browser-verification-environment) for that separate view, and
[what ZooGlass is trying to build](../docs/what-is-zooglass.md) for the wider
product explanation.

## Watch Sports matches

Run `npm run demo -- live-sports --continuous` after explicit service preparation.
Open the printed URL to watch three matches, supplied scores, independent markets
and corrected/first-reported policies. The [Sports guide](../demos/live-sports/README.md)
covers labels, reconnect and browser support. Its [source guide](docs/sports-sources.md)
also provides source-only commands and state-bound evidence. Use
`npm run demo -- live-sports --interactive` for 21 checked scenes, shared
Step/Play/Pause/Reset controls and a fresh-store Reset at the same URL. Results
remain visible at completion; a failed scene can be reset. Terminal `help` lists
commands and `quit` closes the run. The [final acceptance record](../docs/verification/2026-11-13-sports-acceptance.md)
links three-cycle viewer recovery, retained-state soak and clean-command evidence.

## Watch orders or step through a walkthrough

Run `npm run demo -- order-tracker --continuous` after explicit service preparation.
Add `--bind=<private IPv4>` for LAN access. The printed URL shows the accepted board
and tracking layouts backed by five real simulated sources and ZooGlass snapshots.
See the [Order guide](../demos/order-tracker/README.md) for status labels, recovery,
browser requirements and limits. Use `npm run demo -- order-tracker --interactive`
for 18 checked checkpoints with Step/Play/Pause/Reset in the page and terminal.
The final checkpoint restarts the service against the retained store and checks a
real viewer baseline, duplicate retry and next identity. Keep a page visible.
Reset keeps the URL but replaces the service/store; Quit cleans up the session.
The [Order acceptance record](../docs/verification/2026-11-12-order-acceptance.md)
links the final cycle/bounds checks, clean setup and configuration-extension fixture.

## Watch six cars driving around Gibraltar

Run `npm run demo -- vehicle-tracker --continuous --bind=<private IPv4>` after the one-time service
preparation below. Open the printed URL: six cars move continuously, with automatic
late, lost and duplicate reports, source reconnects and reporting silence. There
are no playback controls or pairing steps. [Run the continuous demo](docs/continuous-driving.md).
The interactive fixtures below remain verification tools.

Fleet modes share one entry point. The [operator walkthrough](docs/fleet-operator.md) explains the two freshness limits.

| Mode                          | On this computer                                | On the private network      |
| ----------------------------- | ----------------------------------------------- | --------------------------- |
| Continuous six-car map        | `npm run demo -- vehicle-tracker --continuous`  | Add `--bind=<private IPv4>` |
| Operator six-car map          | `npm run demo -- vehicle-tracker --operator`    | Local only                  |
| Interactive three-car fixture | `npm run demo -- vehicle-tracker --interactive` | Add `--bind=<private IPv4>` |

The continuous mode prints an ordinary viewer URL. Interactive mode opens a
browser locally, or prints a pairing link when `--bind` is supplied. Use
`npm run demo -- vehicle-tracker --help` for help. Existing `npm run demo:drive`
and `--fleet` commands remain aliases; the single-vehicle verification variants
are unchanged.

## Find your way around the source

The [source map](docs/source-map.md) shows the TypeScript modules as boxes with
labelled dependencies. It explains the CLI entry points, scenario execution and
browser demo composition, including which parts are shared and which belong to
the vehicle demo. Start there when reading `src/`. The source folders group CLI entry points, scenario definitions, execution,
browser infrastructure, playback controls and service lifecycle. Concrete demo
composition lives under `src/demos/vehicle/` and `src/demos/orders/`.
The [order source foundation](docs/order-sources.md) provides independent service
verification of mapped order, payment, inventory and courier contributions,
with publication gates, source priority, progress and freshness policies. Its
continuous and interactive browser commands are available, including durable
service recovery. The [protected Order acceptance](../demos/order-tracker/README.md#protected-access-acceptance)
checks scoped subscriptions, revocation and clearing separately.

## Controlled timeline execution

The separate [bounded document executor](docs/timeline-execution.md) runs real
ZooGlass memory-runtime turns under virtual time, with receipt loss, retries and
fixed link latency. It uses the [simulation host](../zooglass/simulation-host/README.md)
rather than the network service used by connected scenarios and demos.
The explicit v2 [memory sequence profile](docs/timeline-fleet-profile.md) adds
bounded latest-by-sequence and history views. The
[fleet timeline fixture](docs/timeline-fleet-scenario.md) adds independent expected
receipts, frames and installed snapshots. A [20-run qualification](docs/timeline-fleet-qualification.md)
verifies repeatability, detects a deliberately wrong strategy and compares the
same bounded configuration through ordinary service sockets and HTTP.

From this directory, explicitly prepare the host and then execute a document:

```sh
npm run prepare:timeline
npm run timeline:execute -- scenarios/simulation/warehouse-retry.json /tmp/warehouse-run.json
npm run test:timeline
```

Preparation installs the production runtime classifier, packages
`../zooglass/simulation-host/target/zooglass-simulation.jar` and verifies its
embedded dependency. Execution and tests consume prepared artifacts only.
Restart, SQLite and protected serving are not admitted by this timeline profile.

## Run a scenario

Use Node 26 and install dependencies with `npm ci`, then run `npm run prepare:client`.
Core and full test suites also require `npm run prepare:outbox`.
The core/full test suite also needs `npm run prepare:java-client` for its standalone Java publication probes.
Connected runs and the full test suite need JDK 25. Run `npm run prepare:service` once before connected
runs, demos or service tests, and again after changing Java sources, resources or
dependencies. This explicit Maven build creates `../zooglass/target/zooglass.jar`.
Preparation may download dependencies; session startup runs `java -jar` and never
builds. Stop active sessions before rebuilding the shared artifact.
Run the commands below from `workbench`.

| Command                                                 | What it does                                                                                                  |
| ------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| `npm run simulate -- scenarios/live-match.json`         | Validates the fixture and prints its ordered trace. It doesn't start ZooGlass or verify view results.         |
| `npm run integrate -- scenarios/live-match.json`        | Starts ZooGlass, executes the scenario through real connections and checks the expected views.                |
| `npm run integrate -- --fast scenarios/live-match.json` | Executes the same actions and checks without the scheduled timeline delays.                                   |
| `npm run test:core`                                     | Runs scenario, service, protocol and controller checks without building the vehicle UI or launching browsers. |
| `npm run test:demo-unit`                                | Builds the vehicle client and runs the isolated demo/client checks, without launching browsers.               |
| `npm test`                                              | Runs the Workbench tests, including the scenario fixtures through a real ZooGlass process.                    |

From this directory, run the example with:

```sh
npm ci
npm run prepare:client
npm run simulate -- scenarios/live-match.json
```

To prepare ZooGlass and play a scenario against it, run:

```sh
npm run prepare:service
npm run integrate -- scenarios/live-match.json
```

This launches the prebuilt ZooGlass JAR, waits for its health check, opens a
WebSocket connection for each event source and scenario client, and sends each
event at its scheduled simulation time. Client state changes open or close
their WebSocket connections. The scenario's view definitions are loaded by
ZooGlass at startup, and each `view-check` queries the HTTP view endpoint and
compares its data with the expected JSON. Workbench stops the local
ZooGlass process when the scenario finishes.

Pass several scenario paths to play them in order against one ZooGlass process:

```sh
npm run integrate -- scenarios/live-match.json scenarios/correction.json
```

Add `--fast` to preserve the timeline order but skip its real-time waits. The
functional test suite uses this mode; regular `integrate` runs keep the timed
playback for demonstrations.

The runner gives each scenario its own source and view IDs so its events don't
affect another scenario's views. The functional test suite uses this batch mode
to avoid starting ZooGlass separately for every scenario.

## What a connected run owns

![Current CLI execution: Workbench controls source connections and Node clients alongside a real ZooGlass service. Events flow up from sources to ZooGlass and view snapshots reach the subscribed clients. HTTP and WebSocket checks observe separate boundaries.](../docs/diagrams/workbench-cli.svg)

The source and viewer sockets are separate. Disconnecting a viewer doesn't
stop a source from sending events. Node clients use the same live-view protocol
that an application would use, but they don't provide evidence about a browser
or its rendered UI.

Workbench owns the local ZooGlass process, temporary view configuration,
connections and the ordered execution loop. A connected batch runs as follows:

1. Load and validate all fixtures, namespace their sources and views, then start
   one service with the combined startup definitions.
2. Wait for service health, open the scenario's source sockets, and execute its
   initial client states and timeline entries in order.
3. Await each action's completion condition before starting the next. Close that
   scenario's connections before moving to the next fixture in the batch.
4. On completion, failure or interruption, clean up the owned sessions and
   service. A failed check or execution error makes the CLI exit unsuccessfully.

The trace shows the action being attempted. A source send is not proof that
ZooGlass has processed it, and a server-side check is not proof that a client
has received it. The checks below deliberately cover those separate observations.

## Describing actions and expectations

Each scenario has a name, a list of event sources, a list of clients, view
definitions, and a timeline. View definitions map event source and type pairs
to fields in a view. A field can be updated by more than one event type, and it
can also set an ordering strategy using the envelope publication sequence:
`latestBySequence` keeps the event with the highest sequence, while
`historyBySequence` keeps accepted events in sequence order. These settings
work for startup views and runtime `view-definition` entries. The
`vehicle-event-ordering.json` scenario sends a newer vehicle position before
older ones, then checks both views, conflicting identities, payload independence, and a
client reconnect.

Each `source-event` declares `epoch: "run"` and a positive safe-integer
`publicationSequence`, scoped to its source and entity. Retries preserve both
identity and payload. Ordering declarations use `sequenceField: "publicationSequence"`;
application fields inside `payload` do not control ordering. Workbench translates
these declarations into the service configuration and sends explicit envelopes.
To exercise a rejection, set `expectedRejection` on the source event to its exact
reason, for example `identityConflict`. Each step checks the receipt before
continuing. An exact retry can return `duplicate`.
A known but empty view is checked with `expected: {}`; `null` asserts an unknown
view (HTTP 404). Reconciliation remains entirely in ZooGlass.

### Actions and their completion conditions

| Timeline entry        | What Workbench waits for                                                                                                                                                              |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `source-event`        | The service acknowledges the publication. A rejection must match the entry’s explicit `expectedRejection` reason.                                                                     |
| `client-state`        | `connecting` or `connected` ensures a connection is open; `disconnecting` or `disconnected` closes it. These are requested actions, not measurements of a connection's current state. |
| `client-subscription` | The matching subscribe or unsubscribe acknowledgement for the view and entity.                                                                                                        |
| `view-definition`     | ZooGlass accepts a new runtime view definition. It starts without replaying earlier events.                                                                                           |
| `view-check`          | The HTTP view matches the expected data, or returns 404 when the expectation is `null`.                                                                                               |
| `client-view-check`   | That client's received-message queue contains a matching view update for the view, entity and expected data.                                                                          |

Each declared client's `initialState` also becomes an action at the start of the
trace. Connection and subscription are separate steps: a reconnected client
must subscribe again before it can receive a current snapshot.

The existing client view check can match an earlier queued update. It does not
prove that the matching update was the first snapshot after a subscription, nor
that a browser rendered it. The vehicle demo adds an independent rendered
observer after receipt checkpoints; the generic Node client check retains its
existing meaning. The vehicle fault adapter separately checks each first
recovery snapshot; the explicit reconnect regression test captures first frames
on the replacement socket. These do not change the generic check contract.

### Timeline order and real time

The accepted [deterministic timeline design](../docs/design/deterministic-timeline.md)
defines a separate execution mode with virtual time, controlled production-runtime
turns and replayable faults. The [bounded timeline guide](docs/timeline-guide.md)
describes the implemented profiles, setup and strict replay/compare commands.
They coexist with the three live demos; these ordinary commands retain the
real-time behaviour described below. The combined integration is delivered in
[PR #172](https://github.com/sproates/zooglass/pull/172).

`simulationTime` is an elapsed time in milliseconds. Entries run in ascending
time order, preserving declaration order for ties. Initial client states are
placed before timeline entries at time zero. This field schedules the scenario;
it doesn't define domain event time or ZooGlass's ordering guarantees.

In ordinary connected playback, Workbench waits until an entry's scheduled time
relative to the start of that scenario's playback. If an earlier action takes
longer, an overdue entry starts once the previous action finishes. `--fast`
removes scheduled delays but still awaits acknowledgements and checks. Neither
mode makes service processing or network timing deterministic.

### Writing a useful check

Start with an existing [fixture](#scenarios) close to the behaviour you want to
explore. Define the sources, clients and startup views, then interleave actions
with the observations needed to establish their effects. Include subscriptions
before client checks and make expected data specific to the entity and view.

A check of unchanged state can pass before the event under investigation is
processed. For late position 41, first check that history contains 41, then
check that the current position remains 42. Duplicate suppression needs similar
care: another matching snapshot alone doesn't prove the duplicate was handled.
Use an observable processing barrier when the scenario requires that evidence.

The journey case in [the browser view tests](test/browser/vehicle.test.ts)
waits for the received and rendered history containing 40, 41 and 42 before
checking that the current sequence, displayed location and both marker
coordinates still represent 42. It also requires that checkpoint to be reached,
so a fixture change cannot silently remove this verification.

The recovery case in [the viewer-control tests](test/browser/viewer-controls.test.ts)
checks exact server history after a separate entity's barrier event has been
processed on the same source connection. It then checks the displayed history
still contains 40, 41 and 42 once each, before disconnecting. This does not
require an unchanged view to emit another message. A
[fixture check](test/scenarios/vehicle-browser-recovery.test.ts) protects the
duplicate payload, shared source and ordering of the barrier and history checks.

The same recovery test checks both server views contain position 43 while the
viewer is disconnected. On reconnect it captures the first `view-update` frame
for each view on the new data socket, then checks its complete contents. The
capture selects by view identity, never by matching expected data, so a stale
initial snapshot cannot be skipped in favour of a later correct update. The
two views may arrive in either order; no atomic snapshot across views is claimed.

Checks have finite waits and fail if their condition isn't observed. A passing
scenario supports its stated expectations and conditions; it doesn't establish
unmeasured performance, general completeness or every possible failure outcome.

## Scenarios

ZooGlass has unit and functional tests for its components and core running
behaviour. Most scenario testing belongs here in the Workbench: these functional
scenarios drive event and client behaviour through ZooGlass and check its view
responses. External-system tests, such as checking a Kafka adapter, are a
separate kind of integration test.

### Business examples

These scenarios show three distinct applications that could use ZooGlass:

- `sports-betting-live-market.json` combines score updates from a match feed
  with bookmaker odds and sends the changing market view to a client.
- `order-fulfilment-live-order.json` combines order, payment, and inventory
  updates for an order dashboard, including a late inventory update.
- `vehicle-tracking-live-ride.json` sends vehicle locations to a rider app,
  including disconnecting, missing updates, reconnecting, and receiving the
  latest snapshot.

They exercise live data flows and view delivery; they don't implement the
business rules of a sportsbook, order system, or ride service.

### Fleet contracts

`vehicle-fleet-contracts.json` extends the vehicle example to three known entities
and independent location/status sources. It checks six subscriptions, late
updates and duplicate handling through real service and Node-client connections.
See the [fleet contract guide](docs/fleet-contracts.md) for the manifest, view
definitions and source-specific processing barriers. Run the browser presentation
with `npm run demo -- vehicle-tracker --interactive`: choose a vehicle to inspect its
received history while all vehicles keep updating. The [Gibraltar map guide](../demos/vehicle-tracker/docs/fleet-map.md)
explains the locally bundled map library, configurable tile background, synthetic
coordinates and local-only automated tests. Fit/follow, keyboard/touch navigation
and tile-failure recovery are demo behaviour; map availability does not determine
ZooGlass connectivity or browser registration.

### Focused scenarios

- `live-match.json` checks a match view assembled from score and odds updates
  arriving from separate feeds.
- `late-update.json` shows an older order and inventory update arriving after
  newer order activity, then checks the view before and after the inventory
  event. The `sourceTimestamp` values are example payload data;
  `simulationTime` still says when each event appears in the replay.
- `correction.json` checks a score feed replacing an earlier result with a
  correction.
- `disconnect-catch-up.json` shows location updates arriving while a viewer is
  disconnected, then the viewer reconnecting, and checks the latest location
  view.
- `bursty-updates.json` checks the view after several odds changes arrive close
  together.
- `runtime-view-definition.json` creates two views at different points in the
  event timeline. Both match the same events, but each starts with no data and
  only reflects events received after it was created.
- `live-view-updates.json` subscribes a connected client to a view, sends events
  through ZooGlass, and checks the updates received over WebSocket.
- `client-reconnect-snapshot.json` disconnects a subscribed client while two
  updates arrive, then reconnects and checks that a new subscription receives
  the latest snapshot.
- `vehicle-browser-journey.json` sends twenty positions, 40–59, along a route
  with turns. Position 41 alone is delayed until after 42; later positions arrive
  in order. HTTP and browser checks verify received history and latest position.
- `vehicle-browser-recovery.json` adds late 41, an identical duplicate, and 43
  while the viewer is deliberately disconnected. A separate entity on the same
  source connection supplies a processing barrier before the unchanged-state
  checks. Both server views must contain 43 before reconnect; the initial
  subscription snapshots are checked without sending another vehicle event.
  Run it with `npm run integrate -- --fast scenarios/vehicle-browser-recovery.json`
  using the Node client. The Chromium suite also runs its receipt checks through
  the real browser. Select it in the interactive demo with `npm run demo -- vehicle-tracker --recovery`.
  This is deliberate disconnection, not an unexpected network failure.
- `vehicle-browser-basic.json` is the finite first slice for the browser
  demo: connect `rider-app`, subscribe to `live-map` and `trip-history`, then send
  positions 40 and 42 for `car-17`. Each send is followed by HTTP and client
  receipt checks for both views. The CLI uses a real Node WebSocket client;
  the vehicle demo and Chromium suite use the browser executor and an
  independent rendered observer.
- `vehicle-event-ordering.json` sends vehicle positions out of sequence and
  checks a latest-position view and an ordered trip history view.
- `sequence-gap.json` shows a history view before and after a missing vehicle
  position arrives late, alongside a latest-position view that continues to
  show the highest sequence.
- `shared-sequence-across-entities.json` shows why a number skipped by one
  entity may belong to another entity in a shared feed, rather than being a
  missing event.

Run any scenario by passing its path, for example:

```sh
npm run simulate -- scenarios/late-update.json
```

## Ordering and completeness

### Sequence gaps

`sequence-gap.json` explores what happens when a vehicle reports sequence 40,
then 42, and only later sends 41. The example assumes sequence numbers are
contiguous for each vehicle. After 42 arrives, the current history view
immediately shows `[40, 42]`; when 41 arrives, it becomes `[40, 41, 42]`. The
latest-position view stays at 42 throughout. This scenario uses untracked progress, so ZooGlass sorts received history
without claiming completeness. Configured contiguous progress and watermarks can
identify provisional and confirmed gaps; see the
[source-progress guide](../zooglass/docs/source-progress.md).

There are a few general ways a system could handle this:

- **Show received events immediately.** This keeps the view responsive. The
  view should also expose that a sequence is missing so a client does not
  mistake a partial history for a complete one.
- **Wait for missing sequences.** This can keep the visible history contiguous,
  but a missing event that never arrives can hold later events back forever.
  It needs a policy for timeouts, recovery, and how much data to buffer.
- **Wait for a bounded period.** This limits how long the view waits, but needs
  a definition of the period and a rule for events arriving after it expires.
  A time-based policy may also depend on clocks or progress signals from the
  event source.

These choices depend on what a view promises. A live map may prefer the latest
position with little delay; a trip history may care more about completeness.
This scenario documents current behaviour and makes the trade-off concrete. It
does not select or implement a new gap-handling policy. Also, gap detection only
makes sense if the source guarantees that sequence values are contiguous; a
monotonically increasing sequence alone is not enough to prove an event is
missing.

### What a sequence guarantees

Before treating a jump as a gap, define what the number counts and where it is
unique. A source might provide a contiguous sequence per entity, a position in
a shared feed or partition, or only a value that increases when that source
emits an event. Those guarantees are not interchangeable.

For example, a shared feed may assign sequence 40 to car 17, 41 to car 22, and
42 to car 17. Car 17's history then contains 40 and 42, but nothing is missing
from that car's history: 41 belongs to a different entity. The
`shared-sequence-across-entities.json` scenario demonstrates this alongside
`sequence-gap.json`, where 41 really is a delayed event for car 17.

To detect gaps reliably, ZooGlass requires a source contract that says the
sequence is contiguous at the scope of the view, plus a way to know the range
that should exist. Even then, a jump between 40 and 42 only identifies an
interior gap. Knowing that 42 is the final event, or that no more events are
coming, requires a further signal with a documented completeness meaning, such
as a watermark or end-of-stream marker. A heartbeat only helps if it also
communicates a sequence or high-water mark. The runtime supports these contracts explicitly; these ordering scenarios
leave progress untracked. Their ordering strategies only order received events.

For a comparison of possible source progress signals and their trade-offs, see
the [source progress exploration](../zooglass/source-progress-signals.md).

## Browser host preview

The local browser host can launch an owned Chromium session and register its
vehicle page over a separate control connection and step through the twenty-position journey:

```sh
npm ci
npm run prepare:client
npm run prepare:service
npx playwright install chromium
npm run demo -- vehicle-tracker
```

Use `npx playwright install --with-deps chromium` on a Linux machine that also
needs browser system packages. Playwright is pinned in the package manifest;
install its matching Chromium after changing that dependency. Java 25 and
Node 26 remain prerequisites. Add `--headless` to the demo command for an
invisible browser session. Ctrl+C stops the owned browser, host and ZooGlass.
Closing the owned page fails the run and closes its browser host. Type `reset`
in the terminal to replace it, or `quit` to close all owned resources. Failed
interactive runs remain stopped until reset or exit. Control loss is a failure,
not a recovery instruction.

The command compiles the TypeScript vehicle app and runs the 40–59 journey
fixture (or the short 40/42 fixture with `--basic`) through the shared scenario session and browser executor. It waits for
actual socket and subscription acknowledgements, then checks service state and
browser receipts. The [vehicle display](../demos/vehicle-tracker/README.md) renders
latest position, a schematic route and received history from those snapshots.
Step sends one position and awaits its following service, receipt and rendered
checks. The same observer runs in automatic mode. It reads DOM/SVG output
without supplying expected data to the page; a mismatch fails the step within
five seconds. Reset cancels a pending rendered wait.
Reset cancels the old run and waits for its browser, sockets and ZooGlass to
close before creating an empty replacement with a new run identity. It replaces
the window. Overlapping step/reset requests are rejected, and failed cleanup
prevents a replacement from starting. Terminal `step`, `play`, `pause`, `disconnect`, `reconnect`, `reset` and `quit` provide
the same lifecycle controls if the page is unavailable.

Manual Disconnect viewer and Reconnect viewer commands are allowed while paused
and idle. They use the same executor as scenario commands and leave the source
connection running. They record an intervention and mark the run exploratory
until Reset. Server checks continue; fixture client/DOM checks are skipped and
counted visibly. Exploratory completion is never reported as a scripted pass.
See the [viewer walkthrough](../demos/vehicle-tracker/README.md#viewer-controls-and-recovery-fixture).

`--recovery` selects the late/duplicate/disconnected-viewer fixture. Connection
changes form their own checkpoints after startup; Step stops at disconnect,
source delivery while disconnected, and reconnect. It cannot be combined with
`--basic` or `--auto`. The basic and journey defaults are unchanged.

Use `--auto` for the previous timed, single-run demonstration without interactive
controls. Its headed failures retain the page for inspection; headless failures
clean up immediately. Interactive Play uses the same cursor and checks as Step.
Pause freezes the remaining delay and lets the active checkpoint finish. Resume
uses that remaining delay, without catching up for time spent paused. Each gap
starts after the preceding checkpoint completes; slow checks extend the run.
Step is available only while paused and idle. Reset and exit cancel playback.

Both services bind to loopback. The host serves only its explicitly listed app and bridge assets,
validates HTTP Host and WebSocket Origin, accepts one registered `rider-app`
for its run, and provides a token-scoped `/views/live` proxy route. The bootstrap
registration token is passed in the owned page's URL fragment and then removed.
Opening the printed URL independently does not attach another client. The
proxy uses ZooGlass's own origin upstream, leaving service origin checks intact.
This is a local demo boundary, not production authorisation.

`npm run test:browser` runs the separate Chromium transport checks against real
ZooGlass: registration, subscription and snapshot delivery, independent control
and data connections, page-exit cleanup, a fresh run and cancelled startup.
It requires the Chromium installation above. The standard `npm test` also
checks rejected origins, invalid registrations, duplicate clients and timeout
cleanup. The browser suite checks both rendered views for both fixtures,
full-snapshot replacement on resubscription and a narrow layout. Controlled
protocol peers additionally check waiting, explicit empty snapshots, retained
values and visible failures. Both suites
run in Workbench CI. The [first walkthrough](../demos/vehicle-tracker/README.md#first-walkthrough)
covers installation, keyboard controls, reset and narrow-screen use. Final acceptance
of the complete recovery demo remains outstanding.

### Data connection fault gate

The host exposes `controlDataConnection({ runId, clientId, action })`, where
`action` is `break` or `restore`. Breaking first blocks new data upgrades with
HTTP 503, then abruptly terminates active routes and pending upstream handshakes.
The promise settles after the local transports close. Retired routes cannot
forward queued callbacks, and restoration creates no connection or replay: the
client must connect again. Overlapping fault operations, stale identities and
commands against a closed host are rejected.

The gate affects only the data proxy. Asset serving, the control channel and
independent source connections remain available. Scenario fault entries use this
gate through an injected execution callback. The vehicle client supports an
explicitly armed recovery interval; unarmed unexpected loss still fails the run.
Socket-level [fault tests](test/browser-data-fault.test.ts) cover abrupt closure,
refused upgrades, control/source continuity, restoration and pending handshakes.

### Bounded automatic recovery

Before an expected interruption, the vehicle bootstrap accepts an
`expect-data-fault` run-state message and calls `client.expectRecovery()`.
A `recovery-armed` observation confirms the interval is active. The default
30-second deadline starts at activation, includes the outage, and is independent
of scenario pause. Shorter deadlines are available for focused checks.

On unexpected data loss within that interval, the client retains desired
subscriptions and labels displayed data as interrupted/reconnecting. One attempt
runs at a time after delays of 250 ms, 500 ms, 1 s, then 2 s capped. Each open
attempt has a 10-second timeout. A new socket gets a new observation generation,
including attempts that fail before opening. The client resubscribes and requires
acknowledgements and a first snapshot for every desired subscription before
reporting `recovered`. Workbench must still verify the contents independently.

Explicit disconnect, page shutdown and run failure cancel retries and pending
attempts. Protocol or rendering errors remain fatal; recovery does not hide them.
The activity trace records interruption, attempts, failures and recovery.
[Browser recovery tests](test/browser/automatic-recovery.test.ts) exercise the
real proxy gate against a controlled peer. The [connection-loss tests](test/browser/connection-loss.test.ts)
exercise real ZooGlass, source continuity, first recovery snapshots, reset during
an outage and deadline expiry while playback is paused.

### Run the connection-loss scenario

```sh
npm run demo -- vehicle-tracker --fault
```

The browser-only [fixture](scenarios/browser/vehicle-connection-loss.json) has eight
checkpoints. It sends 40, 42, late 41 and duplicate 41, then interrupts the data
route. The break checkpoint waits for an actual refused retry. Position 43 reaches
both server views while the browser retains 42. Restore opens the route and waits
for the application's own retry and resubscription. Workbench checks that the
first snapshot for each view contains 43; a later correct update cannot hide a
stale first snapshot. Independent rendered checks complete the run.

A `data-connection-fault` timeline entry names `clientId`, `simulationTime` and
`action` (`break` or `restore`). An optional `timeoutMs` on `break` sets the
recovery deadline from 1 to 30,000 ms. Both actions start separate checkpoints.
The Node integration CLI rejects these fixtures before starting ZooGlass. The
shared session requires an injected fault handler; vehicle composition supplies
it without introducing a demo dependency into the executor.

`--fault` cannot be combined with `--basic`, `--recovery` or `--auto`. The page's
**Interrupt data** and **Restore data** buttons, or terminal `interrupt` and
`restore`, use the same gate. Manual actions mark the run exploratory and leave
the scenario cursor unchanged. Reset restores a fresh service and browser.
The recovery deadline continues while playback is paused; stepping through an
outage must therefore finish within that interval.

## Browser verification environment

The maintained [architecture diagram guide](../docs/diagrams/README.md)
explains this stack, its connections and the distinction from production.

![Browser verification: Workbench launches and observes a real browser, commands its actual connection controller and interrupts the data path through a test proxy.](../docs/diagrams/zooglass-workbench.svg)

This shows the browser environment alongside the CLI execution path. Workbench
owns the scenario while a real browser performs its client actions. Playwright
launches the browser and independently checks the rendered result. A separate
control connection keeps orchestration available while the blue fault proxy
interrupts the application's data path.

The aim is one scenario workflow for interactive exploration and automated
verification, with source sends, service state, client receipts and rendered
results distinguishable in the evidence. Expected data must never be used to
populate the app. Specialist tools can provide individual capabilities beneath
Workbench without introducing a competing timeline or outcome.

The shared session and client-executor boundary already provide a starting
point. Owned browser launch, registration and the data proxy now exist.
The bridge now executes browser actions and reports actual receipts, and the
display has rendered checks within interactive and automatic action completion,
plus serialised Step/Play/Pause/Reset controls. The data-route gate and opt-in
automatic recovery are implemented for the vehicle demo. Their detailed contracts are in the
[browser orchestration design](../docs/plans/browser-orchestration.md).

## Reusing a connected session

`startZooGlassSession({ views, signal })` owns one local service, its readiness
check and temporary view configuration. It returns `baseUrl`, a lifetime
`signal` and an asynchronous, idempotent `close()`. The service binds to
loopback; its directory is resolved relative to the module, independently of
the caller's working directory. Startup failure cleans up before rejecting.

`openScenarioSession(scenario, baseUrl, { signal })` owns source sockets and
client executors. Call `execute(entry)` for each entry from `playScenario`.
Execution waits for the action's existing completion condition, but does not
apply `simulationTime` delays. The caller owns scheduling. Concurrent actions
are rejected. Closing cancels the active action, waits for it to settle, then
closes all connections and executors. Always close the scenario session before
the service in `finally` blocks, including after an action fails.

The optional `createClientExecutor(client, liveUrl)` factory binds each declared
client to an executor with `execute(entry, signal)` and `close()` methods. The
session owns every returned executor. Each must honour cancellation and finish
its cleanup before `close()` resolves. The default uses Node WebSockets; a
browser executor can implement the same boundary. Source events, runtime view
definitions and HTTP checks continue through the shared session.

The CLI retains timed and `--fast` playback and batch namespacing. Interrupting
it cancels pending waits and closes its sessions. WebSocket close waits are
bounded and report failure; service shutdown terminates the owned process tree
and waits for its output streams to close before removing configuration.

## Code style

The project uses the recommended ESLint rules for JavaScript and TypeScript,
with Prettier enforcing formatting. Run the checks with:

```sh
npm run lint
npm run format:check
```

Apply formatting with `npm run format`.

## Test coverage

See the [verification map](../docs/testing.md) for coverage commands, report
boundaries and the remaining behavioural gaps.

### Browser failure and lifecycle evidence

| Behaviour             | Verification                                                                                                                                                                                                                                                                                 |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Delayed view delivery | [Reconnection tests](test/browser/reconnection.test.ts) hold back a snapshot after subscription acknowledgement, verify the receipt check remains pending, then release it and verify completion and rendering. Closing the session cancels the same pending check.                          |
| Connection failures   | [State tests](test/browser/states.test.ts) cover refused connections and unexpected loss with retained data. [Reconnection tests](test/browser/reconnection.test.ts) cover loss during subscription/unsubscription acknowledgement, independent snapshot arrival and stale socket callbacks. |
| Reset during work     | [Lifecycle tests](test/browser/lifecycle.test.ts) cancel pending service checks and playback. [Rendered assertion tests](test/browser/assertions.test.ts) cancel pending rendering checks and verify another run after reset.                                                                |
| Repeated resets       | [Resource reset test](test/resources/reset.test.ts) completes five real-service browser runs, alternates mouse/keyboard reset and checks old pages, browser processes, hosts and service ports are closed before using fresh state.                                                          |

The browser-host CI job runs both browser coverage and resource tests. Controlled
peers provide deterministic delayed-delivery and failure cases; they do not
simulate slow processing inside ZooGlass. Real-service tests separately verify
receipt, rendering and cleanup. The connection-loss suite additionally verifies
bounded automatic recovery through the real proxy gate and ZooGlass service.

### Platform verification

The interactive launcher uses Chromium. CI also runs bounded lifecycle workloads
on native macOS and Windows, and a focused recovery fixture through Playwright
Chromium, Firefox and WebKit on Ubuntu. These probes do not make every OS/browser
combination a supported demo target. See the [verification guide](../docs/testing.md#platform-and-browser-scope)
for commands, exact scope, limitations and failure artefacts.

## Scenario parsing code

`src/scenario.ts` remains the entry point for `parseScenario`, `loadScenario`
and the exported scenario types. It validates the top-level declarations and
passes view and timeline rules to cohesive modules:

- `scenario/scenario-model.ts` defines the data model without runtime dependencies.
- `scenario/scenario-view.ts` validates field matchers and ordering for both startup and
  runtime views.
- `scenario/scenario-timeline.ts` validates references and dispatches each entry kind to
  its own parser. Runtime view IDs are collected first, allowing forward
  references; parsing preserves input order and does not schedule actions.
- `scenario/scenario-validation.ts` contains the shared record, string and client-state
  checks.

These modules know nothing about the vehicle UI. Run execution and resource
ownership remain with the existing sessions and controller. Validation order and
error messages are protected by `test/scenario-validation.test.ts`, including
cases with several invalid fields and the distinction between HTTP checks that
allow null and client checks that require an object.

## Run coordination code

The session and controller remain the owners of running work. Stateless helpers
make the protocol operations and step boundaries easier to read without
introducing another lifecycle manager.

| Module                          | Responsibility                                                                                                                                    |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `execution/scenario-session.ts` | Own source sockets and client executors, dispatch one action at a time, cancel active work before disposing resources.                            |
| `execution/view-http.ts`        | Poll HTTP view checks and post runtime view definitions using the session's cancellation signal and the existing timeouts.                        |
| `control/demo-steps.ts`         | Group an ordered trace into setup and steps. Source events and subsequent connection changes begin steps; following checks stay with that action. |
| `control/demo-controller.ts`    | Own the step cursor, active tasks, playback timer, pause/resume, reset and close.                                                                 |

A step's delay is measured from the preceding checkpoint's final entry, preserving
the existing playback behaviour. Pause freezes the remaining delay; Reset and
Close cancel playback and wait for active work before releasing the run. Timer
ownership stays beside those lifecycle decisions. The step planner owns no timer
or resources.

## Browser application composition

The [host and run lifecycle guide](docs/browser-lifetime.md) explains the separate
application host, replaceable run binding and owned-browser launcher. The stable
host supports a run-change/readiness handshake on the same page and control socket.
The default CLI retains its fresh owned page on Reset.
[External fleet mode](docs/external-viewers.md) adds explicit interface binding,
pairing and independent viewers with one designated controller.

`startBrowserHost` and `startBrowserSession` require an `application` containing
`clientId` and an exact-path asset map. Each asset supplies its content type and
bytes. The host serves only those entries; it does not choose a demo, read
vehicle files or provide a default client identity. The supplied page must
implement the Workbench registration and command protocol.

`demos/vehicle/vehicle-browser.ts` supplies the vehicle page, scripts, stylesheet and
`rider-app` identity. Interactive and automatic vehicle demos use
`startVehicleBrowserSession`; the browser-engine probes use the same vehicle
composition. The shared `browser/bridge.js` owns registration, command identity and completion,
and control-connection failure handling. `browser/vehicle-bootstrap.js` binds it
to vehicle buttons and labels. The vehicle binding supplies subscription restrictions and presentation callbacks
to a DOM-free subscription client; socket state does not import the renderer.

Host-only tests supply their own assets without reading a vehicle build.
`test/browser/composition.test.ts` starts a minimal inventory page in a real
browser, registers a different identity and checks receipts through the same
proxy, executor and scenario session. It imports the same control bridge as the vehicle page and supplies a small
data-client fixture. It is not another reusable client implementation or a second demo.

### Shared browser bridge

`startBrowserBridge` reads the registration credentials from the URL fragment,
clears that fragment and registers with the local host. The application supplies
`createClient(dataPath, report, fail)`, returning a client with `execute`, `fail`
and `close` methods. `execute` returns the connection generation after its action
completes. `report` sends observations; `fail` reports a fatal client error.

Optional `onStatus`, `onRunState` and `onControlRejected` callbacks let the
application update its UI. Status values are `unregistered`, `ready`, `failed`,
`closed` and `error`; run state is passed through with the current client. The
returned `requestControl(action)` sends a control request such as Step or Reset.
The vehicle bootstrap supplies these callbacks; the inventory fixture needs none.

The bridge keeps the existing 256-command completion cache, rejects overlapping
actions and mismatched command-ID reuse, and ignores messages for another run or
client. Scenario expectations remain in Workbench. The bridge has no vehicle
imports or DOM selectors, and importing the module does not start a connection.

### Vehicle client binding

`demos/vehicle-tracker/src/subscription-client.ts` owns the data socket, connection
generations, subscription acknowledgements and receipt reporting. Its explicit
`ClientBinding` supplies subscription validation, connection/subscription state
callbacks, snapshot handling and the connection-loss message. It has no DOM
imports or vehicle IDs. The module remains in the existing browser build; this
extraction does not introduce a separately packaged client SDK.

`vehicle-client.ts` binds that protocol to `car-17`, `live-map`, `trip-history`
and the existing view renderer. Snapshot handling still precedes receipt reporting:
a rejected vehicle snapshot fails the run without reporting a successful receipt.
Presentation callbacks are synchronous. A failure while presenting a connected
state or subscription acknowledgement rejects the command and fails the client.
Failure to render the error state must not prevent cleanup or hide the original
failure. Workbench expectations remain outside
the client, and rendered checks remain in the demo-specific observer.

### Vehicle run ownership

`demos/vehicle/vehicle-run.ts` owns the service, browser and scenario for both interactive and
automatic demos. It supplies the vehicle client binding and rendered observer;
core scenario execution does not import either demo path.

`startVehicleRun` acquires the service and browser. `openScenario` then binds the
scenario once, so the automatic caller can retain the page if scenario setup
fails. `closeScenario` cancels pending scenario setup and closes the scenario
without explicitly closing the browser. This preserves inspection of a failed
visible run. `close` attempts scenario, browser and service cleanup in order,
retains all cleanup errors and reuses its completion promise on repeated calls.

The controller still owns interactive replacement and cancellation. The automatic
entry point still owns playback delays, process signal handlers and the decision
to keep a failed page available for inspection. The shared owner adds no generic
resource framework.

## Independent core verification

With Node 26 and JDK 25, run `npm ci`, `npm run prepare:client`,
`npm run prepare:outbox`, `npm run prepare:java-client` and
`npm run prepare:service`, then `npm run test:core`.
The [durable order outbox](../examples/order-outbox/README.md) proof in
`test/order-outbox.test.ts` uses the prepared service JAR and application database binding.
The core suite has
no browser build hook and needs no installed browser engines. It includes real
ZooGlass scenarios, protocol/concurrency checks, controller lifecycle checks,
and host/bridge checks using Node sockets or controlled clients. Vehicle scenario
JSON remains valid input to the core runner; it does not require the vehicle UI.

`test/demo-unit/` contains the demo assembly, reset helper and browser client
unit checks. `npm run test:demo-unit` builds their assets but launches no browser.
`npm test` and `npm run test:coverage` still run both groups. Real-browser transport
and rendered-demo checks remain in `npm run test:browser`; resource and engine
commands are unchanged.

CI verifies the core group in a fresh checkout with an explicitly empty
`PLAYWRIGHT_BROWSERS_PATH`, before any vehicle build. It checks that no vehicle
output or browser binaries appeared, then runs the full standard coverage suite.
The repeated core checks preserve the existing combined coverage report while
also proving the clean-checkout contract.

### Vehicle activity and step explanations

The interactive vehicle demo explains its current or next scripted action. Its
bounded activity panel distinguishes source sends from actual browser receipts,
subscription acknowledgements and connection changes. The latest 100 entries
are retained; reset replaces the page and clears the trace. These diagnostics
are demo-specific and do not change scenario execution or verification. See the
[vehicle guide](../demos/vehicle-tracker/README.md#follow-the-run) for how to read them.

### Protected client acceptance

[Run the protected client check](docs/protected-client-acceptance.md) to exercise
policy revocation and connection loss against a real TLS service and the basic
vehicle demo. It uses the existing service owner and client modules, with a
controlled HTTPS authority and explicit protected-data clearing.

## Deterministic timeline simulation

Workbench's deterministic timeline simulator runs the real ZooGlass runtime under
controlled time and event ordering. Supported profiles cover arrival, sequence,
history and fact strategies, freshness, retries and recovery, with exact assertions
and replay. These are explicitly supported combinations, not arbitrary runtime
configurations: start with the [capability matrix and run guide](docs/timeline-guide.md).

Prepare the service and simulation host explicitly with `npm run prepare:timeline`
before running `npm run test:timeline`. Tests consume prepared artifacts and never
build them. CI splits the complete timeline suite across two Node test shards,
each with its own prepared artifacts. Packaging and Java host checks run once;
both shards must pass the required gate. The local command runs the full suite.

The original [fixed-fixture proof](docs/timeline-proof.md) and
[format assessment](docs/timeline-format.md) retain the early proof and compatibility
history. The [document executor](docs/timeline-execution.md) describes the original
`memory-arrival-v1` profile; later profiles extend the supported scope separately.
Validation alone does not certify execution.

[Verification replay](docs/timeline-replay.md) starts a fresh JVM from saved inputs,
checks artifact/environment identity and stops at the first differing semantic
record. A verified reproduction of a failed run remains a failed scenario.

[Seeded receipt-loss rules](docs/timeline-faults.md) now exercise committed-but-unobserved
publications and explicit duplicate retries, with every integer draw in the trace.

[Bounded automatic retries](docs/timeline-retries.md) use virtual receipt deadlines,
fresh source generations and retained publication bytes. Their timer decisions and
failure prefixes are verified by replay.

[Fixed virtual link delays](docs/timeline-links.md) now cover source/client requests
and return delivery, preserving FIFO and cancelling old-generation messages on
connection interruption. Receipt deadlines include the full round trip.

The [document repeatability campaign](docs/timeline-campaign.md) exercises nine
scenario/seed combinations in fresh processes with Node and JVM host-time
perturbations. Replay requires both verified reproduction and successful scenario
assertions by default; `--verification-only` explicitly permits a reproduced failure.

See the [clock-leak detection control](docs/timeline-clock-leak.md) for the
separately prepared mutant and long command-boundary pause evidence.

Use [portable run bundles](docs/timeline-artifacts.md) to retain inputs, a live
trace, results and a completeness manifest for later replay.

[Explain a retained bundle](docs/timeline-explanations.md) without Java:

```sh
npm run timeline:explain -- /path/to/bundle /tmp/explanation.txt --format text
```

V5 records real static publication decisions, including unchanged-field reasons
and duplicate-attempt links. Older evidence gets explicit observed-outcome
summaries. Reports validate retained evidence; they do not claim fresh replay.

[Raw qualification evidence](evidence/README.md) is retained as GitHub Release assets,
with hashes and provenance in Git; see the
[Linux qualification procedure](docs/timeline-linux.md) for the separate environment.

The [memory lifecycle executor](docs/timeline-lifecycle.md) now supports v2
stop/start, downtime retries and matching replay/bundle evidence through fresh JVMs.
SQLite recovery and controlled wall adjustments are described below. Existing v1
campaigns do not qualify the v2 profile.

The [memory qualification campaign](docs/timeline-memory-qualification.md) checks
three distinct lifecycle cases in fresh processes, with long Node/JVM pauses and
an isolated wrong-generation-clock control. It is separate from v1 and SQLite
qualification.

[SQLite timeline documents](docs/timeline-sqlite.md) add controlled durable recovery,
read-only runtime assertions and replay from a fresh private store.

[Controlled wall-clock adjustments](docs/timeline-wall-clock.md) exercise production
rollback uncertainty and recovery while monotonic deadlines remain unchanged.

The [fleet qualification guide](docs/timeline-fleet-qualification.md) describes
repeatability checks for the authored sequence fleet, an isolated wrong-strategy
control, and ordinary-service WebSocket/HTTP parity with the same bounded
configuration. These commands consume prepared artifacts and retain raw evidence;
the guide distinguishes smoke checks from clean-commit qualification.

The [Order/Sports compatibility assessment](docs/timeline-order-sports-assessment.md)
records the original profile and control-transport gaps against the completed demos.
The [Order host foundation](docs/timeline-order-host.md) now admits its bounded
SQLite configuration and progress endpoint. [Order document controls](docs/timeline-order-controls.md)
add explicit watermark sends, complete acknowledgement assertions and replay.
The [two-cycle Order scenario](docs/timeline-order-scenario.md) retains all six
orders and the completed demo's source/control inputs with independent expected
outcomes. [Order recovery](docs/timeline-order-recovery.md) separately admits
restart and checks retained state and freshness continuity.
[Order retention](docs/timeline-order-retention.md) checks the identity-window
boundary and durable progress. Qualification evidence is linked below; the
real-service demos remain available.

The [timeline completion contract](docs/timeline-completion.md) consolidates current
evidence, the completed delivery sequence and the first bounded release's explicit
limits. The [CLI and capability guide](docs/timeline-guide.md) covers prepared
setup, comparison and strict-default replay. [Aggregate checks](docs/timeline-acceptance.md)
are complete; the bounded implementation is integrated into main alongside all
three live demos. See the [integration results](docs/timeline-integration-results.md).

[Order qualification](docs/timeline-order-qualification.md) provides the finite
ordinary/recovery/retention campaign, actual wrong-priority/clock controls and
scoped ordinary-service comparison. See its acceptance section for evidence status.

[Bounded Sports execution](docs/timeline-sports-host.md) admits the fact strategies
and real retirement endpoint with complete acknowledgements, cancellation and
replay. [Sports qualification](docs/timeline-sports-qualification.md) covers the
full pinned two-cycle inputs, separate retention boundaries, six fresh-process
runs, an actual wrong-revision runtime control and scoped ordinary-service parity.

### Static configuration conversion

[V3 conversion and execution](docs/timeline-conversion.md) extend the deterministic
timeline with one bounded static-memory family, public-data and source-acceptance
assertions, and retained conversion provenance. Conversion is explicit and never
executes the scenario or computes expected outcomes. Unsupported legacy constructs
are rejected; the existing demos and V1/V2 profiles retain their meaning. The
[fixed qualification](docs/timeline-static-qualification.md) passes for five
converted scenarios and the independent mixed-mode witness. This capability was
delivered to main in [PR #179](https://github.com/sproates/zooglass/pull/179).

[Static-view recovery](docs/timeline-static-recovery.md) adds an explicit V4 family
for reusable static configurations with memory or SQLite restart and exact retries.
Its [fixed 28-execution qualification](docs/timeline-recovery-qualification.md)
checks six authored cases, pause invariance, strict replay, deliberately broken
recovery and ordinary-service comparisons. V3 conversion is unchanged.

The [single-execution performance driver](docs/benchmark-driver.md) checks real
service receipts and delivery under scheduled load. The [resumable campaign](docs/performance-campaign.md)
adds saved progress, fixed comparison rules, resource observations and reporting.
A [targeted 100/s baseline](docs/performance-baseline-20261125.md) passed three
runs per storage mode with independently checked results. The [coverage report](docs/performance-coverage-20261128.md)
accounts for the original campaign and its gaps. The wider matrix and maximum
capacity remain unqualified.

The [sampling diagnostic](docs/sampling-diagnostic.md) isolates resource-monitoring
overhead with paired client-only trials; it does not measure service capacity.

The [SQLite profiling diagnostic](docs/sqlite-profile-diagnostic.md) retains one
unprofiled/profiled pair to separate changed-row write time from JDBC commit
time. It preserves FULL durability and makes no capacity claim.

Workbench also provides an [HA reference client](docs/ha-client.md)
for real-service viewer recovery and retained producer retries. It supports explicit
direct or stable origins. The [HA fault harness](docs/ha-fault-harness.md) supplies
fourteen real two-process acceptance cases with PostgreSQL and HAProxy. Tests use
explicitly prepared artifacts. The [finite qualification](docs/ha-qualification.md)
records both normal and additional-pause passes, negative controls and retained evidence.

### Local Kafka adapter proof

The Kafka journal/consumer has a separate `npm run test:kafka` proof using an owned
local broker and the prepared protected ZooGlass JAR. Run `npm run prepare:kafka`
and explicitly pull the pinned fixture first; see the [adapter guide](../adapters/kafka/README.md).
The ordinary core suite remains independent of Docker. CI runs this additional
proof when core validation is selected. Remote broker security and complete adapter
qualification remain outstanding.
