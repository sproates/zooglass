# Durable order outbox

This application commits an order update and its publication intent in one local
SQLite transaction. A separate explicit dispatch step sends that saved intent to
ZooGlass. The dispatcher marks the saved intent delivered when the receipt confirms both
durable admission and acceptance of the required target field.

The example uses the [Node publication client](../../clients/node/README.md). It
owns a separate application database; ZooGlass keeps its own store. There is no
cross-database transaction, automatic reconciliation or promise of indefinite
deduplication. This is a single-process, single-threaded local CLI example, locally qualified
on macOS; Linux qualification runs in CI. It is not a general adapter service.

## Run

Use Node 26 and a prepared ZooGlass JAR. From the repository root:

```sh
npm ci --prefix clients/node
npm run build --prefix clients/node
npm ci --prefix examples/order-outbox
```

Start ZooGlass using [protected deployment](../../zooglass/docs/protected-deployment.md),
with this directory's `zooglass.json` as its runtime configuration and a separate
service database. For example, after supplying your TLS/policy properties:

```sh
java -jar zooglass/target/zooglass.jar \
  --spring.config.additional-location=file:/absolute/path/protected.properties \
  --zooglass.config=file:/absolute/path/zooglass/examples/order-outbox/zooglass.json \
  --zooglass.database=/absolute/path/service-state.sqlite
```

The protected properties must set the operator port to `8081`, or change `origin`
in `config.json` before initializing the application. Set `ZOOGLASS_OPERATOR_TOKEN`
to the same operator token, through your environment. Do not put it in the example
configuration or the application database. The source, epoch and view mapping must
match `zooglass.json`.

From `examples/order-outbox/`:

```sh
node src/cli.mjs init "$PWD/application.db" config.json
node src/cli.mjs apply "$PWD/application.db" config.json command.json
node src/cli.mjs inspect "$PWD/application.db" config.json
node src/cli.mjs resume "$PWD/application.db" config.json local-demo-history-1
node src/cli.mjs dispatch "$PWD/application.db" config.json
```

Initialization refuses an existing file and starts paused. `apply` accepts an
immutable command ID, order ID and one of `placed`, `paid`, `shipped`, `cancelled`.
It sets that status; this example does not enforce a fulfilment workflow. For another
update, copy `command.json`, use a new command ID and change the status. Sending the
original command again returns its original result, even after later updates. Reusing
its ID with different content fails. IDs use 1–128 ASCII letters, digits, dots,
underscores or hyphens, starting with a letter or digit.

Each dispatch invocation handles at most the oldest unresolved row. Repeat it
explicitly to drain further pending rows. `inspect` shows original bytes, state and
bounded receipt evidence without changing business/outbox state; opening any command
does update the diagnostic ownership nonce. Configuration files are limited to
16 KiB and command files to 4 KiB, read before database ownership is acquired.

## Recovery is explicit

| State       | Meaning                                                                        | Next action                                                                               |
| ----------- | ------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------- |
| `pending`   | Intent is ready for dispatch or recovery, including explicit retry             | Dispatch the original bytes. A crash-interrupted send can be retried.                     |
| `delivered` | Durable receipt and required target acceptance were saved atomically           | Keep its finite command and publication evidence.                                         |
| `held`      | A bounded episode ended unresolved                                             | Inspect and resolve the cause, then explicitly retry the same row.                        |
| `blocked`   | Receipt/target policy or a terminal protocol/access failure refused completion | Reconcile the cause before any explicit retry. Never assign a new sequence as a shortcut. |

Held and blocked rows stop later rows globally. Restart, polling and `resume` do
not release them. After resolving the cause:

```sh
node src/cli.mjs retry "$PWD/application.db" config.json 1
node src/cli.mjs dispatch "$PWD/application.db" config.json
```

`retry` only releases the oldest held/blocked row and never rewrites its bytes or
policy. If the process dies after ZooGlass commits but before the application saves
the receipt, the row remains pending. The same bytes recover a retained duplicate;
there is no permanent `sending` state to strand it. A failed application receipt
transaction also leaves pending intent. This bounds each episode, not lifetime
attempts across crashes or explicit retries.

Memory receipts, including memory duplicates, fail the durable policy. A durable
receipt with rejected or missing required-field evidence also remains blocked.
Unknown legacy evidence is not acceptance. The persisted policy requires this
order's configured view and field and carries a policy version.

## Ownership and storage continuity

The pinned binding is `better-sqlite3` 13.2.0. It uses SQLite DELETE journalling,
FULL synchronous writes, foreign keys and exclusive locking. A committed, fresh
control nonce acquires the lock before delivery. The same live connection owns
all subsequent transactions; no transaction spans network I/O. The nonce is
diagnostic, not a lease. Process termination releases the OS lock without manual
lock-file deletion. A second process fails promptly, including while the owner is
between transactions. Retry its original command after the first process exits.

Use a regular, single-link file on a local filesystem. Symlinked and hard-linked
application files are refused. Initialize a new database at an unused path. Ordinary commands refuse missing or
foreign databases, and initialization refuses to overwrite an existing file. Do not open the application file
through raw file APIs while this process owns it: POSIX descriptor closure can
release record locks. Do not replace active database files or use network filesystems.
The example guards its own local reopens; it cannot protect against arbitrary code
in the same process or an operator replacing files behind it.

Both application and service histories must be preserved. Before restoring either:

1. Stop every dispatch process externally and wait for exit. Persist a pause first
   when the current application store is available.
2. Restore only while quiescent. An older application backup may contain an unpaused
   flag. Immediately run `pause` against the restored application store before
   allowing any dispatch command.
3. Reconcile both histories, source/epoch, retained publication identities and
   business state. Inspection and unchanged-byte retry cannot repair every mismatch.
4. Only after reconciliation, run `resume` with the configured continuity label.
   This confirms an operator procedure; it is not a server incarnation check.

The stored label and config equality detect accidental configuration changes, not
arbitrary service-store replacement. The one-shot CLI never starts dispatch on
ordinary open, inspection or resume. Keep the stores and credentials restricted to
the application owner.

## Finite bounds

Defaults retain at most 128 commands and 128 lifetime order-stream identities,
with a 16 MiB logical data reservation. Evidence is retained, not pruned. Matching
command duplicates still return their original result at capacity; new identities
are refused. Counters survive business-row deletion and cannot be reused. These
choices deliberately trade availability for unambiguous recovery.

Each command reserves its publication, canonical command/result, policy, repeated
keys, the complete 64 KiB receipt budget and bounded diagnostics before changing
business state. The configured byte limits and client episode settings may only be
narrowed. SQLite file/index/journal allocation is separate from that logical quota;
the main database is also limited to 16,384 pages. A failed write rolls back the
whole application transaction. Exhaustion requires an explicit future archival or
migration design, not deleting command history to accept old IDs as new.

## Verification

```sh
# From the repository root:
npm test --prefix examples/order-outbox
# From workbench/, with the service JAR already prepared:
node --import tsx --test test/order-outbox.test.ts
```

Unit/loopback tests cover atomic rollback, duplicate command results after intervening
updates, capacity, retained counters, ownership across processes and forced process
death, held/blocked recovery, cancellation and paused restore. The protected real
service proof kills the application after a committed receipt but before saving it,
restarts ZooGlass and confirms duplicate recovery without another business update.
It also refuses memory admission and confirms that dispatch stays paused against a
replacement service store. Tests never build Java. These are process-crash tests,
not a power-loss or arbitrary hardware-corruption certification.

## Source map

```mermaid
flowchart LR
  cli["src/cli.mjs"] -->|bounded command and config files| config["src/config.mjs"]
  cli -->|business commands and recovery| store["src/store.mjs"]
  store -->|one retained owned connection| database["src/database.mjs"]
  database -->|application database| sqlite["better-sqlite3 13.2.0"]
  cli -->|one explicit episode| dispatch["src/dispatch.mjs"]
  dispatch -->|original bytes and receipt policy| client["clients/node"]
  dispatch -->|save delivery decision| store
```
