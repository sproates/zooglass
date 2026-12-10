# ZooGlass runtime

ZooGlass projects identified source publications into configured views. One
coordinator owns reconciliation, atomic installation, snapshots and live delivery.
It supports memory or SQLite storage, retries, independent update strategies,
source priorities, progress, freshness and retained fact revisions.

For installation without a source build, follow the [service walkthrough](docs/service/getting-started.md)
and [operations guide](docs/service/operations.md). These describe the prepared 0.1.4
distribution; its public release is pending.

## Run locally

Use JDK 25, then build and start from this directory:

```sh
./mvnw --batch-mode verify
java -jar target/zooglass.jar --server.address=127.0.0.1
```

This local example uses unauthenticated `openDemo` access on loopback only.
The service listens on port 8080. `GET /actuator/health` reports readiness.
The default `runtime-views.json` configures a match view with `match-feed` and
`bookmaker` sources, both using epoch `run`. Supply another configuration with
`--zooglass.config=file:/absolute/path/views.json`. For SQLite, also supply
`--zooglass.database=/absolute/path/state.sqlite`.

The [publication guide](docs/publications.md) defines configuration, wire messages,
acknowledgements, bounds and restart behaviour. Configuration `contractVersion: 2`
is a data-format identifier; there is one runtime and no version-prefixed API.

Start with the [configuration guide](docs/configuration.md) for complete runnable
examples, defaults, supported combinations and deployment settings.

## Interfaces

| Interface | Purpose |
| --- | --- |
| WebSocket `/events` | Identified source publications and acknowledgements |
| WebSocket `/progress` | Explicit source watermarks |
| WebSocket `/facts/retire` | Advance retained-fact floors |
| POST `/views` | Register a validated view for subsequent publications |
| GET `/views?viewId=…&entityId=…` | Snapshot lookup for opaque IDs, including slashes and dot segments |
| GET `/views/{viewId}/{entityId}` | Current values, provenance and status |
| WebSocket `/views/live` | Subscribe to current and subsequent snapshots |

Every publication supplies `sourceId`, `epoch`, `sourceEntityId`, a positive
safe-integer `publicationSequence`, `type` and an object `payload`. Sequence
ordering uses the envelope's publication sequence, not a field inside the payload.
A retry with the same identity and content returns its retained outcome; conflicting
content is rejected. A source's sequence must be scoped to its epoch and entity.

HTTP snapshots and live updates expose selected payloads under `data`. They also
carry `version`, `provenance`, `publicationSequences` and `status`. An ordinary
field has one publication sequence; a history field has a sequence per item.
Fact projections retain their configured records or numeric aggregate and expose
fact evidence in status. A known view with no contributions returns HTTP 200 with
empty data and explicit status; an unknown view returns 404.

## Live subscriptions

Send this to `/views/live`:

```json
{"action":"subscribe","viewId":"match","entityId":"match-42"}
```

A successful subscribe returns `subscribed` with `"recovery": "freshSnapshot"`,
then a full `view-update` for that view and entity. Wait for the update before
replacing the display. An entity with no retained revision has version zero,
empty data and its current status. Empty data can also occur at a positive version.

Subscribe again after reconnect and accept the new baseline even if its version
is lower. Later updates carry the complete state. Unsubscribe returns
`unsubscribed`. Replay cursors and unsupported recovery modes receive an error.

The startup setting `"delivery": {"recovery": "freshSnapshot"}` selects this
behaviour and can be omitted to use the default.

Malformed JSON receives `Could not read live view request.` A runtime failure,
including unavailable storage, receives `Could not process live view request.`
The connection stays open for further requests; a failed snapshot read does not
admit the subscription. Failed SQLite storage requires service restart recovery.

Subscription admission and snapshot capture share the coordinator monitor with
installation. Each connection has its own writer. Network writes happen outside
the coordinator monitor. One slow viewer can fall behind without delaying other
viewers or source acknowledgements.

### Slow viewers

The default FIFO queue allows 128 waiting messages and 1 MiB of UTF-8 payload
per connection. To keep only the latest waiting update for each subscription,
add this section to the startup configuration:

```json
{
  "delivery": {
    "slowClient": "coalesceLatestState",
    "maxQueuedMessages": 128,
    "maxQueuedBytes": 1048576
  }
}
```

Coalescing moves the replacement to the tail and preserves baselines, replies
and writes already in flight. Use `disconnectOnOverflow` to keep every waiting
update in order. Both policies request close code 1013 when the queue fills.
If a single message or the opening acknowledgement and baseline together
exceed the entire byte budget, the close code is 1009. Increase the budget or
reduce the view size before retrying an oversized baseline.

The [delivery contract](../docs/design/client-delivery.md) covers subscription
generations, queue boundaries and recovery.

## Register a view

POST a view object from the configuration grammar to `/views`. Successful
registration returns 201, a valid existing ID returns 409, and an invalid definition
returns 400. Sources must already be declared in startup configuration. Registration
has no backfill, including retries of publications accepted before registration.
With SQLite, the expanded configuration is committed atomically; use that expanded
configuration on restart. Removing or redefining a registered view is unsupported.

## Controlled simulation host

The [simulation host](simulation-host/README.md) is a separate Maven project and
executable. `target/zooglass.jar` remains the production service; it contains no
simulation controls, adapters or host-pause probes. The ordinary
`target/zooglass-runtime.jar` classifier supplies the same runtime implementation
to `simulation-host/target/zooglass-simulation.jar`.

From `../workbench/`, run `npm run prepare:timeline` explicitly before timeline
execution or tests. It installs the runtime dependency, packages the host and
checks both artifact boundaries. The controlled host supports the documented memory and SQLite lifecycle families
and qualified Fleet, Order, Sports and static-view configurations. See the
[timeline capability guide](../workbench/docs/timeline-guide.md) for exact limits;
service configuration support does not imply timeline admission.

## Embedded packaging proof

The [embedded artifact proof](embedded/README.md) checks that an ordinary Java 25
consumer can load the shared runtime without Spring or the service artifact.
It packages audited classes from an explicitly prepared service build; it does not
provide the supported embedding facade or subscriptions yet. Those remain later
slices of the [accepted design](../docs/design/embedded-jvm-runtime.md).

## Tests and ownership

Run `./mvnw --batch-mode clean verify` for Java tests and JaCoCo coverage.
Runtime tests own reconciliation, identity, transaction and recovery assertions;
delivery tests exercise subscription ordering, isolation and failure handling.
Strategy tests include independent generated ordering expectations. Workbench owns
scenario generation, fault orchestration and verification through real interfaces.
It does not calculate replacement ZooGlass results.

Use [offline configuration inspection](docs/configuration-inspection.md) to check
runtime or authored JSON, explain effective settings and expand local templates
without starting the service.

See the [source map](docs/source-map.md), [verification map](../docs/testing.md),
[Workbench guide](../workbench/README.md) and [browser demo](../demos/vehicle-tracker/README.md).

## Protected serving

Open demo access is the default. For application-owned permission decisions, see
[protected deployment](docs/protected-deployment.md): HTTPS/WSS viewers, scoped
grants and a separate local operator connection.

[Publication decision results](docs/publication-decisions.md) explain supported
static publication updates through an optional Java API. [V5 timeline recording and offline reports](../workbench/docs/timeline-explanations.md)
are available for static arrival/latest/history publications. Other families retain
observed-event summaries without detailed decision reasons.

## Operational logging

[Operational logs](docs/operational-logging.md) describe lifecycle, storage and
processing, delivery and access failures with safe structured fields and bounded
repetition. Readable
console output is the default; optional JSON output uses Spring Boot's existing
logging controls. Routine viewer connection records are DEBUG.
Logs complement health and receipts; they are not per-publication explanations
or a durable audit trail.

The explicit [HA service profile](docs/ha-service.md) provides service-process failover
using [PostgreSQL ownership](docs/postgresql-storage.md) and a bounded
[Node recovery client](../workbench/docs/ha-client.md). The [finite qualification](../workbench/docs/ha-qualification.md)
records the checked two-process and proxy scope; the [operator guide](docs/ha-operations.md)
covers deployment and recovery.
