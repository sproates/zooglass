# Run your first service view

ZooGlass maintains a view as independent sources contribute information. In this
walkthrough an order, its payment and two couriers contribute to one order summary.
The configuration decides when that summary becomes visible and which courier to
trust. Your application sends publications and reads the resulting view.

These instructions describe the {{version}} service distribution. Use that version's
published archive; when reviewing an unpublished candidate, use its prepared
archive. You need Java 25, Node 26 for the example client, and `curl`. The service
itself needs only Java. Commands below use a POSIX shell; PowerShell alternatives
are noted where paths differ.

## Install the distribution

For a published edition, obtain the service ZIP, standalone JAR, distribution
manifest, `SHA256SUMS` and its signature from that version's GitHub release. Use the
version selected in Documentation, rather than substituting the newest release.
Import the release signing key after checking its fingerprint through a trusted
channel, then verify the signature and downloaded bytes:

```sh
gpg --verify SHA256SUMS.asc SHA256SUMS
sha256sum --check SHA256SUMS
```

On macOS use `shasum -a 256 --check SHA256SUMS`. The checksum file covers the ZIP,
standalone JAR and distribution manifest, so keep all three beside it for this
command. A hash match detects changed bytes; the verified signing identity establishes
who signed them. An unsigned preview candidate cannot pass the release-signature
step and must not be treated as a published release.

Extract `zooglass-{{version}}-service.zip` and open a terminal in its `zooglass-{{version}}`
directory. It contains the executable JAR, examples, licence and third-party notices.
No source checkout, Maven installation or build is required.

## Understand the example

Open `examples/orders-memory.json`. Four sources are declared with epoch `run`:
`orders`, `payments`, `courier-primary` and `courier-backup`. An epoch identifies a
source's sequence namespace; keep it stable when retrying a publication.

The `order-summary` view has three fields:

| Field      | Input                              | Behaviour                                                                |
| ---------- | ---------------------------------- | ------------------------------------------------------------------------ |
| `order`    | `orders`, event type `updated`     | Keep the highest publication sequence.                                   |
| `payment`  | `payments`, event type `updated`   | Map `payment-9` to `order-42`, then keep the highest sequence.           |
| `delivery` | Both couriers, event type `status` | Prefer the primary courier; compare sequence numbers within each source. |

The view requires contributions to both `order` and `payment` before exposing data.
A delivered order alone therefore produces an empty view with waiting status. Once
payment arrives, the view exposes both fields. Courier information is optional.
Its receipt-age setting marks freshness after 30 seconds without a new receipt;
staleness does not remove the delivery value.

## Check and start

Check the configuration before opening the service:

```sh
java -jar zooglass-{{version}}.jar config check examples/orders-memory.json
```

Exit 0 means the configuration is valid. This checks the document, not whether a
port is free or an existing database is compatible. `config explain` with the same
filename shows effective settings and defaults. The [configuration tools](../configuration-inspection.md)
explain authored templates and explicit expansion into runtime JSON.

Start the service in this terminal:

```sh
java --enable-native-access=ALL-UNNAMED -jar zooglass-{{version}}.jar \
  --server.address=127.0.0.1 --server.port=8080 \
  --zooglass.config="file:$PWD/examples/orders-memory.json"
```

In PowerShell, use a single line and replace the last argument with
`--zooglass.config="file:$((Get-Location).Path)/examples/orders-memory.json"`.
This example uses unauthenticated access on loopback. Keep it local; use the
[protected deployment guide](../protected-deployment.md) before serving other users.

In a second terminal in the extracted directory, check readiness:

```sh
curl --fail http://127.0.0.1:8080/actuator/health
```

Wait for `status` to be `UP`. A running process alone does not prove readiness.
If startup exits, inspect its output and correct the configuration, Java version or
port conflict before retrying.

## Publish and read

Run the supplied client:

```sh
node examples/run-example.mjs orders
```

The client connects to `/events`, publishes the order and verifies that the view is
still waiting. It publishes the payment, then backup and primary courier updates.
It checks receipts, mapping and courier selection, and retries the original order
to verify a duplicate receipt. It prints the final snapshot and exits successfully
only if those assertions pass.

Read the snapshot yourself:

```sh
curl --fail 'http://127.0.0.1:8080/views?viewId=order-summary&entityId=order-42'
```

Its `data` contains:

```json
{
  "order": { "state": "placed" },
  "payment": { "state": "paid" },
  "delivery": { "state": "delivered" }
}
```

The surrounding snapshot includes its version, source provenance and status.
`provenance.payment.sourceEntityId` is `payment-9`; the selected delivery source is
`courier-primary`, even though the backup supplied sequence 900 and the primary
supplied sequence 2. Those numbers belong to different sources, so priority decides
between them. [Publication ingestion](../publications.md) describes the envelope,
receipt outcomes and how to build your own producer.

## Stop and repeat

Press Ctrl-C in the service terminal and wait for the process to exit. Memory
storage loses its state when the process stops. Start a fresh process before
repeating this complete example: its assertions expect an empty view and new
publication identities.

For state that survives a restart, continue with [running and recovering the service](operations.md).
The [configuration reference](../configuration.md) explains the choices behind
these examples, including limits, ordering, required contributions and freshness.

To connect your application, continue with [event sources](sources.md) and
[using the browser client](browser-client.md) or [handling WebSocket messages directly](browser.md).
