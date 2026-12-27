# When is a vehicle position too old to trust?

Proposed operator mode for the [Gibraltar fleet](../../workbench/docs/continuous-driving.md).
The automatic map and the three-vehicle interactive fixture keep their current
behaviour. The following walkthrough describes the proposed experience.

## Try it with one car

Start `npm run demo -- vehicle-tracker --operator` from Workbench using the
usual prepared service. Open the local address. Six cars are driving and each
reports roughly once a second. Select car 2 and open **Reporting**.

1. Choose **Every 6 ticks**. The panel shows the pending change until Workbench
   confirms the effective tick. Five other cars continue to report as usual.
2. Watch the two readings beside car 2. A few seconds after a report you might see
   **3-second limit · stale · report 42** and **10-second limit · fresh · report 42**.
   Both still have the same last known position. Switch the map between these
   limits to see how the choice affects dispatchers watching the whole fleet.
3. Choose **Silent**. The car keeps driving in the simulation. When both limits
   have elapsed, both readings should say stale. **Every tick** restores reporting.
   The next accepted position can be several streets ahead. There is no backfill.
4. With normal reporting restored, choose **Delay next report**. See which
   report Workbench held, which newer report ZooGlass shows and what happens
   when Workbench sends the older one. The marker should never rewind.

The operator changes the simulated feed and chooses which configured view
drives the map. Both views run throughout. Switching takes effect locally,
without restarting, editing a file or claiming to rewrite a running view.

## What changes and when

| Control | Scope | Contract |
| --- | --- | --- |
| Reporting | One selected car, shared across tabs | Every tick (default), every 6 ticks or silent. Persists until changed or the run ends. |
| Delay next report | One car, once | Only from every tick. Hold the next position for five ticks. Send newer positions normally. |
| Map freshness limit | This viewer, all markers | 3 seconds (default) or 10 seconds. Select an already subscribed view immediately. |
| Restore reporting | Whole simulation | Return all six feeds to every tick at the next boundary. Keep journeys and report numbers. |

Each tick advances every journey once. A tick includes the publication work
and a one-second wait, so six ticks can take longer than six seconds. Show the
actual outcomes even if a slow host makes both policies expire. At the first
effective tick of a changed non-silent setting, send a current position, then
count from that tick. Silence suppresses sends immediately at its effective
tick. Reapplying the same interval preserves its schedule. Restore resumes
changed feeds without resetting counters. Ending the process discards settings.

Use normal reporting instead of the automatic fault cycle in this mode.
Accept commands only after the initial six positions have receipts. Apply one
pending command before any car is processed for the next tick. For a delay at
tick T, allocate the complete publication at T and send it unchanged at T+5,
before that tick's ordinary report. Never reuse its identity for a newer sample.
Reject changes to the affected feed and fleet restore until release completes.
Other cars remain controllable. Keep at most one held publication per car.

## What the reader sees

Keep the map central. Use a compact selected-car panel beside it on wide screens
and a collapsible sheet below it on narrow screens. Keep the active map limit,
cars with altered reporting, and a route back to their controls visible when
collapsed. Show the selected car's active interval, both limits with individual
report numbers and freshness text, and a short explanation of the difference.
Use text and marker outlines as well as colour. Keep selection, keyboard focus,
pan and zoom stable through updates. Explain disabled controls inline.

Show the last delay for each car separately, for example “Simulator sent held
report 42 after report 46”. Confirm release from the producer receipt. This
describes a send, not what the viewer received. Never draw an intended route
position or infer acceptance from a command acknowledgement. Distinguish a
silent feed, a stale value, a disconnected viewer and a missing map background.

## Where the evidence comes from

- **Workbench** reuses the continuous routes and receipt-aware producer, with
  a separate reporting schedule. Keep one increasing publication counter per
  car. The visible report number comes from the journey tick, so silence can
  leave gaps. Order by envelope publication sequence, never by that display number.
- **ZooGlass** starts in memory with two static, position-only views of the
  same fleet input. Pass a typed `RuntimeConfiguration` through
  `startZooGlassSession({ configuration })`. The simpler scenario view
  compiler does not carry freshness. Both use `latestBySequence` and [receipt age](../../zooglass/docs/source-progress.md)
  with `staleAfterMillis` of 3000 and 10000 respectively. A stale transition
  preserves the value. An ignored older report cannot renew its receipt time.
  A different set of thresholds or ordering rules needs a new configuration
  and a fresh run. Arbitrary policy editing is outside this demo.
- **The viewer** subscribes to both views for each car via the existing live
  route. Use the received position and `status.fields.position.freshness`
  together from each snapshot. Bypass the automatic map's eight-second
  observation-age rule here. Show waiting or unknown explicitly. Never borrow
  the other view's value. Match by entity and report number before describing
  a same-report comparison. The two subscriptions can update independently.
  On interruption mark retained data disconnected until each new snapshot
  arrives. Ignore obsolete sockets and disable commands while data is unavailable.

## Operator boundary

Keep this mode exclusive with existing modes and reject network binding.
Use a dedicated loopback-only WebSocket path with exact Host and Origin checks
before upgrade. Keep the existing viewer route read-only and expose no command
path in other modes. This is a trusted local demonstration. Any local tab of
the operator page can control the same run.

Workbench sends a full bounded state on connection and on changes. Include a
run ID, command revision, active settings, pending action and delay progress.
Require the current run ID and revision on every command. Reserve a new
revision on admission, reject busy or stale requests with current state and
never queue another command behind one already pending. Recheck eligibility
on the server. Accept only known commands, exact fields, fleet IDs and allowed
values. Limit frame size, connections and outbound buffering. Drop slow peers
without holding up the producer.

Disable controls on control loss and reconnect for authoritative state.
An admitted change survives the tab closing. Never resend automatically.
Reload on a different run before mixing data and controls. A rejected publication
or failed producer stops the run visibly. Close sockets, sources, timers and
the owned service on shutdown. Closing all viewers leaves the run active.

## Evidence required before delivery

- Drive the schedule with explicit ticks. Check interval changes, silence,
  no-op changes, restore, simultaneous delays on different cars, rejection
  during a hold and exact release identity and ordering.
- With a prepared service, capture both snapshots for the same report. Check
  that the shorter limit expires first, both eventually expire without sends,
  coordinates persist and a newer position refreshes both. Check an older
  delivery after newer reports leaves the payload, `publicationSequences.position`
  and `receivedAtMillis` unchanged in each HTTP snapshot. For this test, stop
  the driver between the held receipt and the ordinary send at T+5 so the next
  update cannot mask a failure. Timer expiry may change the version independently.
  Use observed transitions with bounded deadlines and diagnostics. Keep
  scheduler assertions separate from wall-clock timing.
- Exercise two tabs racing, malformed and cross-origin requests, stale
  revisions, reconnect during a pending action, producer failure and cleanup.
  Confirm existing launch modes cannot accept operator commands.
- With local tiles, verify the two readings, marker styling and actual
  subscription recovery against service state. Inspect narrow and wide layouts,
  keyboard and touch interaction, tile failure and disconnected states.
  Retain the existing browser baseline and startup checks. Update the demo
  guide, capability mapping and source maps alongside implementation.
