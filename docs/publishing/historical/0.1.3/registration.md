# Add a view in embedded 0.1.3

This API is available in 0.1.3 only among these historical editions. It is absent
from 0.1.0–0.1.2. The sources below are those in the [order tutorial](../common/tutorial.md).

`registerView` adds one expanded view definition over sources already declared at
startup. For the quick start's `payments` source:

```java
var registration = runtime.registerView("""
    {"id":"payment-summary","fields":{
      "payment":{"sourceId":"payments","type":"payment","mode":"latestBySequence"}}}
    """);
```

`REGISTERED` installs the definition. `UNCHANGED` means the same normalised definition
already exists. `CONFLICT` means the ID belongs to a different valid definition.
Invalid input throws `EmbeddedConfigurationException` and leaves the healthy runtime
usable. Registration does not add sources, edit definitions or remove views.
Use entity mapping rather than creating a view definition for each entity.

The new view receives subsequent publications only. Retained retries do not backfill
it. Existing source progress and identity floors still apply. If a precise cutover
matters, hold affected input until registration or recovery completes.

For SQLite, the host application owns a durable configuration catalogue:

1. Retain the compatible startup catalogue and durably record the validated pending
   addition before calling `registerView`.
2. After success, durably promote the expanded catalogue before clearing the pending
   intent. Serialize catalogue changes in the application.
3. After an uncertain failure, reopen with the compatible catalogue plus the validated
   addition, then retry registration. Reopen may complete the intended addition even
   if the earlier call did not commit.

Do not overwrite the last compatible catalogue with an invalid or conflicting
addition. Reopening an old catalogue after a committed registration is refused.
The application's catalogue and ZooGlass's database are separate transactions.
Registration holds the runtime monitor and SQLite may validate retained state, so
treat it as an occasional configuration operation and bound the catalogue yourself.

The [registration walkthrough](../../../../examples/embedded-registration/README.md)
executes pending-intent recovery across separate JVMs. The
[registration contract](../../../../docs/design/embedded-view-registration.md) explains
normalisation, ordering and recovery in detail.
