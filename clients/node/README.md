# ZooGlass Node publication client

A repository-local Node 26 client for ordinary publications to a protected,
standalone ZooGlass operator listener. It validates original JSON, sends those exact
bytes, interprets receipts and retries ambiguous transport failures within finite
limits. It has no disk store or background queue. The application owns durable
intent, sequence allocation, required-target policy and recovery decisions.

The separate [durable order outbox](../../examples/order-outbox/README.md) demonstrates
application transactions and crash recovery; its delivery is under review. This package is private;
it is not published to npm. HA, remote/TLS endpoints, browser use, facts, progress
and retirement commands are outside this client profile.

## Prepare and use

From the repository root:

```sh
npm ci --prefix clients/node
npm run build --prefix clients/node
npm test --prefix clients/node
```

Workbench uses `npm run prepare:client` after its own `npm ci`. This explicit build
also works when npm lifecycle scripts are disabled. Repository consumers with the
local dependency installed import `@zooglass/node`; a standalone script at the
repository root can import `./clients/node/dist/index.js`.

```js
import {
  preparePublication,
  createProducer,
  assessRequiredTargets,
} from "./clients/node/dist/index.js";

const publication = preparePublication(originalOutboxBytes);
const producer = createProducer({
  origin: process.env.ZOOGLASS_OPERATOR_ORIGIN,
  bearer: process.env.ZOOGLASS_OPERATOR_TOKEN,
});
try {
  const result = await producer.deliver(publication);
  if (result.kind === "receipt") {
    const targets = assessRequiredTargets(result.receipt, [
      { viewId: "orders", entityId: "order-1", field: "status" },
    ]);
    if (result.receipt.durable && targets.status === "passed") {
      // Commit the receipt and delivered state in the application's database.
    }
  }
  // Preserve unresolved or policy-failing intent for explicit recovery.
} finally {
  producer.close();
}
```

`originalOutboxBytes` must be an ordinary six-field JSON envelope containing
`sourceId`, `epoch`, `sourceEntityId`, `publicationSequence`, `type` and an object
`payload`. Preparation preserves whitespace, property order and numeric spelling.
Sequence must be an integral token from 1 to 9007199254740991; `1.0` and `1e0` are
rejected. Duplicate keys, invalid Unicode and extra envelope fields are rejected.
The returned bytes and identity are immutable. After restart, prepare the persisted
original bytes again, using the same limit configuration.

## Delivery and receipt policy

Configure exactly `http://127.0.0.1:<port>`, with no path or query. The bearer token
must meet ZooGlass's operator rules: 32–4096 characters using its token alphabet.
The client derives `/events`, refuses redirects and unsupported WebSocket protocols,
and sends no browser Origin header. Credential values never appear in result reasons.

Defaults are 64 KiB publication, 1 MiB receipt, three attempts, a five-second attempt
and a 30-second episode. Retries wait 250 then 500 ms. Settings may narrow attempts
and time bounds; either byte budget may be configured up to 16 MiB. Both original
publication bytes and canonical JSON allocation must fit the publication budget.
The shared parser additionally limits nesting to 64 containers and expanded decimals
to 4096 digits. These are bounded-input limits, not a JavaScript heap guarantee.

Each producer admits one active delivery. A concurrent call, invalid settings or
unprepared input fails before sending. `close()` is terminal and idempotent. An
already-aborted signal or closed producer returns unresolved with no send. After a
possible send, `mayHaveSent` stays true even if a later attempt fails or is cancelled.
No cancellation promises rollback. Each attempt closes its socket and ignores late
callbacks. Absolute monotonic deadlines apply before sending and after receipt parsing.

A `receipt` result contains correlated evidence, not a decision to discard an outbox
row. `committed/sqlite` and `duplicate/alreadyCommitted` establish durable admission
under this standalone deployment contract. Memory outcomes do not. Versions are
exact decimal strings; sequence is a safe integer. Rejected publications and rejected
targets remain visible. Valid correlated rejections stop automatic retries.

`assessRequiredTargets` requires a nonempty explicit list of view/entity/field triples.
It returns `passed`, `failed` or `unknown` with each requirement's outcome. Acceptance
does not require that a field changed. Legacy duplicate receipts with null or missing
target/field evidence remain unknown. The decoder admits the documented receipt
shape only, rejecting extra properties, unknown status/reason pairs and contradictory
outcomes. It never invents missing evidence.

Unresolved results retain the publication, safe reason, attempt count and uncertainty.
Network loss, timeout and validated processing failure may retry within the episode.
Malformed, oversized or mismatched replies, access refusal and protocol violations
stop automatic attempts. A last validated processing-failure receipt is diagnostic.
The client never initiates another episode or chooses a new sequence automatically.

## Verification and evidence

Package tests use controlled loopback servers for lost replies, protocol failures,
access refusal, deadlines, cancellation and exact-byte retries. Workbench's
`test/node-publication-client.test.ts` uses a prepared service JAR and protected
SQLite/memory listeners to check admission, duplicate/conflict receipts, required
fields, access refusal, SQLite restart and a reply dropped after observed commit.
Snapshots independently retain an integer above JavaScript's safe-number range.
Tests never build Java. The durable application transaction and crash-before-save
proof belong to the forthcoming outbox example.

Workbench's JSON compatibility module and timeline share the same `Decimal` class.
The internal parser subpath is not a supported application API. HA preparation seals
source/manifests/runtime; timeline identity hashes its executed parser and forwarder.
The performance campaign seals this entire local package tree, including installed
build dependencies. Changed inputs invalidate strict evidence identity or campaign
resume; historical evidence is not rewritten.

## Source map

```mermaid
flowchart LR
  api["index.ts"] -->|prepare immutable bytes| publication["publication.ts"]
  api -->|create bounded producer| producer["producer.ts"]
  api -->|assess required fields| receipt["receipt.ts"]
  producer -->|one owned attempt| transport["transport.ts"]
  transport -->|correlate and validate reply| receipt
  receipt -->|exact JSON values| parser["lossless.ts"]
  publication -->|bounded preparation| parser
  compatibility["workbench/src/json/lossless.ts"] -->|same Decimal constructor| parser
```

The [accepted contract](../../docs/design/integrations/publication-client.md) describes
the full client/outbox delivery, including the remaining application responsibilities.
