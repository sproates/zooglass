# Read every public revision of a view

**Unreleased.** This guide covers the development library. The published
0.1.5 library and the standalone service have no durable output reader.

An order can move from held to reserved and back to held while a worker is
offline. A live subscription catches up to the latest state. A durable feed
keeps both changes until the worker acknowledges them. Use it when missing
the reservation would matter.

## Create once

Use a new local SQLite file for one trusted Java owner and one named, serial
consumer. The consumer can see **all entities** of the view. This example
uses one field so you can try it with a single publication.

```java
String configuration = """
    {"contractVersion":2,"storage":"sqlite","maxStreams":100,
     "identityWindow":50,"maxHistoryEntries":10,
     "sources":[{"id":"inventory","epoch":"v1"}],
     "views":[{"id":"orders","fields":{"stock":{
       "sourceId":"inventory","type":"updated","mode":"latestBySequence"}}}]}
    """;
var storage = EmbeddedOptions.sqlite(Path.of("orders.sqlite"), 4);
var limits = new EmbeddedOutput.Options("fulfilment", 1000, 16_777_216, 65_536);

try (var runtime = EmbeddedRuntime.createWithOutput(configuration, storage, limits)) {
    var feed = runtime.output();
    UUID feedId = feed.status().feedId();
    // Persist feedId independently at the destination before accepting any inputs.
    // Start your application here only once that identity is durable.
}
```

Import `io.zooglass.embedded.*`, `java.nio.file.Path` and `java.util.UUID`.
The four subscription slots are independent of the output budget. The feed
holds up to 1,000 pending changes, 16 MiB in total and 64 KiB per change.
Count the entire encoded envelope, including the snapshot and its status.
Allow extra disk space for indexes, database rows and the SQLite write-ahead log.

You can combine fields from different sources. Use one static view, envelope
entity IDs, untracked sources and one independent `latestBySequence` input per
field. Choose partial publication or [required contributions](../docs/configuration.md).
Timers, facts, progress tracking, live registration and protected storage
are outside this profile. Ordinary stores cannot acquire a feed retroactively.

## Reopen and consume

Keep the original configuration, consumer, limits and independently saved
feed ID. Reopening a missing or mismatched store fails. Never respond by
automatically creating a new one.

```java
try (var runtime = EmbeddedRuntime.reopenWithOutput(configuration, storage, limits, feedId)) {
    var feed = runtime.output();
    var pending = feed.peek();
    if (pending.isPresent()) {
        var change = pending.orElseThrow();
        destination.commitOnce(change.feedId(), change.offset(), change.json());
        feed.acknowledge(change.feedId(), change.offset());
    }
}
```

Keep the owner open for normal publishing and draining. The example handles
one record. Your worker controls polling and retry delays. An empty result
means caught up at that instant. There is no lease. Multiple readers can
observe the same head.

`destination.commitOnce` represents application code. In one destination
transaction, verify the pinned feed and expected offset, store the delivery
key, and apply the snapshot and any associated work. For an already applied
key, verify the saved content before returning success. Stop on gaps or
conflicting content. Only then acknowledge the head in ZooGlass. A process
can die between those transactions, so the destination must tolerate retries.
External effects such as sending a parcel need their own safeguards.

Try the [fulfilment example](../../examples/embedded-fulfilment/README.md).
Its [JDBC transaction](../../examples/embedded-fulfilment/src/main/java/example/Inbox.java)
stores the snapshot and the order review in a second database. The
[recovery tests](../../examples/embedded-fulfilment/qualification.md)
interrupt the worker on both sides of that commit.

The returned JSON is the original format-1 envelope. It contains `format`,
`feedId`, `consumer`, `offset` and `snapshot`. The snapshot includes view
and entity IDs, version, data, provenance, publication sequences and status.
Use an exact-number parser. A waiting snapshot withholds hidden contributions.
Status changes alone can produce revisions. No initial baseline is added.
Offsets start at 1 across all entities, and can differ from view versions.

Acknowledging the head permanently removes that record and releases space.
Repeating an acknowledgement for any positive offset already pruned from
this feed succeeds. A wrong feed ID, a nonpositive offset or a jump ahead
raises `IllegalArgumentException` and leaves the position unchanged.
On `RuntimeUnavailableException`, close the owner, reopen and inspect
`status()`. An acknowledgement whose response was lost may have committed.
Retry with the original key. Never infer success from a missing response.

## When the worker falls behind

Monitor `head`, `tail`, `acknowledged`, `pendingRecords` and `pendingBytes`
through `feed.status()`. An empty feed has a null head. Tail and acknowledged
positions survive a restart. The two refusal counters reset on each open.

| Publication result | What to do |
| --- | --- |
| `rejected / outputFull` | Pause the affected source stream. Drain pending changes and retry the same input. |
| `rejected / outputRecordTooLarge` | Draining cannot help. Correct a contributing source if its contract allows, or reconcile and bootstrap a new feed with larger limits. |
| `committed` or a retained duplicate | Follow the [input receipt rules](integration-guide.md#decide-whether-to-acknowledge). This says nothing about destination completion. |

Neither budget refusal consumes the input identity. Keep its content and
upstream checkpoint unchanged. A retained retry or an input producing no
public revision can still complete at capacity. A small waiting snapshot
may exceed the limit the moment its values become visible.

Do not fork a store or resume an older backup under the same identity. Either
can reuse offsets. Fence the previous writer, reconcile with the destination
and start a new feed. See [storage and recovery](../docs/sqlite-storage.md#output-store).
