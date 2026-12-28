# Add ZooGlass to a Java application

This recipe covers the published embedded **0.1.0** API: Java 25 on the ordinary
classpath, static configuration, memory or exclusively owned local SQLite, and
bounded disconnect-on-overflow delivery. Use the [API and lifecycle guide](README.md)
for the complete supported profile.

## Start with the released library

Add this dependency to your application's Maven POM:

```xml
<dependency>
  <groupId>io.zooglass</groupId>
  <artifactId>zooglass-embedded</artifactId>
  <version>0.1.0</version>
</dependency>
```

Maven Central supplies the library and its dependencies. You don't need to build
ZooGlass or start its service. The [package Javadoc](https://javadoc.io/doc/io.zooglass/zooglass-embedded/0.1.0/)
contains a complete memory example. The [orders walkthrough](../../examples/embedded-orders/README.md)
compiles against the release and exercises SQLite, mapping, receipts and restart.
The [progress](../../examples/embedded-progress/README.md) and
[facts](../../examples/embedded-facts/README.md) examples also default to 0.1.0.

The examples' Jackson dependency is for parsing input and snapshots. Choose a
logging provider in your host application if you need runtime logs; the library
doesn't install one. Native SQLite access uses the JVM option shown in the examples.

## Check how your events fit

Establish the source identity and sequence contract before writing configuration.
An identity combines source, stable epoch, original source entity and publication
sequence. Keep that identity and the original content on retry. Don't assign a new
sequence to disguise an old delivery or change the epoch on each application restart.
A broker-wide offset isn't automatically a contiguous per-entity sequence.

| Relationship between source and view IDs | Configuration choice |
| --- | --- |
| Sources already identify the same business entity | Use `envelopeEntity` (the default). |
| Different source IDs have a known, fixed correspondence | Supply `lookupEntity.keys` before opening the runtime. |
| The correspondence is first discovered inside arbitrary event payloads | There is no payload-derived resolver or live mapping-edit API in this profile. Resolve the integration design before implementation. |

For example, `payment-500` can map to `order-100` through a fixed catalogue.
Two payment keys from the **same source cannot map to one order**, because that
would combine independent sequence domains. Different sources can contribute to
the same order. Mappings use exact strings and remain part of the static view
contract across SQLite restart. Don't replace payment identity with order identity
without establishing a valid sequence and retry contract for that new stream.
See [entity mapping](../docs/publications.md#map-source-keys-to-view-entities) and the
[SQLite configuration compatibility rules](../docs/sqlite-storage.md).

## Choose what the view means

The [orders configuration](../../examples/embedded-orders/configuration.json) is a
complete starting point. Adapt its policies to the feed rather than just renaming
its fields:

- `latestBySequence` suits complete replacement values with an ordered source
  sequence. Older arrivals can be accepted without changing the selected value.
  It doesn't add deltas together. Use [fact strategies](../docs/fact-collections.md)
  when the model needs independently identified facts, corrections or exact sums.
- `requireContributions` hides the view's data until the named fields contribute.
  `ready` means that requirement is satisfied, not that payment is verified or a
  business transaction is complete. Without this policy, partial data can be visible.
- Progress, freshness and readiness answer different questions. Configure
  [contiguous tracking](../docs/source-progress.md) only for a per-entity contiguous
  source; a watermark promises no new inputs through that sequence. Configure
  receipt-age freshness only when time since contribution change is meaningful.
- Choose finite stream, identity-retention, history and pending-entity limits.
  `identityWindow` bounds a sequence range, not the last N arrivals; retries below
  its floor are rejected. Queue limits don't bound retained state or caller payloads.
  The application also needs input-size and admission limits.

Use the [configuration reference](../docs/configuration.md) for the complete JSON
contract. Open with matching `storage` and `EmbeddedOptions.memory(...)` or
`EmbeddedOptions.sqlite(...)`. Invalid configuration fails before storage opens.
SQLite needs an application-owned local file and a single runtime owner. Memory
loses state and duplicate evidence when the runtime is recreated.

## Decide whether to acknowledge

First define which view/entity/field outcomes your handler requires. Inspect those
outcomes as well as the top-level receipt. A durable identity commit can contain
rejected contributions, or no matching views at all. Accepted input doesn't need
to change a field or make a summary ready to be successfully processed.

| Observed outcome | Handler decision |
| --- | --- |
| SQLite `committed`, or retained `duplicate` / `alreadyCommitted`, with all required target and field outcomes accepted | May acknowledge that input under the application's processing contract. Verify expected view IDs, canonical entities and fields; an empty list isn't success by default. |
| Memory `applied`, or its retained duplicate | Only an in-memory processing acknowledgement. It isn't evidence of durable recovery after restart. |
| Commit or duplicate containing a rejected required target/field | Apply an explicit rejection policy, such as durable quarantine before advancing the checkpoint. Retrying a retained identity returns its original outcomes; it won't repair the rejected contribution. |
| Whole-publication rejection due to capacity | Keep the original input and resolve the named limit before retry. Don't acknowledge or busy-loop. |
| Invalid input, wrong source/epoch, identity conflict or `outsideRetention` | Stop or quarantine under the application's policy. Investigate contract/configuration errors; don't change identity merely to force acceptance. |
| Historical `targets` or `fields` absent, or an unknown outcome | Insufficient evidence to acknowledge. Escalate or reconcile explicitly; repeated retries cannot recreate missing historical outcome detail. |
| `RuntimeUnavailableException` | The publication may have committed. Stop admission, close and reopen the same SQLite store with compatible configuration, then retry the original identity and content. |

Embedded processing failures throw an exception; don't wait for a network-style
`failed` receipt. `RuntimeClosedException` means this handle can't accept work.
Let the application owner decide whether to reopen or shut down, retaining any
unacknowledged event. Memory recovery cannot supply SQLite's durable guarantees.

Quarantine means preserving the original input and reason in an application-owned
durable workflow before advancing its checkpoint. Returning a disposition enum
alone doesn't do that. ZooGlass does not share a transaction with the application's
database or broker; a crash between its commit and your checkpoint must be handled
by retrying the original event within the retained identity window.

The [publication contract](../docs/publications.md#send-a-publication) defines the detailed
outcomes. Progress and retirement controls have their own retry rules in the
[API guide](README.md); don't apply publication receipt rules to those controls.

## Read, close and verify

Use try-with-resources for the runtime and any subscriptions. Snapshot calls return
an immutable JSON envelope: inspect `status` and `data`, preserving exact numbers
when decoding. Unknown views return an empty optional; known views have a
version-zero baseline even before an entity receives input. That baseline isn't
proof that a business entity exists.

Pull subscriptions start with the current snapshot and use a bounded queue. The
application supplies its reader thread. After overflow, reopen a subscription for
current state; this does not replay missed changes. See [subscription ownership](README.md#consume-live-snapshots).

Before connecting a real feed, test your configuration and handler together:

- Required contributions missing, arriving in either order, and belonging to
  separate entities; mapped and unmapped source IDs.
- Same-identity retries, conflicting content, reordered replacements and retries
  beyond retention, checking receipts as well as view values.
- SQLite close/reopen with unchanged configuration and original-event retries.
- The handler's capacity, quarantine and uncertain-outcome recovery paths, including
  the gap between ZooGlass commit and upstream checkpoint.

The walkthroughs give executable examples, but aren't a substitute for the host
application's own crash, checkpoint and operational tests.

## Process every public revision

For a worker that must catch up on intermediate changes after a disconnect,
see [durable view output](durable-output.md). This unreleased option binds one
serial worker to one fixed SQLite view. Choose it when creating a new store.
An ordinary subscription continues to recover current state.

## Register a view after startup

`registerView` is available from embedded 0.1.3. It adds a view while the
existing runtime continues to own its state.

Submit one expanded view object over sources already configured at startup:

```java
ViewRegistrationResult result = runtime.registerView("""
    {"id":"payment-summary","fields":{
      "payment":{"sourceId":"payments","type":"payment","mode":"latestBySequence"}}}
    """);
```

`REGISTERED` installs a new definition. `UNCHANGED` means the same normalized
definition exists; `CONFLICT` means that ID belongs to a different valid definition.
Invalid input throws `EmbeddedConfigurationException` without disabling the runtime.
Definitions cannot be edited or removed. Sources and existing entity mappings remain
fixed. Use entity mapping rather than creating a view definition per entity.

Registration does not replay earlier publications. Subscribe after registering, then
send new inputs. Existing source watermarks, identity-retention floors and duplicate
rules still apply; baseline status can already reflect retained source progress.
If no input may fall before the new view takes effect, the application must hold
that input until registration or recovery finishes.

For SQLite, retain a compatible startup catalogue and durably record a pending
addition before registering it. On success, durably promote the expanded catalogue
before clearing the intent. Invalid/conflicting additions must not overwrite the
last compatible catalogue. After an uncertain processing failure, close and reopen
with the compatible catalogue plus the validated addition, then retry registration.
Reopening may complete that addition even if the earlier call never committed.
Opening the old catalogue after a committed addition is refused. The application
must serialize catalogue changes; its configuration file and ZooGlass are not one
transaction.

Registration holds the runtime monitor and SQLite may validate retained state. Treat
it as an occasional configuration operation, with application-owned catalogue limits.
The [registration design](../../docs/design/embedded-view-registration.md) defines
recovery and concurrency; the [qualification record](registration-qualification.md)
describes the checked cases and measured costs.


The [registration walkthrough](../../examples/embedded-registration/README.md)
executes this pending-intent recovery in two separate Java processes. Its own Maven
project can compile against the released library using the documented version
override. Contributor preparation and verification remain separate commands.
