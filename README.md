# ZooGlass

### Configurable live views from independent event sources

[![Validation](https://github.com/sproates/zooglass/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sproates/zooglass/actions/workflows/ci.yml)

ZooGlass maintains application views from events produced by independent systems.
You configure how updates are mapped, selected and combined. ZooGlass handles late
reports, retries, conflicting sources, corrections and freshness, and keeps the
resulting state available to your application.

For example, orders, payments and deliveries can contribute to one order view.
The view can publish partial results or wait for required inputs. Alongside its
values, it reports which sources contributed and what is missing or stale.

[Website](https://zooglass.io/) · [Demo videos](https://zooglass.io/demonstrations.html) · [Documentation](https://zooglass.io/documentation/0.1.5/) · [Roadmap](ROADMAP.md)

## Use it as a service or a Java library

**Standalone service.** Download the [0.1.5 service ZIP](https://github.com/sproates/zooglass/releases/download/v0.1.5/zooglass-0.1.5-service.zip)
and run it with Java 25. Sources publish events and applications subscribe to live
views over WebSocket, with HTTP snapshots also available. Use separate deployment
for process isolation and shared access. The service supports memory, SQLite and
an active/passive PostgreSQL HA profile.
[Service setup](https://zooglass.io/documentation/0.1.5/service/) · [HA guide](zooglass/docs/ha-service.md)

**Embedded Java library.** Run the same reconciliation runtime inside a Java 25
application. Publish events, read snapshots and consume bounded pull subscriptions
through a Java API, including adding views over configured sources at runtime.
Version **0.1.5** is available on Maven Central:

```xml
<dependency>
  <groupId>io.zooglass</groupId>
  <artifactId>zooglass-embedded</artifactId>
  <version>0.1.5</version>
</dependency>
```

The embedded profile supports one trusted application owner with memory or
exclusive local SQLite storage. It does not include the service's HA or protected
access features. [Java guide](https://zooglass.io/documentation/0.1.5/embedded/) · [Release notes](https://github.com/sproates/zooglass/releases/tag/v0.1.5)

## What you can configure

- **Updates:** sequence ordering, retained history and retry identity.
- **Sources:** entity mapping, source priority and provenance.
- **Completeness:** required contributions, delivery gaps and watermarks.
- **Freshness:** receipt-age deadlines and visible stale status.
- **Corrections:** fact revisions, withdrawals, collections and sums.

Your application owns the meaning of its data, source identities, domain policy,
permissions and presentation. ZooGlass applies the configured rules; it is not an
arbitrary query or join engine.

[Configuration guide](zooglass/docs/configuration.md) · [Capabilities and evidence](docs/verification/capability-delivery.md)

## Connect your sources

Use the [Kafka](adapters/kafka/README.md) or [RabbitMQ](adapters/rabbitmq/README.md)
input adapters to feed the standalone service. Both provide journalled recovery
under documented ownership and capacity limits. The [mixed-source order example](examples/mixed-orders/README.md)
combines Kafka orders and RabbitMQ payments.

For application-owned integration, use the [Java](clients/java/README.md) or
[Node.js](clients/node/README.md) publication client. The [durable outbox example](examples/order-outbox/README.md)
shows how an application retains publications across crashes.

Display public or protected views with the experimental [browser client](clients/browser/README.md).
Install it with `npm install --save-exact @zooglass/browser@0.1.5` or
[download the browser ZIP](https://zooglass.io/documentation/0.1.5/service/browser-client/).

## Try the demos

Install **JDK 25** and **Node.js 26**, then run from the repository root:

```sh
cd workbench
npm ci
npm run prepare:client
npm run prepare:service
npm run demo -- vehicle-tracker --continuous
```

Open the URL printed by the command. Ctrl+C stops the demo and its owned processes.
The preparation step builds the service; subsequent demo runs use that prepared JAR.

| Demo                                     | Replace `vehicle-tracker` with | What it demonstrates                                                     |
| ---------------------------------------- | ------------------------------ | ------------------------------------------------------------------------ |
| [Fleet](demos/vehicle-tracker/README.md) | `vehicle-tracker`              | Late position reports, duplicates, source silence and returning viewers. |
| [Orders](demos/order-tracker/README.md)  | `order-tracker`                | Independent sources, entity mapping, required inputs and freshness.      |
| [Sports](demos/live-sports/README.md)    | `live-sports`                  | Corrected and withdrawn goals, with different views of the same facts.   |

For Fleet, try [`--operator`](workbench/docs/fleet-operator.md) to slow or silence a car and compare two freshness limits on the same map.
Use `--interactive` instead of `--continuous` for Step, Play, Pause and Reset.
See the [setup walkthrough](workbench/docs/continuous-driving.md) for map-provider
requirements and LAN access.

## Workbench Scenario Simulator

Workbench is a **deterministic timeline simulator**. It controls virtual time and
event ordering so a supported scenario produces the same results in the same
runtime environment. This makes failures reproducible and lets you check whether
a change fixes them.

It executes ZooGlass's real runtime and verifies replay by running the scenario
again. Supported scenarios cover memory and SQLite, configured source behaviours,
faults and explicit lifecycle boundaries. Live demos and real-process tests remain
available separately; their network and wall-clock timing are not deterministic.

[Timeline guide and supported scenarios](workbench/docs/timeline-guide.md) · [Event explanations](workbench/docs/timeline-explanations.md) · [Workbench guide](workbench/README.md)

## Contracts and development

Subscriptions deliver current state, not a durable history of every transition.
Independent views are not an atomic multi-view read. Retained identities, history
and queues have configured limits. SQLite recovery is local; the HA profile uses
one active service and a takeover candidate, not distributed workload processing.

Read the [runtime contracts](zooglass/README.md) and
[deployment boundaries](zooglass/docs/protected-deployment.md) before relying on a
particular guarantee. ZooGlass is under active development and the library is pre-1.0.

[Architecture](docs/diagrams/README.md) · [Testing](docs/testing.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

## Licence

[MIT](LICENSE). Copyright (c) 2026 Ian Sproates.
