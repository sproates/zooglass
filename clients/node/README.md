# ZooGlass Node client foundation

This repository-local package currently provides the shared bounded exact-JSON
implementation used by Workbench. The [publication client contract](../../docs/design/integrations/publication-client.md)
is accepted design; the publication API and outbox example are not implemented yet.
There is no root SDK export or public registry release in this increment.

Use Node 26. From this directory run `npm ci`, `npm run build`, then `npm test`.
After `npm ci` in Workbench, run `npm run prepare:client` to install and build
this local dependency. CI runs that explicit step before tests and compilation,
including when npm lifecycle scripts are disabled.
Workbench's existing JSON imports forward to this package so all callers share
one `Decimal` constructor. The internal subpath is not a supported application API.

The parser implementation is moved without semantic changes. Its existing limits
remain 16 MiB of raw/canonical JSON, 64 nested containers and 4,096 expanded decimal
digits. Callers may narrow the canonical allocation budget. Exact decimals retain
their value, not their original lexical spelling; publication admission will need
a separate original-token check under the accepted design.

Build output is ignored by Git. Source, manifests and executed output are covered
by current HA preparation; timeline identity includes the resolved parser bytes.
Old timeline evidence will correctly fail strict identity comparison after this
move. Historical evidence and its format-1 HA audit inventory remain unchanged.
The [resumable performance campaign](../../workbench/docs/performance-campaign.md)
includes this entire package directory in its installed-dependency hash.

## Source map

```mermaid
flowchart LR
    compatibility["workbench/src/json/lossless.ts"] -->|forward exact JSON types| parser["clients/node/src/lossless.ts"]
    timeline["workbench/src/timeline/json.ts"] -->|compatibility import| compatibility
    manifest["workbench/src/timeline/manifest.ts"] -->|hash executed parser| parser
    fixture["workbench/src/ha-fixture/client-package.ts"] -->|stage built package for isolated sidecar| parser
    prepared["workbench/src/ha-cases/prepared.ts"] -->|seal package source and runtime| parser
    campaign["workbench/src/benchmark/campaign/identity.ts"] -->|hash repository-local package tree| parser
```
