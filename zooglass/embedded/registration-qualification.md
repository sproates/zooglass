# Embedded view registration qualification

The registration API was delivered in PR #307 and qualified in PR #308. It is
published in embedded 0.1.3, with all eleven public consumer checks passing.
This report retains the development qualification evidence; the
[0.1.3 release notes](release-notes-0.1.3.md) describe release qualification.

## Behaviour and recovery

The final qualification adds 23 passing Java cases:

- Thirteen controlled concurrency cases cover competing registrations, publication
  before and after installation, subscription baselines, and close admission in
  memory and SQLite. Latches and observed monitor contention establish ordering;
  elapsed time is only a failure bound.
- Four child-process cases stop after saving desired configuration, before SQLite
  commit, after commit, and after registration returns. The parent inspects the
  stored configuration before reopening. Expanded configuration recovers the
  intended view while preserving old data and duplicate receipts.
- Two cases compare embedded results with the actual service's HTTP registration
  and socket publication interfaces, including invalid definitions, conflicts,
  empty initial snapshots and subsequent updates.
- Two cases register fact views after advancing progress, then verify corrections,
  independent views and retirement in memory and SQLite.
- Two bounded SQLite cost observations verify registration and a queued publication
  at 100 and 1,000 initial retained rows.

These supplement the API slice's 267 passing focused Java checks. Those earlier
checks cover parsing, normalized equality, priority ordering, subscriptions,
progress, retention, lazy expiry and operational failures; they were not rerun
solely to produce this report.

The [ordinary Java application](../../examples/embedded-registration/README.md)
uses only the public API. Separate create and reopen JVMs demonstrate an accepted
pending addition recovered from application-owned intent. It checks the recovered
snapshot before retrying input. Existing directories are refused on creation.

All 11 prepared-artifact checks pass, including the new application and stale-class
and stale-source rejection. The preparation step builds explicitly; verification
never builds. The remote-consumer and publication tooling suites pass 24 checks.

Process termination is not a power-loss or filesystem durability qualification.
The example deliberately leaves catalogue promotion to its host application.

## Compatibility with 0.1.2

The frozen baseline was extracted from the release-index-pinned archive and its
closed inventory was verified before and after use:

| Evidence | SHA-256 |
| --- | --- |
| Baseline archive | `0de0008fe62ef802be937a0ffe73f7b751d2d6770ac5d77b6680648844e9925d` |
| Baseline manifest | `cc135a509e88b13e0130ed348fee9e9e5538f6db9512918ad0c53dcba3865a5d` |
| Development library tested | `bca1405fc00214fb8634fbd61e6a276dce8bc3d7f15ca6d93096b8665ce02514` |

The API inventory has exactly two additions: `ViewRegistrationResult` and
`EmbeddedRuntime.registerView(String)`. Removing those additions leaves the frozen
API inventory unchanged. The unchanged frozen consumer bytecode and separately
recompiled frozen consumer source both pass against the development library, using
copies of the released SQLite fixture. Both advance snapshot version 7 to 13 with
all independent assertions passing; the original baseline remains unchanged.

These hashes record the development compatibility check; the
[0.1.3 evidence index](releases/0.1.3.json) records the release provenance and checks.
The [release compatibility gate](compatibility.md) now classifies precisely this
0.1.2-to-0.1.3 addition. It still requires unchanged prior declarations and dependency
bytes, and reruns the frozen binary and separately compiled consumer on store copies.

## Bounded cost observation

Observed on 9 December 2026: Apple M5 Pro, macOS 26.5, Homebrew OpenJDK
25.0.5.0.2. Each fixture starts with one latest-value view and 100 or 1,000 retained
rows/streams, then adds three views sequentially. The first sample is included;
there is no separate warm-up. Stream limit is 2,000, identity window 10 and history
limit 3.

| Initial rows | Sample | Registration (ms) | Queued publication completion (ms) |
| ---: | ---: | ---: | ---: |
| 100 | 1 | 13.737 | 14.419 |
| 100 | 2 | 9.221 | 10.163 |
| 100 | 3 | 8.941 | 11.156 |
| 1,000 | 1 | 34.768 | 36.342 |
| 1,000 | 2 | 26.045 | 27.536 |
| 1,000 | 3 | 23.958 | 25.333 |

Registration includes result-check overhead. Queued publication completion is
measured from registration start and includes scheduling and publication work;
it is not pure monitor wait. There are no timing assertions or performance gates.
These small local observations support occasional configuration changes at the
tested sizes, not a throughput guarantee or an extrapolation to large stores.
SQLite registration rereads retained state under the coordinator monitor.

The supported operation remains add-only against existing sources. The host owns
its desired catalogue and ingress cutover. This qualification does not add view
replacement, removal, backfill, HA registration or timeline-simulator coverage.
