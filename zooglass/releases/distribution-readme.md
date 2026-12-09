# ZooGlass {{version}} service

This archive contains the executable service, two runnable examples and third-party
material. Java 25 runs the service. Node 26 is needed only for the example client.
No Maven installation or source checkout is needed.

## Verify the download

The release provides `SHA256SUMS`, its detached signature `SHA256SUMS.asc`, and a
public signing key. Check the key fingerprint against the published release identity
through a trusted channel, verify the signature, then check the downloaded files:

```sh
gpg --verify SHA256SUMS.asc SHA256SUMS
sha256sum --check SHA256SUMS
```

On macOS use `shasum -a 256 --check SHA256SUMS`. The checksums cover the standalone
JAR, this ZIP and the distribution manifest, all placed together in the download
directory. Download all three if using the complete check command. The key must
already be imported into your verification keyring. A checksum match alone does
not establish publisher identity. Unsigned preparation output is a candidate, not
a public release; it does not contain a signature or establish release approval.

## Run the Orders example

Extract the ZIP and open a terminal in its `zooglass-{{version}}` directory. In one
terminal, start the service with the example configuration:

```sh
java --enable-native-access=ALL-UNNAMED -jar zooglass-{{version}}.jar \
  --server.address=127.0.0.1 --server.port=8080 \
  --zooglass.config="file:$PWD/examples/orders-memory.json"
```

In PowerShell, replace the configuration argument with
`--zooglass.config="file:$((Get-Location).Path)/examples/orders-memory.json"` and
put the command on one line. The example is unauthenticated and bound to loopback;
keep it local. Application deployments need a reviewed access/deployment policy.

In another terminal in the same directory:

```sh
curl --fail http://127.0.0.1:8080/actuator/health
node examples/run-example.mjs orders
```

Run the client after health reports `UP`. It publishes orders, payments and courier
updates through the actual WebSocket interface, checks receipts and reads HTTP
snapshots. Order data is withheld until payment arrives, payment identity maps to
the order, and the primary courier wins over a backup with a higher sequence.
The client prints the verified final view. Freshness changes with time; it does not
remove the delivery value. This is a bounded walkthrough, not a load test.

Stop with Ctrl-C and wait for the process to exit. Memory state disappears on stop;
start a fresh process before repeating the complete Orders example.

## Run the persistent Sales example

Stop the previous process before reusing port 8080. Create an empty `state` directory
beside `examples`, then start:

```sh
mkdir state
java --enable-native-access=ALL-UNNAMED -jar zooglass-{{version}}.jar \
  --server.address=127.0.0.1 --server.port=8080 \
  --zooglass.config="file:$PWD/examples/sales-sqlite.json" \
  --zooglass.database="$PWD/state/sales.sqlite"
```

PowerShell uses the same one-line command with `$((Get-Location).Path)` in place
of `$PWD` for both absolute file paths. Wait for health, then run:

```sh
node examples/run-example.mjs sales
```

The client creates, corrects and withdraws facts and checks that the retained total
is 5. Stop cleanly, restart with the same configuration and database, wait for health,
then run `node examples/run-example.mjs sales-restart`. This checks recovered state
and the retained duplicate receipt. Use a new empty database for a fresh walkthrough.
One service process owns the SQLite file. Do not delete or copy live database/WAL
files as a substitute for an established backup procedure.

The client accepts a different base URL as its final argument. Service logs go to
the terminal; startup/configuration failures appear there. Stop the old process
before changing ports or configuration. These examples demonstrate specific
behaviour, not production sizing, HA, security or complete recovery qualification.

## Documentation and contents

Versioned manual: https://zooglass.io/documentation/{{version}}/service/
Release source and notes: https://github.com/sproates/zooglass/releases/tag/v{{version}}
These destinations become available with the completed public release. During
unsigned preparation, the version's manual and release may still be pending.

`LICENSE` applies to ZooGlass. `third-party/inventory.json` identifies packaged
components and the origins/hashes of extracted or supplementary texts. The original
dependency JARs remain intact inside the executable. `candidate.json` records source
and artifact provenance; its unsigned status is not a substitute for release evidence.
