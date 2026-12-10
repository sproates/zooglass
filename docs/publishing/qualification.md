# Current-edition reader qualification

This record covers the 0.1.4 manual content at guide source
`0d088eed0c6c9084c83e2ab84028674cccf08aa1`, documentation
revision 7. It is a qualification of the current preview tutorials and references,
not approval to publish a release or advance latest.

## Reading paths

An independent full-reader review found no remaining actionable issues in these
paths after the publication-reference corrections:

| Reader task | Checked path |
| --- | --- |
| Run a service without building it | Distribution prerequisites and verification, Orders configuration, readiness, publication, snapshot, stop. |
| Retain state | Sales SQLite walkthrough, separate-process restart and duplicate receipt, operating and backup guidance. |
| Connect source systems | Identity and sequence contract, durable receipt policy, Kafka/RabbitMQ ownership and their pinned integration guides. |
| Display a live service view | Subscription baseline, complete updates, disconnect clearing, lower-version restart, protected-hosting responsibilities. |
| Embed in Java | Dependency and Java requirements, complete quick start, memory versus SQLite, receipt decisions and runtime ownership. |
| Consume embedded views | Snapshot/timeout/termination distinctions, bounded subscriptions, application-owned HTTP snapshot example and streaming responsibilities. |
| Select behaviour | Shared JSON schema and strategies, embedded delivery bounds, explicit HA admission, configuration tooling and recovery compatibility. |
| Operate the service | On-site protocol, storage, access-policy, structured logging, PostgreSQL and bounded HA references. |

The edition has 31 profile/topic entries backed by 23 distinct Markdown sources.
Shared references identify their service and embedded entry points. Relevant reader
links stay within the selected edition/profile; contributor source, design and
qualification material remains explicitly pinned to its guide source commit.

## Execution and presentation evidence

The examples were executed against already prepared candidate artifacts. These
checks did not rebuild ZooGlass or download dependencies. Java source-file execution
compiled the example applications against the prepared library.

| Check | Observed result |
| --- | --- |
| Service Orders | Expected waiting and ready data, payment mapping, courier selection and duplicate receipt. |
| Service Sales/restart | Corrected/withdrawn facts, total 5, recovered state and retained `alreadyCommitted` receipt. |
| Exact service browser HTML | Initial baseline, live update, disconnect clearing, lower-version restart and repeated reconnect. |
| Exact embedded quick-start Java | Memory application, SQLite commit and a separate JVM returning retained duplicate receipts. |
| Exact embedded HTTP Java/HTML | Snapshot content, 404/405 responses, no-store, browser rendering/failure clearing and orderly application shutdown. |
| Seven embedded profile checks | Coalescing and out-of-range queues refused; corrected Orders, fact configuration and maximum admitted queue bounds accepted; storage/options mismatch refused. |
| Distribution consistency | The three tutorial input files match the candidate ZIP byte-for-byte. |
| Offline export | 25 publishing contracts pass, including pinned source and unchanged original Javadoc. |
| Website | 16 offline contracts and 148 rendered HTML pages with local link/fragment validation pass. |
| Browser navigation | API search/member anchors, guide search, phone widths, keyboard, no-JavaScript version switching and deep reference navigation pass. |

The service JAR SHA-256 is
`bd3c5f4baf8b931ea2940b598ebed59d23e0800ed2b91f00d6c3dca5c8bb47b8`.
The embedded library SHA-256 is
`bca1405fc00214fb8634fbd61e6a276dce8bc3d7f15ca6d93096b8665ce02514`.
The revision-7 content bundle SHA-256 is
`b3e3b95e71a1fad8b7a0977f36eed7b41f3e9a79380d24fcd17db9edf9a1672d`.
The [catalogue](catalogue.json) retains the candidate's full source/artifact identity.

This is automated example execution and independent technical reading, not a study
with new human contributors. Windows/PowerShell examples were inspected, not executed
on Windows. Broker, protected and HA references were checked against their existing
qualification and source contracts; the documentation pass did not repeat those
runtime campaigns. Snapshot HTTP is the embedded application example; it is not a
qualified application streaming implementation.

## Corrections found during the pass

The imported publication reference overstated empty rejection-target arrays and
late-policy rejection reasons. It now distinguishes fact diagnostic targets from
partial installation and points to fact-specific outcomes. It also clarifies that
waiting/status-only snapshots can have positive versions despite empty data.
The independent re-review found both corrections satisfactory.

The website's old setup warning initially remained on the replacement 0.1.4 Java
manual. A browser regression reproduced it; the corrected renderer keeps that
warning only on the retained historical recipe. A similar check preserves the
historical configuration warning while recognising the current profile guide.

## Gates still open

- Final public download/signature paths, Maven consumption and documentation
  activation must be checked against the actual coordinated release. Local candidate
  execution does not establish public availability.
- Publication integration, failure/rollback qualification and final owner preview
  approval remain required. The catalogue keeps `latestComplete` unset.

## Subsequent corrections and candidate refresh

The historical audit clarified that a fact-retirement floor can reserve pending
capacity even before a create; ordinary progress-only status does not. Both the
current and historical references now state that distinction.

The original preview Javadoc's stale setup version was corrected in the release
generator. The catalogue now pins the freshly generated candidate from
[validation run 48579791954](https://github.com/sproates/zooglass/actions/runs/48579791954),
including a correct 0.1.4 API introduction. Both unsigned candidates were verified
and compared again after download, and all 56 transferred file hashes matched.
The embedded library is byte-identical to the library used for the tutorial checks
above. The earlier artifact and content hashes remain the evidence for those checks;
the catalogue and export manifest identify the refreshed preview. Final release
publication and activation are still separate gates.
