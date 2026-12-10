# First coordinated release: qualification coverage

The service and embedded library share a version, but have different supported
interfaces and deployment profiles. This table keeps the first coordinated
release's checks finite and distinguishes what each result proves.

**Release-byte evidence** launches the pinned, extracted candidate or consumes its
embedded payload. **Source-level evidence** tests the reviewed implementation in
ordinary CI. Both matter: broad behavioural suites cover contracts and faults;
candidate checks cover the bytes and examples that users will actually download.
A successful example is not a new deployment guarantee.

| Requirement | Candidate check | Additional behavioural evidence | State |
| --- | --- | --- | --- |
| Distribution and service lifecycle | Checksums, executable identity, Orders/memory, Sales/SQLite restart, invalid configuration, occupied port and unusable storage | Core service CI | Implemented |
| Embedded consumers and compatibility | Published 0.1.3 predecessor, frozen binary consumer, rebuilt source consumer and retained store | Embedded CI | Implemented |
| Protected access | Authenticated operator and TLS viewer, denial and policy outage revocation | Protected transport and browser suites | Implemented |
| PostgreSQL and ownership transition | Real client interoperability and orderly two-owner handover | Storage and HA suites | Implemented |
| Protected durable adapters | Existing mixed Kafka/RabbitMQ Orders example against candidate bytes: partial/ready views, independent progress, interrupted receipts and restart | Full adapter recovery/security suites | Implemented |
| Browser example | Actual Order page in prepared Chromium, baseline and live inventory/delivery updates | All three browser engines, mobile layouts and recovery suites | Implemented |
| Remaining HA fault admission | Existing fourteen authored cases, once against candidate bytes; fault agent prepared against those same classes | Existing source-level fourteen-case suite and historical qualification | In this change |
| Public distributions and documentation | Staged/public consumers, signed asset verification, numbered manuals/Javadoc and version navigation | Publication recovery fixtures | Separate pending gates |

The HA candidate check reuses the authored cases, rather than adding a new deployment
cross-product or repeating the historical 28-run campaign. It covers acquisition,
handover, interrupted commits and receipts, acknowledged work, stale owners,
authority boundaries, semantic interactions, access renewal and proxy behaviour.
Candidate execution replaces the duplicate snapshot run when Java release
qualification is selected. Workbench-only changes retain the snapshot suite.

## Reading the reports

The local compatibility, operational, example and HA runners produce separate reports.
Each records its candidate source and hashes, exact checks, tool/harness identities
and retained evidence. They must agree on the candidate before a release admission
can combine them. Ordinary CI results must remain labelled as source-level evidence;
they cannot be substituted for a missing candidate check.

GitHub pull-request CI may build a synthetic merge commit. Its report names that
actual checked-out source, not the branch tip. Final publication must qualify the
reviewed source selected for the release tag; a green development run does not
implicitly authorise publishing its candidate.

Every report currently keeps `releaseReady: false`. Each report closes
only its declared rows. Public consumer verification, versioned documentation
and publication remain explicit. A later change to a profile or interaction
must identify the affected rows and applicable tests before release.
