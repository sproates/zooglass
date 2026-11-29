# Direct projection cost harness

This thin JAR submits authored publications to the production coordinator and
collects frames from its standalone WebSocket broadcaster. Each JVM loads the
same harness and dependency JARs plus one selected runtime classifier. The
controlled writer replaces the socket transport. Both runtime arms perform
their ordinary view evaluation, snapshot conversion, JSON encoding and queue
admission.

```mermaid
flowchart LR
  host["ProjectionProofHost"] -->|fresh runtime per batch| batch["ProjectionBatch"]
  batch -->|inputs and independent expectations| fixture["ProjectionFixture"]
  batch -->|submit, subscribe, read terminal snapshot| runtime["Selected runtime classifier<br/>ViewCoordinator and SnapshotBroadcaster"]
  runtime -->|frame from OutboundWriter| sink["ProjectionSink"]
  batch -->|wait for returned callbacks and completed turns| sink
  batch -->|read submitter and writer counters| counters["ProjectionCounters"]
```

With the prepared classpath, `io.zooglass.delivery.ProjectionProofHost --verify`
runs one untimed batch for each shape. Each batch verifies 512 publication
receipts and live frames plus every active entity’s terminal snapshot. The
writer must acknowledge its final callback and finish its final accepted turn
before the harness reads the terminal state. This mode records no cost result.

The Workbench preparation script records both runtime identities. Its separate
campaign runner checks the prepared classpath, applies the process limits and
evaluates the result. Preparation and execution follow the fixed protocol.
[Workbench source map](../../workbench/docs/source-map.md#matched-projection-cost-comparison)
and [comparison protocol](../../docs/design/projection-cost-comparison.md).
