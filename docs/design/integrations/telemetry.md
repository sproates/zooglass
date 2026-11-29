# Integrating devices and telemetry

Design proposal based on ZooGlass main `299348c`. No device adapter or combined
hardware/protocol example is implemented. This category reuses the delivery
boundaries in the [broker design](https://github.com/sproates/zooglass/blob/43be55035f0fe8aca1bc25ef6a73aa7e8c352434/docs/design/integrations/brokers-and-logs.md).

A fleet device reports position and temperature, sometimes after being offline.
ZooGlass can maintain a latest view and bounded history from those readings. The
integration must establish which device produced each reading, whether it is a
retry, and how readings are ordered. Receiving a packet now does not mean it was
measured now, nor does transport reliability establish publication durability.

## Admitted profiles

| Device contract | Useful integration |
| --- | --- |
| Stable device identity and durable increasing sample sequence | Direct mapping for latest-by-sample-order, with replay retaining identity. This is the first recipe. |
| Boot ID plus boot-local counter | Identifies readings within a boot, but needs an explicit cross-boot ordering/migration policy. A random boot ID is not an ordered revision. |
| Stable reading ID without ordered revision | Can recognise retries with a durable assignment ledger, but locally assigned sequences describe arrival order. Not latest measurement order. |
| Unidentified best-effort readings | May support explicitly lossy arrival observations. Cannot promise duplicate recognition or complete sample history. |

The first recipe uses a bounded device fleet, one trusted tenant and one isolated
ZooGlass deployment. Device IDs are provisioned identities, not arbitrary payload
claims. Authenticate the connection and bind its permitted device IDs/topics at
the gateway or broker. If multiple devices share gateway credentials, the gateway
must authenticate their origin; a topic name alone does not do so.

## Device contract and mapping

Each device atomically records an immutable reading and a durable sequence before
first transmission. The sequence belongs to that device across all relevant sensor
types, survives reboot and is never reused after buffer deletion. Buffer full means
stop recording under the lossless profile, or explicitly report a loss under a
separately accepted policy. A volatile counter is not sufficient.

Use source `fleet-telemetry`, configured epoch `fleet-v1`, device ID as source entity,
and sample sequence as publication sequence. Values must be integers from 1 to
9007199254740991; stop before exhaustion. Publish complete payloads including sensor
value, units, source measurement time and clock-quality evidence where available.
Configure latest-only fields with `latestBySequence` for continuous operation;
keep source progress untracked
unless the device promises contiguous sequences and the complete capture policy
supports that promise. Intentional sample dropping cannot quietly preserve a
completeness claim.

A timestamp is evidence about time, not publication identity or an ordering key.
Clock rollback, unsynchronised devices and timestamp collisions must not reuse a
sequence. For several sensors sharing a device stream, they share sequence allocation;
independent sensor counters need separate source/entity domains with explicit mapping.
Counters must remain meaningful after firmware updates and device replacement.

## Bounded capture and delivery

```mermaid
flowchart LR
    D[Authenticated device with durable buffer] -->|Immutable sample| G[Gateway or receiver]
    G -->|Durable accepted sample| J[Inbox and publication journal]
    J -->|Serial publication| W[Local worker]
    W -->|Publication and receipt| Z[ZooGlass SQLite]
    Z -->|Latest values and bounded history| V[Application consumer]
```

Use one receiver and one publication worker initially. Before acknowledging
application-level acceptance, atomically retain the device identity, sequence,
immutable content, schema/mapping version and pending publication bytes. Enforce
uniqueness on source/epoch/device/sequence. Matching retries reuse the row; conflicting
content is rejected and investigated without changing previously accepted work.
The accepted record is now the gateway's responsibility, even if ZooGlass is down.

The ordered device sends its oldest buffered reading and waits for an authenticated
application receipt bound to that device/stream/sequence and matching accepted
content. It then durably advances its acceptance cursor and discards that reading
before sending the next. The gateway records admission order per device durably and
drains pending work in that order, including after restart. An increasing-only
counter can contain intentional gaps; sequence gaps alone do not prove missing samples.

The device may discard its buffered sample only after that durable acceptance,
not merely after a transport send succeeds. If the acceptance response is lost,
resending the original sample finds the same record. Device disappearance before
acceptance is outside the durable-delivery promise. If the transport cannot expose
an acknowledgement point after durable storage, add an application receipt protocol
or explicitly weaken the guarantee; do not assume a client library callback controls
protocol acknowledgement timing.

Device acceptance and ZooGlass delivery have separate cursors. The gateway may
accept 41 while accepted reading 40 still awaits ZooGlass, within its inbox bound.
It must not publish 41 until 40 has resolved under the target policy. The worker
sends one publication at a time. Require the matching
`committed/sqlite` or `duplicate/alreadyCommitted` outcome plus the expected
view/entity/field acceptance. Persist resolution before advancing. Missing/null
outcome evidence or rejected targets stops dispatch. Lost receipts cause a connection
reset and retry of the same stored bytes; no fresh sequence is assigned. Finite
retry exhaustion retains pending work and alerts. See [publications](../../../zooglass/docs/publications.md)
and [SQLite recovery](../../../zooglass/docs/sqlite-storage.md).

The baseline stalls all publication behind one unresolved record; intake can continue
only within the durable inbox bound. A later per-device scheduler requires explicit
ordering, fairness and recovery design. Prevent overlapping workers and quiesce the
old one before replacement. Journal or ZooGlass rollback/replacement requires
reconciliation before resolving or discarding samples using old evidence.

## Offline replay and device restart

For device `truck-7`, samples 40 and 41 were recorded offline. Retrying 40 after
lost gateway acceptance uses its original identity and bytes. Once 40 is resolved,
41 is published. A device reboot must continue with 42, not reset to 1. This
maintains sample order independently of measurement-clock changes.

If 41 arrives before 40, latest-by-sequence may accept 40 without replacing 41.
An optional finite-run history field can retain both in sequence order within its
configured bounds. It is not a rolling buffer: exceeding `maxHistoryEntries` rejects
the whole publication with `historyLimit`, leaving both latest and history fields
unchanged. This stalls the baseline worker with the reading retained. A history
recipe needs an explicit finite run and stop/migration policy; continuous baseline
operation is latest-only.
However, a sufficiently newer sequence can advance the identity floor past 40;
then the whole older publication is rejected as `outsideRetention`. The gateway
must not relabel it. To promise complete offline replay, the device and gateway
must enforce ordered replay before newer samples, or provide a proven bounded
reordering distance within the configured numerical window. The first lossless
recipe requires ordered per-device replay; out-of-order tests establish rejection
and partial-history limits, not a broader guarantee.

A boot ID plus reset counter is a different profile. Merely changing payload boot
ID leaves ZooGlass identity collisions; changing configured source epoch per reboot
is not supported by an existing SQLite source definition. A gateway could maintain
a durable mapping from `(device, boot, counter)` to a sequence, but cannot infer
cross-boot measurement order from random boot IDs. Such a profile needs an admitted
boot lineage and an old-boot backlog policy, or it must promise arrival order only.
Do not reset or reuse a logical device identity after factory reset without an
explicit reconciliation/migration decision.

## Transport guarantees and freshness

MQTT illustrates the transport distinction. Its packet identifiers and QoS exchanges
belong to protocol delivery, not durable ZooGlass identities. A retained message is
not a complete historical replay. Session/message expiry can limit later delivery.
QoS 2 does not create an atomic transaction across device storage, gateway journal
and ZooGlass. The selected client/broker must demonstrate where durable acceptance
occurs rather than inheriting an end-to-end claim from its QoS label. See
[MQTT 5.0](https://docs.oasis-open.org/mqtt/mqtt/v5.0/os/mqtt-v5.0-os.html).
MQTT is a reference example, not a selected adapter.

A newly received offline sample can have recent ZooGlass receipt age and an old
measurement time. Show those separately, including unknown source-clock quality.
A duplicate or ignored older latest reading does not refresh the selected
contribution. Connection status, heartbeat observation and measurement validity are
separate signals: a connected device may have a failed sensor; silence is not proof
of deletion. If heartbeats become publications, give them a separate source/entity
sequence domain unless the device itself allocates them from the shared counter.
Account for that extra stream capacity. See [freshness](../../../zooglass/docs/source-progress.md).

## Bounds, changes and operating policy

Set finite fleet size, device-buffer and gateway-journal bytes, reading size,
retry duration, offline/replay horizon and history limits. At capacity, do not
acknowledge unretained samples. Already accepted samples remain gateway-owned.
A disconnected device's finite buffer cannot preserve unbounded readings forever;
the product must choose stop, explicit loss reporting or a weaker sampled contract.
Coalescing and downsampling intentionally discard intermediate samples and require
a separate declared policy; they are not invisible transport optimisations.

Retain unresolved gateway records. Prune resolved identity evidence only under a
provable replay horizon or a durable per-device resolved-prefix/exception scheme
that can distinguish old retries from new samples. Otherwise stop at capacity.
Do not claim exact-content duplicate verification for a pruned reading without
retained comparison evidence; if required, retain it or reject for reconciliation.
The device acceptance cursor must never skip an earlier sample without durable
gateway acceptance; the separate ZooGlass publication cursor must never skip an
earlier unresolved target outcome.

`maxStreams` counts lifetime source/epoch/entity tuples, including retired devices
and separate heartbeat/sensor domains. Removing a device from an inventory does
not reclaim its stream. Schema and unit changes need explicit versioned translation;
keep pending bytes immutable. Validate ranges and identity without silently repairing
bad sensor values. Device removal or a sensor fault is explicit application status,
not automatic deletion of view values. Full-history analytics belongs in an
appropriate history store; ZooGlass history here is bounded.

The local worker uses the [protected operator listener](../../../zooglass/docs/protected-deployment.md).
Expose only the authenticated device-facing transport, never that operator port.
Keep credentials out of publications/logs. Report device acceptance, pending delivery,
oldest measurement, missing/lost ranges and ZooGlass outcomes separately.

## Support candidates and evidence

A device-envelope recipe could standardise identity, units, clock quality and durable
counter expectations. A gateway example could add bounded durable acceptance,
identity/content checks, explicit application receipts and replay handling. Reuse
the proposed publication client for immutable retry and target policies. Device
firmware persistence and product loss policy remain outside that library.

Compare one durable-counter device example with an explicitly lossy observation
profile before selecting a protocol. Boot-lineage mapping is a larger separate
candidate; no generic normaliser can invent missing source order or identity.

Verification needs a prepared ZooGlass JAR, a controlled device emulator and the
selected transport/client with its real acknowledgement behaviour. Check independent
sample IDs, buffer/inbox records, application receipts and views. Cover reboot after
sample persistence; lost acceptance receipt and device cursor restart; acceptance of 41 while 40 waits
for unavailable ZooGlass; ordered gateway restart; unauthenticated or mismatched
application receipt; lost ZooGlass receipt; concurrent duplicates;
identity conflict; offline backlog before new data; out-of-order arrival; reset
counter; clock rollback; device impersonation; retained-message reconnect; transport
expiry; buffer/history/stream limits; schema/unit changes; and journal/target rollback.
For finite history, verify max+1 rejects the whole publication, leaves latest and
history unchanged and retains pending work. Test capacity stops without silently
losing accepted readings and distinguish
transport acknowledgement from application durability. Real device persistence
must be qualified separately from an emulator. None of these combined tests has
run for this proposal.
