# Fleet operator map

How long should a dispatcher trust the last position of a moving car? Try two
freshness limits on the same six journeys around Gibraltar. Workbench changes
which reports arrive. ZooGlass decides which position to keep and when it
becomes stale.

## Run locally

Follow the [installation and preparation instructions](continuous-driving.md#start-from-a-fresh-checkout).
Then from Workbench run

```sh
npm run demo -- vehicle-tracker --operator
```

Open the address printed in the terminal. The map uses the same
[browser requirements and tile settings](continuous-driving.md) as automatic
driving. Use a trusted local computer. The operator accepts no network binding
or other mode flags. Anyone who opens the address on that computer shares the
controls. Closing a tab leaves the cars running. Ctrl+C stops the session.

## Try it with car 2

1. Select **2** or its map marker. Both readings should show fresh positions.
   Each report goes to two independent views, so the numbers can briefly differ.
2. Choose **Every 6 ticks**. Wait for the setting to take effect. A tick is
   one second plus the time spent delivering reports. Watch for the **same
   report number** with different labels. Three seconds after ZooGlass accepted
   the position, the shorter limit expires. The longer one usually stays fresh
   until the next position arrives.
3. Switch **Map limit** between **3 s** and **10 s**. A dashed grey marker
   means stale. The map switch selects which view you see in this tab. It
   changes neither the simulation nor the service configuration.
4. Choose **Silent**. After ten seconds without an accepted change both
   readings should be stale. The marker stays at the last known position.
   Choose **Every tick** to resume. The car kept driving, so the next position
   can jump ahead. Missing reports are never invented.
5. Choose **Delay next report**. Workbench holds one report for five ticks
   while sending newer ones. Compare the simulator's release message with
   the received report numbers. The older report must not move either view
   backwards or renew its age.

The orange underline identifies cars with changed reporting or a held report.
**Hide details** leaves the selection and intervals visible. Select a car to
reopen the panel. **Restore reporting for all cars** resumes every feed
without restarting the journeys. While a report is held, its feed and fleet
restore are locked. Other cars remain adjustable.

## Interpret interruptions

A silent car and a disconnected viewer are different. The former stops
publishing. The latter can only show saved readings until it receives fresh
snapshots. Feed controls wait for all twelve subscriptions and a connected
operator channel. **Retry views** starts another attempt after automatic
recovery runs out. A lost command reply triggers a state refresh. The page
does not resend the command. A different run requires a page reload.

A tile failure affects only the background. Use **Retry map** when the
provider is available again. A failed source stops the session and reports
the reason in the terminal. Restarting creates a new in-memory run.

This is a live simulation. Host delays can make both limits expire between
reports. The fixed 3- and 10-second policies use receipt age, unlike the
[automatic map](continuous-driving.md) which styles markers by observation
age. Different thresholds require a new service configuration and run.

## Inspect the protocol

The [design](../../docs/plans/fleet-operator.md) explains the command boundaries.
To inspect them independently, open the map's browser console.

```js
const control = new WebSocket(`ws://${location.host}/operator`);
let state;
control.onmessage = (event) => {
  state = JSON.parse(event.data);
  console.log(state);
};
function change(command) {
  const { runId, revision } = state;
  control.send(JSON.stringify({ runId, revision, ...command }));
}
```

Wait for the initial state. Try one command at a time and wait for
`pending` to clear before the next.

```js
change({ kind: "set", carId: "car-2", interval: 6 });
```

Each car starts at interval `1`. Choose `6` for every sixth tick or
`"silent"` to stop publishing while the journey continues. A tick includes
publication receipts and a one-second wait. Use `change({ kind: "restore" })`
to resume normal reporting across the fleet. At interval 1,
`change({ kind: "delay", carId: "car-2" })` holds one report for five ticks.
The affected feed and fleet restore are locked until release.

### Read the result

After the first control state arrives, open a separate subscription on the same page. The run ID ties it to this session. Watch
`status.fields.position.freshness` for each limit. Compare report numbers
before comparing readings because the two views update independently.

```js
const views = new WebSocket(`ws://${location.host}/views/live/${state.runId}`);
views.onmessage = (event) => console.log(JSON.parse(event.data));
views.onopen = () => {
  for (const viewId of ["fleet-3s", "fleet-10s"]) {
    views.send(
      JSON.stringify({ action: "subscribe", viewId, entityId: "car-2" }),
    );
  }
};
```

### Shared state and limits

- All local tabs share control. Each connection receives the full current state.
  A successful request reserves a revision immediately and broadcasts the pending
  command and zero-based effective tick. Application updates the active feeds.
  A held report number and the last confirmed release describe simulator activity.
  Only live view updates establish what ZooGlass shows.
- A rejected command returns the current state with a `rejected` reason to its
  sender. Refresh from that state. On disconnect reconnect for a fresh snapshot.
  Never replay automatically. A changed run ID means a new session.
- The host checks the exact origin, host and route. Each route admits eight
  connections. Commands are text JSON up to 1 KiB. Binary or oversized messages
  close the control socket. Slow controls with over 64 KiB of pending output
  are disconnected. Use only on a trusted local machine.
