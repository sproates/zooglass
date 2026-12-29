# Coordinated releases

The [automation design](../../docs/design/release-automation.md) is accepted.
The [readiness report and offline rehearsal](readiness.md) describe what
still needs proof. The steps below remain the current operator procedure.

For a release after 0.1.4, read the [browser publication sequence](#publish-a-browser-release)
before staging. The Java, browser and documentation commands share a release journal.

## Prepare the unsigned candidate

Prepare an unsigned service and embedded candidate from the same committed source
and version. This is the packaging foundation for [coordinated releases](../../docs/design/service-releases.md).
It does not sign, publish, tag or establish release qualification.

Use a clean committed checkout and the same JDK 25 for Java, javac, Javadoc and Maven.
From the repository root:

```sh
python3 zooglass/releases/prepare_candidate.py --version 0.1.6 \
  --seed "$HOME/.m2/repository" --output zooglass/target/coordinated-candidate
```

This explicit preparation makes two isolated clean builds, serially. Both use the
selected version and source commit, with the commit time as the Maven archive
timestamp. External cached dependencies seed isolated repositories; project artifacts
are excluded. Add `--offline` when the external cache is complete. Existing output
is never overwritten. A failed preparation leaves no completed candidate.

The output retains `first/` and `second/` in the existing embedded candidate format.
`distribution/` contains the versioned service ZIP, standalone JAR, distribution
manifest and canonical `SHA256SUMS`. The archive includes the exact prepared JAR,
Orders and SQLite Sales configurations/client, a startup guide, ZooGlass licence
and third-party texts with their inventory. `combined/` contains the versioned JAR
and a manifest binding its hash to the
source, toolchain, both embedded manifests, embedded payloads and runtime input.
Both complete service/runtime input hashes must match, in addition to the existing
embedded reproducibility and shared-class checks. The manifest marks the candidate
`unsigned-unqualified`; a successful build is not approval to release it.

Verify without rebuilding or downloading:

```sh
python3 zooglass/releases/candidate.py \
  --first zooglass/target/coordinated-candidate/first \
  --second zooglass/target/coordinated-candidate/second \
  --directory zooglass/target/coordinated-candidate/combined
python3 zooglass/releases/distribution.py verify \
  --candidate zooglass/target/coordinated-candidate \
  --output zooglass/target/coordinated-candidate/distribution
python3 zooglass/releases/test_candidate.py
python3 zooglass/releases/test_distribution.py
python3 zooglass/releases/test_prepared.py
```

Verification requires the same clean source checkout, as the embedded verifier
checks source/proof identity. Unit checks use explicit metadata fixtures; they do
not pretend those fixtures are executable service builds. The prepared-service test
verifies and extracts the real ZIP outside the checkout,
runs the bundled Orders and SQLite Sales clients against loopback processes, and
checks Sales recovery after a clean restart. It requires Node 26 for the client. Broader operational qualification
remains separate. CI reuses its existing two-clean-build budget for the combined
candidate and retains the embedded consumer, compatibility and signing checks.

## Existing build contracts

Ordinary service builds still use `0.1.0-SNAPSHOT` and produce `target/zooglass.jar`
and `target/zooglass-runtime.jar`. Coordinated preparation sets Maven `revision`
without editing tracked POMs and stamps the service's source commit in its manifest.
The embedded library is still extracted from those same runtime classes and checked
against the service. Historical embedded release preparation remains available.

Embedded 0.1.0–0.1.3 keep their original `embedded-v…` SCM tags. New release POMs
use `v<version>`; snapshots use `HEAD`. Combined preparation rejects historical
versions. Existing public release records are not rewritten.

The simulation host and projection-cost preparation still consume the development
snapshot. This slice does not add release-mode simulation-host preparation; that
would require matching its runtime dependency version explicitly. Installing the
prepared development runtime with Maven `install-file` requires
explicit `-Dversion=0.1.0-SNAPSHOT`: this goal reads the supplied POM without
interpolating its `${revision}`. The existing CI projection-harness step supplies
that coordinate and consumes the same prepared runtime. Existing embedded
signing and public release-record validation keep their historical format. The
combined signed package below preserves that Maven bundle unchanged. The coordinated publication commands below require the retained operational and
documentation evidence before preparing the final asset index or invoking live adapters.

## Service dependency security patch

The service overrides Spring Boot 4.1.1's managed Tomcat version with 11.0.30,
keeping `tomcat-embed-core`, `tomcat-embed-el` and `tomcat-embed-websocket` aligned.
Review [Apache's security advisories](https://tomcat.apache.org/security-11.html)
and [published versions](https://tomcat.apache.org/download-11.cgi) when updating
Spring Boot. Retain this override until a reviewed Boot dependency update supplies
an equal or newer appropriate Tomcat patch. Any container change requires a newly
prepared candidate and its normal qualification before release.

Tomcat belongs to the service HTTP/WebSocket container. The embedded library's
explicit dependency inventory remains Jackson, SLF4J and SQLite; it does not package
Tomcat. Retain the advisory review, resolved versions and artifact hashes with the
release evidence.

## Checksums, signing and notices

The signature contract is a detached OpenPGP signature over the exact canonical
`SHA256SUMS` bytes, covering the standalone JAR, service ZIP and distribution manifest.
The manifest hashes the archive and its entries without a circular self-reference.
Signing and public-key verification will use the established release identity in the
publication increment; no signing credential is accessed during preparation or tests.
Checksums alone do not authenticate a publisher. Public promotion must require the
signature, both distributions' qualification and versioned documentation.

The notice collector inventories every nested runtime JAR and the root Boot loader.
Original text bytes and paths are preserved, including nested transitive notices.
Four missing-text dependencies have committed source-pinned supplements; loader
texts are bound to its exact classes. See `notices/supplements.json` for provenance.
Unknown missing texts, changed supplemental dependencies or changed loader bytes
block archive preparation. Dependency updates need a fresh notice audit. This is
text preservation and provenance, not an automated legal-compliance determination.

Full operational qualification, signatures and website documentation remain
required before any public release. Published predecessor compatibility is checked
by the local qualification command below.

## Qualify against a published predecessor

CI rehearses 0.1.6 against the published 0.1.5 library. The only allowed API
addition is [durable embedded output](../embedded/compatibility.md).
Historical 0.1.5 and 0.1.4 still require 0.1.4 and 0.1.3 respectively, with
unchanged public signatures. Later versions need an explicit policy decision.

Preparation reads the predecessor record, downloads the pinned compatibility
archive once into a hash-addressed cache and compiles the frozen consumer
against the candidate. It verifies the archive and baseline manifest before
using the library. It does not rebuild the service.

```sh
python3 zooglass/releases/prepare_qualification.py \
  --candidate zooglass/target/coordinated-candidate \
  --output zooglass/target/published-compatibility \
  --reference zooglass/target/published-compatibility-reference.json \
  --baseline-cache zooglass/target/published-baselines
```

### Where the published baseline comes from

The [0.1.5 record](../embedded/coordinated-baselines/0.1.5.json) pins the
[compatibility archive](https://github.com/sproates/zooglass/releases/tag/embedded-baseline-0.1.5)
separately from the [product release](https://github.com/sproates/zooglass/releases/tag/v0.1.5).
The consumer source, classes, API and SQLite store were frozen with the
retained candidate from the tagged checkout. Its manifest matched the signed
release package and the library matched the JAR read back from Maven Central.

The 0.1.4 and 0.1.5 embedded JARs are byte-identical. Their source commits,
candidate manifests and baseline identities differ. Never substitute the
[older archive](https://github.com/sproates/zooglass/releases/tag/embedded-baseline-0.1.4)
or recreate the frozen database. Even the same inputs can produce different
SQLite bytes.

### Check the prepared candidate

Retain the reference independently of the prepared evidence. Take its
`preparedManifestSha256` value for the next command:

```sh
python3 zooglass/releases/qualification.py \
  --candidate zooglass/target/coordinated-candidate \
  --prepared zooglass/target/published-compatibility \
  --prepared-sha256 YOUR_RETAINED_PREPARATION_HASH \
  --output zooglass/target/local-release-qualification
```

Qualification uses prepared artifacts only; it does not build or download. It checks
frozen binary and recompiled embedded consumers against the old SQLite store, then
runs the extracted Orders/Sales/restart examples and rejects invalid configuration,
an occupied port and an unusable SQLite destination. The last case uses a file where
a directory is required, not a platform-dependent permission-bit assertion.

The report binds the source, candidate/distribution hashes, published baseline,
compatibility preparation, toolchain and logs. Verification rechecks the prepared
consumer/API files, compiler identity and recorded compatibility results as well as
the report hash. Retain its printed SHA-256 separately.
Failure produces a failed report with the phase and retained logs; use a new output
path for another attempt. A cached baseline with the wrong hash is rejected rather
than silently replaced. No caller-supplied record or self-baseline can replace the
committed published predecessor. A later release version requires an explicit
predecessor-policy update.

A successful report has `releaseReady: false`. Protected deployment, PostgreSQL/HA,
remaining operational qualification, signatures, staged/public consumers, website
documentation and publication are still pending gates. This is local qualification,
not authority to publish. CI runs it once using the existing prepared build pair;
its separate self-baseline signing rehearsal remains clearly labelled fixture evidence.

## Freeze both signed distributions

`releases/signed_package.py freeze` combines an already signed embedded bundle with
the service distribution and verified local qualification. It signs the service's
canonical `SHA256SUMS` and the outer `manifest.json`, using the same primary identity
as the library. The package retains the unchanged Maven bundle, service assets,
release notes, public key, combined candidate and qualification report/logs. It
contains no private key or publisher token. The final release index will also need
operational and documentation evidence, which is still pending.

Both distributions must have the same version, source and candidate identity.
Freezing revalidates the original inputs before and after signing, writes a new
directory atomically and refuses an existing destination. The library bundle uses
the existing [embedded signing procedure](../embedded/release.md). Run
`python3 zooglass/releases/signed_package.py freeze --help` for its explicit input
pins and paths. A signing operation is separate from publication.

To verify a copied package offline, retain the manifest hash and signing identity
independently, then run:

```sh
python3 zooglass/releases/signed_package.py verify \
  --directory PATH_TO_PACKAGE \
  --manifest-sha256 RETAINED_MANIFEST_HASH \
  --public-keyring TRUSTED_PUBLIC_KEY.asc \
  --primary-fingerprint FULL_PRIMARY_FINGERPRINT
```

Verification checks the outer signature, service checksum signature, every Maven
payload signature, closed inventories and source/version relationships. It also
validates the retained qualification's meaning and logs. It does not rerun the
service or reconstruct the original compatibility preparation. The independently
pinned, signed evidence records what was verified at freeze time. A successful
package remains `signed-local-qualified`, with `releaseReady: false` and explicit
pending release gates.

## Rehearse signing and publication recovery

The explicit preparation below creates a temporary disposable signing key, signs
the already prepared artifacts, then destroys the private key and its agent. It
uses no production signing identity or publisher credentials. Set the two pins
from the retained preparation reference and qualification report:

```sh
python3 zooglass/releases/prepare_package_rehearsal.py \
  --candidate zooglass/target/coordinated-candidate \
  --prepared zooglass/target/published-compatibility \
  --prepared-sha256 RETAINED_PREPARATION_HASH \
  --qualification zooglass/target/local-release-qualification \
  --qualification-sha256 RETAINED_REPORT_HASH \
  --release-notes zooglass/releases/rehearsal-notes.md \
  --output zooglass/target/combined-signing-rehearsal

ZOOGLASS_PACKAGE_REHEARSAL=zooglass/target/combined-signing-rehearsal \
  python3 zooglass/releases/test_signed_package.py
ZOOGLASS_PACKAGE_REHEARSAL=zooglass/target/combined-signing-rehearsal \
  python3 zooglass/releases/test_coordination.py
```

`coordination.py` provides a **rehearsal-only** coordinator with synthetic external
observations. Its journal durably creates the directory ancestry and writes/syncs
intent before each fixture action, then requires matching inspection to record
success. Each later stage rechecks prerequisite intents and current observations. A lost response resumes by
inspection; it never silently repeats an ambiguous upload. Separate stages cover
Central, GitHub, public consumer/service verification, numbered docs and ordered
latest promotion. GitHub draft/publication intents explicitly disable latest.
A shared promotion lock and captured prior pointers prevent stale retries moving
latest backwards. An abandoned lock requires inspection before manual removal.

The prepared-package integration exercises genuine package signatures with these
synthetic recovery transitions. This is not evidence of a live registry or website
operation. The rehearsal has no live backend. The admission and private-staging commands
below use actual operational/manuals evidence and the existing embedded
`Publication` controller for Central; public promotion remains separate. Completing a rehearsal never clears the package's pending
gates or authorises a release. CI prepares this fixture from its existing build
pair; tests never generate keys, build Java or download artifacts.

### Rehearse browser publication and recovery

Use the signed rehearsal prepared with `--browser`. Run the following from
the repository root with the Workbench dependencies already installed.

```sh
ZOOGLASS_PACKAGE_REHEARSAL=zooglass/target/combined-signing-rehearsal \
  python3 zooglass/releases/test_browser_recovery.py
```

The [browser rehearsal](browser_recovery.py) uses an in-memory registry
and simulated external services. The journal records the publisher, registry,
package, prior tags, both archive hashes and the tarball's SHA-512 integrity.
The GitHub draft must contain both downloads. After Central verification the
fixture publishes under `candidate`, checks the downloaded bytes, then
publishes the GitHub release. The signed test installs the observed tarball
in an empty project before numbered documentation verification. Website,
GitHub and npm Latest advance separately, in that order.

Each interrupted operation resumes by inspecting its recorded intent and
the external state. A missing outcome after an attempt requires investigation.
A conflicting owner, archive or distribution tag stops the rehearsal. The
tests never contact a registry or authorise a release. In a real registry
the candidate tag would already expose the package publicly.

## Selected operational checks

The operational runner checks the extracted release executable with protected TLS
access, PostgreSQL client interoperability and an orderly handover between two HA
owners. The handover verifies a higher-generation successor, retained state and a
retry returning the original duplicate receipt. These are three explicit checks;
they do not replace the broader HA fault campaign or qualify every deployment mode.

Prepare the Node dependencies/client, then extract and pin a previously prepared
candidate. No test builds Java or substitutes a development JAR:

```sh
npm ci --prefix workbench
npm run prepare:client --prefix workbench
python3 zooglass/releases/operational_inputs.py \
  --candidate PATH_TO_CANDIDATE --output PATH_TO_OPERATIONAL_INPUTS

export ZOOGLASS_RELEASE_JAR=/absolute/PATH_TO_OPERATIONAL_INPUTS/service.jar
export ZOOGLASS_RELEASE_JAR_SHA256=RETAINED_SERVICE_SHA256
npm run prepare:ha --prefix workbench

node --input-type=module <<'JS'
import { execFileSync } from 'node:child_process';
import { haImages } from './workbench/dist/ha-fixture/images.js';
for (const image of Object.values(haImages)) {
  execFileSync('docker', ['pull', image], { stdio: 'inherit', timeout: 180000 });
}
JS

python3 zooglass/releases/operational.py \
  --candidate PATH_TO_CANDIDATE --prepared PATH_TO_OPERATIONAL_INPUTS \
  --prepared-sha256 RETAINED_PREPARATION_SHA256 \
  --output PATH_TO_NEW_REPORT
```

Use the executable hash in the preparation manifest and retain the printed manifest
pin separately. Candidate verification requires its clean source checkout. Docker
must be available for the owned, pinned PostgreSQL and two-owner HA fixtures. The
preparation command pulls the four pinned images used by the fixture, including its
Node sidecars and HAProxy. Execution requires those images to be present locally;
it never prepares them or uses an existing database. Invalid explicit artifact selection fails
before service startup; preparation does not fall back to the development artifact.

The report binds the candidate, distribution, extracted executable, harness files,
tool versions and retained evidence. Hashes are checked again after execution.
A failed check or uncertain cleanup fails the run. After HA resources are confirmed
absent, an owned helper using the prepared PostgreSQL image returns database-directory
ownership and traversal permissions to the host before removal. It has no network access and cannot pull an
image; cleanup is restricted to that run’s database directory. The retained HA evidence contains
only the report, observations and cleanup record; fixture keys and credentials are
not included. Keep the printed report SHA-256 independently.

Success still has `releaseReady: false`. Remaining HA fault cases, browser rendering,
Kafka/RabbitMQ examples, other operational profiles, public consumers and versioned
documentation must be accounted for before publication. No signing or publication
is performed by these checks.

## Browser and mixed adapter examples

The example inventory includes the shared demo binding and the browser viewer
sources and distribution served by the Order page. Prepare these together with
the demo assets before qualification.

The [coverage table](coverage.md) separates release-byte checks from broader source
CI. The example runner executes the existing mixed Kafka/RabbitMQ recovery example
against protected SQLite, then checks the real Order page in Chromium. Both use the
same pinned release JAR. It does not repeat every adapter or browser-engine test.

After the operational input preparation above, prepare the additional dependencies:

```sh
npm run build:browser --prefix workbench
workbench/node_modules/.bin/playwright install --with-deps chromium
npm run prepare:kafka --prefix workbench
npm run prepare:rabbitmq --prefix workbench
docker pull apache/kafka@sha256:1213eb3943d551e5ed1fca7a4e109001cee35770b66a02a0c37a8964efe09b69
docker pull rabbitmq@sha256:d74949457982b2e9d353f8c983f6b490b3b19b83c75209761c338df4c886fc52

python3 zooglass/releases/example_qualification.py \
  --candidate PATH_TO_CANDIDATE --prepared PATH_TO_OPERATIONAL_INPUTS \
  --prepared-sha256 RETAINED_PREPARATION_SHA256 \
  --output PATH_TO_NEW_EXAMPLE_REPORT
```

Preparation compiles the adapters and browser assets explicitly; tests never build
Java or install browsers. Adapter preparation manifests and contents are checked
before and after execution. The browser uses the explicitly recorded Chromium
executable. Source and executed service copies must retain the candidate hash.
The runner retains test logs and verifies that every required test actually
ran and passed; a skipped test cannot qualify an example. Temporary fixture files
and credentials are not part of the report.

These checks keep public consumers, documentation, publication and the remaining
HA release-byte admission pending. They do not update an earlier report's scope or
turn an ordinary CI browser/adapter result into candidate evidence.

## Fourteen-case HA candidate check

The release HA runner executes the existing fourteen authored fault cases once
against the same extracted candidate. It includes acquisition, handover,
interrupted writes and receipts, stale owners, authority boundaries, semantic
interactions, access renewal and proxy behaviour. This is a finite candidate check,
not a repetition of the historical 28-run qualification campaign.

Use the operational inputs and pinned images prepared above. Prepare the launch-only
fault agent explicitly against the candidate, in its own directory:

```sh
export ZOOGLASS_RELEASE_JAR=/absolute/PATH_TO_OPERATIONAL_INPUTS/service.jar
export ZOOGLASS_RELEASE_JAR_SHA256=RETAINED_SERVICE_SHA256
export ZOOGLASS_HA_FAULT_AGENT_DIRECTORY=/absolute/PATH_TO_NEW_AGENT
python3 zooglass/scripts/prepare-ha-fault-agent.py \
  --service-jar "$ZOOGLASS_RELEASE_JAR" \
  --service-sha256 "$ZOOGLASS_RELEASE_JAR_SHA256" \
  --output "$ZOOGLASS_HA_FAULT_AGENT_DIRECTORY"
npm run prepare:ha --prefix workbench

python3 zooglass/releases/ha_qualification.py \
  --candidate PATH_TO_CANDIDATE --prepared PATH_TO_OPERATIONAL_INPUTS \
  --prepared-sha256 RETAINED_PREPARATION_SHA256 \
  --output PATH_TO_NEW_HA_REPORT
```

Preparation compiles the test agent, reference classes for provenance comparison,
and Node harness. It verifies the reviewed fault sites against the candidate's
actual classes without replacing or rebuilding the service. Execution checks the
candidate and prepared agent again.
An invalid explicit path or pin fails rather than selecting a development JAR.

The retained report requires all fourteen cases, their observations and verified
resource cleanup, together with matching input identities before and after the run.
It retains only the public evidence allowlist; private fixture data, credentials
and keys are removed after owned resources are confirmed absent. A failed scenario,
changed input or uncertain cleanup fails qualification.

CI transfers the candidate already built by the Java job to a separate HA job.
That job verifies the transferred inputs and runs the fourteen cases without
another service build. When candidate qualification is selected, it replaces the
ordinary snapshot HA run. Workbench-only changes retain the snapshot check.
The smaller operational report still includes case 2 so its original three-check
contract remains stable.

A passing HA report closes only the HA row of the finite coverage table.
Compatibility, operational and example reports must refer to the same candidate
when combined for admission. Public consumers, versioned documentation and
publication remain separate gates; `releaseReady` remains false.

## Admit a coordinated candidate for private staging

For one combined admission, finish client, browser, adapter and candidate-bound
fault-agent preparation first, then run `prepare:ha` last. Run the operational,
example and HA checks against that unchanged harness. Preparing the agent or
recompiling the harness between checks changes its identity and prevents joining
the retained reports; separate CI jobs are corroboration, not interchangeable local
admission evidence.

`admission.py` joins the signed package, operational checks, browser/adapter
examples, fourteen HA cases and the documentation preview. All reports must refer
to the same product source and bytes. Guide revisions retain their separate source
identity. A pinned review record covers the release notes and version-specific
reader qualification; it records a review decision rather than substituting for
the automated artifact checks.

ZooGlass 0.1.4 retains its original `format: 1` request. Later versions require
`format: 2`, which adds [browser evidence](#browser-release-checks) to the
fields below. Paths are relative to the request file, including references
inside the qualification record.

| Field                   | Contents                                                                                                   |
| ----------------------- | ---------------------------------------------------------------------------------------------------------- |
| `package`               | `path`, manifest `sha256`, trusted public `keyring` path and primary `fingerprint`                         |
| `candidate`             | Directory containing the two prepared candidates and service distribution                                  |
| `prepared`              | Operational input directory `path` and its manifest `sha256`                                               |
| `reports`               | `operational`, `examples` and `ha`, each with report-directory `path` and report `sha256`                  |
| `documentation.handoff` | Completed handoff directory `path` and manifest `sha256`                                                   |
| `documentation.website` | Clean `checkout`, exact `commit`, completed `preview` directory and independently retained `receiptSha256` |
| `releaseNotes`          | Reviewed Markdown `path` and `sha256`, matching the notes in the signed package                            |
| `qualification`         | Review-record `path` and `sha256`                                                                          |

The qualification JSON records `format: 1`, `status: "reviewed-for-staging"`,
`releaseReady: false`, `version`, `sourceCommit`, documentation `bundleSha256`,
`guideSourceCommit`, `documentationRevision`, `releaseNotesSha256`, and
`readerQualification: {"path": "...", "sha256": "..."}`. The reader record describes
what was checked for that exact edition. Do not manufacture a record from a green
CI badge or copy an earlier edition's approval.

Run admission in the exact clean candidate checkout with its already prepared
harness and dependencies. The report verifiers deliberately reject a different
checkout or environment. The website checkout must also be clean at its recorded
commit, with a completed preview and separately retained receipt hash. Use Python
with the website's pinned Markdown dependencies installed. Verification does not
build, download or rerun the qualification campaigns.

```sh
python3 zooglass/releases/central_publication.py \
  --request /path/to/admission.json --request-sha256 RETAINED_REQUEST_HASH \
  inspect-admission
```

A successful result is `admitted-for-staging`, with `releaseReady: false`. It does
not authorise publication. The request and every evidence pin must be retained
independently; hashes do not authenticate an untrusted review record.

After explicit approval for the combined package and exact signed Maven bundle:

```sh
python3 zooglass/releases/central_publication.py \
  --request /path/to/admission.json --request-sha256 RETAINED_REQUEST_HASH \
  stage-central --journal /path/to/release-journal \
  --approved-package-sha256 APPROVED_PACKAGE_HASH \
  --approved-bundle-sha256 APPROVED_MAVEN_BUNDLE_HASH
```

The direct CLI reads `ZOOGLASS_CENTRAL_TOKEN` from the credential environment.
Python callers can instead inject the existing credential-owning Central client.
No token is recorded in the request or journal. Admission is rechecked before the
adapter constructs the existing embedded `Publication` controller. The journal
records the admitted evidence and delegates upload intents, response handling and
locks to that controller. A repeated staging command never uploads again after an
attempted mutation.

Use `status --journal PATH` to inspect the recorded deployment. If an upload loses
its response, identify the deployment in Central, then use
`reconcile-central --journal PATH --deployment-id ID`; this inspects the deployment
without another upload. These commands also revalidate admission. If evidence has
become unavailable, recover using the existing embedded publisher against the
same frozen embedded bundle and the journal's `central/` directory. Do not make a
new journal to bypass an ambiguous upload.

## Prepare the GitHub draft and publish the release

`coordinated_publication.py` continues the same admitted release and journal. Its
commands are maintainer operations for an explicitly approved release; test fixtures
and green source CI do not supply publication approval. They never advance latest.

The GitHub client is fixed to `sproates/zooglass` and requires the `sproates` account
before mutations. Its direct CLI reads `ZOOGLASS_GITHUB_TOKEN`, with repository
contents write permission. Supply credentials through the existing secure maintainer
environment, never command arguments, request JSON, release notes or journals.
Admission, consumer preparation/verification and service execution children do not
inherit either publisher token.
Public downloads and public metadata checks make unauthenticated requests.

Prepare the immutable assets after admission and Central staging:

```sh
python3 zooglass/releases/coordinated_publication.py \
  --request /path/to/admission.json --request-sha256 RETAINED_REQUEST_HASH \
  prepare-assets --output /path/to/release-assets
```

Retain the returned asset-manifest SHA-256 independently. The directory contains the
standalone service JAR, service ZIP, distribution manifest, checksums and detached
signature; a deterministic archive of the unchanged signed combined package; the
unchanged documentation ZIP; signed release notes; the public signing key; and
`release-index.json`. The index joins both distributions, documentation identity,
notes and exact versioned asset URLs. The local `manifest.json` also pins the index;
it is a control input, not an uploaded asset. The index excludes its own hash and
future publication results, avoiding circular or mutable evidence.

Obtain the authenticated staged-library consumer evidence using the existing
preparation and verifier. Preparation downloads the staged bytes and resolves Maven
dependencies into an isolated repository; verification uses the already prepared
consumer classes and never builds ZooGlass:

```sh
python3 zooglass/embedded/prepare_remote_consumer.py \
  --candidate /path/to/candidate/first --bundle /path/to/signed-package/embedded \
  --bundle-manifest-sha256 RETAINED_EMBEDDED_MANIFEST_HASH \
  --keyring /path/to/public-key.asc --fingerprint TRUSTED_PRIMARY_FINGERPRINT \
  --phase staged --deployment-id RECORDED_DEPLOYMENT_ID \
  --seed /path/to/prepared-maven-repository --output /path/to/staged-consumer-inputs
python3 zooglass/embedded/remote_consumer.py \
  --candidate /path/to/candidate/first --bundle /path/to/signed-package/embedded \
  --bundle-manifest-sha256 RETAINED_EMBEDDED_MANIFEST_HASH \
  --keyring /path/to/public-key.asc --fingerprint TRUSTED_PRIMARY_FINGERPRINT \
  --prepared /path/to/staged-consumer-inputs --prepared-sha256 RETAINED_STAGED_PREPARATION_HASH \
  --report /path/to/staged-consumer-report.json
```

The retained staged report must be an actual `passed` result for this deployment
and bundle. A `fixture-passed` report is rejected. Then prepare the approved draft:

```sh
python3 zooglass/releases/coordinated_publication.py \
  --request /path/to/admission.json --request-sha256 RETAINED_REQUEST_HASH \
  prepare-draft --assets /path/to/release-assets --assets-sha256 RETAINED_ASSET_MANIFEST_HASH \
  --journal /path/to/release-journal --approved-assets-sha256 APPROVED_ASSET_MANIFEST_HASH
```

This creates or reconciles the exact `v<version>` source tag, creates the draft with
`make_latest=false`, and uploads only missing assets. Existing assets are downloaded
and checked before missing uploads proceed; mismatches, duplicate names and unexpected
assets stop the operation. Every mutation has a durable intent. If a response is lost,
a repeated command may reconcile an observable matching result; it never repeats an
ambiguous mutation whose result remains absent. Do not delete journals or replace
assets to force a retry. Investigate incomplete uploads and conflicting observations.
After a successful draft-creation response or GitHub Latest promotion, the tool
allows up to five observations, one second apart, for the write to become visible.
Only the known stale state permits another read: an absent new draft or the exact
previous Latest pointer. Each observation retains the client's request and pagination
bounds; this is an attempt limit, not a five-second overall deadline. Conflicting
metadata, unexpected pointers and read errors stop immediately. Exhausting the bound
retains the intent for inspection and same-journal reconciliation; it never repeats
the write. A lost mutation response still requires the existing ambiguity handling.

`verify-draft` accepts the same asset and journal arguments without the approval
argument and freshly verifies all draft bytes and identities.

Promote Central only after the staged consumer and the entire draft pass:

```sh
python3 zooglass/releases/coordinated_publication.py \
  --request /path/to/admission.json --request-sha256 RETAINED_REQUEST_HASH \
  promote-central --assets /path/to/release-assets --assets-sha256 RETAINED_ASSET_MANIFEST_HASH \
  --journal /path/to/release-journal --approved-package-sha256 APPROVED_PACKAGE_HASH \
  --approved-bundle-sha256 APPROVED_MAVEN_BUNDLE_HASH --approved-deployment-id RECORDED_DEPLOYMENT_ID \
  --staged-report /path/to/staged-consumer-report.json --staged-report-sha256 RETAINED_STAGED_REPORT_HASH
```

This rechecks the draft remotely, then delegates to the existing Central publisher's
validated-deployment and staged-report gates. Central promotion is not retried after
an ambiguous mutation; inspect its recorded deployment through the existing status
and reconciliation path.

After Central reports `PUBLISHED`, repeat the remote preparation with `--phase
published`, omit `--deployment-id`, and use new public preparation/report paths.
Run `remote_consumer.py` against those inputs and retain the actual public report hash.
That check verifies the public library, POM, sources, original Javadoc and signatures
against the signed bundle, plus all eleven consumer checks. Then publish GitHub:

```sh
python3 zooglass/releases/coordinated_publication.py \
  --request /path/to/admission.json --request-sha256 RETAINED_REQUEST_HASH \
  publish-github --assets /path/to/release-assets --assets-sha256 RETAINED_ASSET_MANIFEST_HASH \
  --journal /path/to/release-journal --approved-assets-sha256 APPROVED_ASSET_MANIFEST_HASH \
  --public-central-report /path/to/public-consumer-report.json \
  --public-central-report-sha256 RETAINED_PUBLIC_REPORT_HASH
python3 zooglass/releases/coordinated_publication.py \
  --request /path/to/admission.json --request-sha256 RETAINED_REQUEST_HASH \
  verify-public-service --assets /path/to/release-assets --assets-sha256 RETAINED_ASSET_MANIFEST_HASH \
  --journal /path/to/release-journal --output /path/to/public-service-evidence
```

GitHub publication requires both the actual public Central report and its published
state, and keeps `make_latest=false`. A failed GitHub operation leaves Central
published; resume that unfinished operation without uploading the library again.
Public service verification checks the unauthenticated release, resolved source tag
and every downloaded asset. It verifies the downloaded signed package before and
after six checks: Orders, Sales, SQLite Sales restart, invalid configuration,
occupied port and unusable storage. The checks run the extracted downloaded service,
not a development JAR. A failed check leaves a failed report and available diagnostics;
it does not establish public service qualification.
The standalone verification child excludes `ZOOGLASS_HA_FAULT_AGENT_DIRECTORY`.
The parent retains that selector for candidate admission and HA evidence checks;
release-JAR selection and its SHA-256 pin are preserved. Publisher credentials
remain excluded from the child. No manual environment changes are needed between
admission and public service verification.

## Public browser verification

The `verify-public-browser` command requires the pinned public service
report and its verified GitHub downloads. It installs the exact npm version
in an empty project with a fresh cache and no operator login. Before running
any exports, it compares the resolved URL, SHA-512 integrity and every
installed file with the GitHub tarball. It then compiles a TypeScript consumer
and exercises the JavaScript exports.

The static ZIP runs against the downloaded service JAR in Chromium, Firefox
and WebKit. Each engine must pass the Orders example and protected access
checks. Retain the report digest separately. Reverification checks the service
evidence, release identity, downloads and all six recorded results.

CI rehearses installation against a temporary local registry using the
signed test package. Rehearsal cannot establish public availability.

## Documentation activation and closeout

The original documentation ZIPs remain immutable, including their candidate/preview
preparation metadata. The release also carries `zooglass-V-documentation-handoff.zip`:
the original handoff and all its edition bundles and sidecars. This supports a complete
catalogue without committing binary documentation into the website repository.
An independently pinned activation record overlays verified publication state; it
never rewrites a bundle. Historical 0.1.0–0.1.3 editions remain embedded-only.
Subsequent combined releases retain each previous combined edition's exact bundle,
guide revision and original publication authority through a pinned prior activation.
A changed historical guide requires separate reviewed preparation, not a silent edit.

`documentation_publication.py` provides the remaining gates. It never builds,
deploys Pages, creates hosting credentials or assumes owner visual acceptance.
Each operation reads a separately pinned JSON request with `format: 1` and `command`
matching the command line. All evidence references are `{ "path": "relative/path",
"sha256": "64-character hash" }`; paths resolve relative to that request, including
output and journal paths. Directory references pin the corresponding manifest or
report, not an unspecified directory digest. Keep requests outside output trees.

```sh
python3 zooglass/releases/documentation_publication.py prepare-activation \
  --request /path/to/activation-request.json --request-sha256 REQUEST_HASH
```

Use the following request fields in addition to `format` and `command`:

| Command                             | Request fields                                                                                                                                                                                                                                   |
| ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `prepare-activation`                | References `admission`, `assets`, `publicCentralReport`, `publicService`, `handoffReview`, optional `previousActivation` (explicit null for the first combined release); paths `journal`, `output`; `rendererCommit`; `previous` pointer object. |
| `qualify-hosting`                   | Reference `qualification`; exact production renderer/tooling commit `productionSource`; path `output`.                                                                                                                                           |
| `verify-numbered`, `verify-latest`  | References `activation`, `site`; path `output`.                                                                                                                                                                                                  |
| `prepare-latest`                    | Reference `activation`; deployment evidence `numbered`; reference `hostingReport`; path `output`.                                                                                                                                                |
| `promote-github-latest`, `closeout` | References `activation`, `approval`, `assets`, `hostingReport`; deployment evidence `numbered`, `latest`; path `journal`.                                                                                                                        |

A deployment evidence object contains references `site`, `report`, `receipt`, plus
positive integer `runId` and `deploymentId`. `site` pins `site-deployment.json` in
the retained rendered directory; `report` pins its public verification JSON;
`receipt` pins the Pages workflow receipt. `publicService` pins `report.json` in
the retained public-service evidence directory. `previous` contains `websiteLatest`
(null or a retained version) and `githubLatest: { "id": 123, "tag": "observed-tag" }`.
The latter is the actual observed pointer, including legacy tags.

Deployment verification downloads the successful run's retained `site-recovery`
artifact and checks its digest, receipt and complete site inventory. A locally
supplied receipt from the same source commit is not sufficient. Retain recovery
archives separately before the workflow's 90-day artifact retention expires.
Complete the release gates while those Actions artifacts remain available. Saved
copies support recovery and audit; they cannot replace the actual-run artifact
check when approving or closing a release.

The full-handoff review is separate from the original target-edition admission:
`format: 1`, `status: "reviewed-for-activation"`, `handoffSha256`, `rendererCommit`,
`editions` (each exact version, `bundleSha256`, `guideSourceCommit`,
`documentationRevision`), and a pinned relative `readerQualification` reference.
It records the actual reviewed manual scope for every retained edition. Do not
create this record until that review has occurred.

For browser releases include the [additional evidence fields and npm steps](#publish-a-browser-release).
Run the sequence in this order:

1. Prepare activation after real public Central and service verification. It
   rechecks public release metadata, the complete asset inventory, signatures,
   original handoff and full reader review.
2. Qualify the actual production hosting tooling in an isolated repository using
   the required successful, interrupted and failed deployment observations.
   `qualify-hosting` validates retained evidence and live workflow/deployment state;
   it does not perform the hosting exercise. No live hosting qualification is
   claimed by the offline contract tests.
3. Build and deploy the numbered site through the separate website workflow,
   preserving the previous latest pointer. Run `verify-numbered` against public
   bytes and retain the actual Pages deployment receipt.
4. Run `prepare-latest` to recheck the numbered deployment, hosting qualification
   and unchanged GitHub pointer. Review the resulting approval record and website.
5. Build and deploy the latest overlay through the website workflow; run
   `verify-latest`. No technical guide or Javadoc content changes between overlays.
6. Run `promote-github-latest` with the same pinned request and explicit
   `--approved-activation-sha256 APPROVED_ACTIVATION_HASH`. This is the only CLI
   operation that can change GitHub latest. It revalidates both deployments,
   approval and current pointers and records durable mutation intent.
7. For browser releases, prepare and approve npm latest after GitHub latest.
8. Run `closeout` to recheck every public pointer. Only completed closeout
   sets `releaseReady: true`.

Authenticated GitHub evidence and promotion use `ZOOGLASS_GITHUB_TOKEN`;
activation's Central status uses `ZOOGLASS_CENTRAL_TOKEN`. Neither belongs in a
request, report or deployed file. Public site and asset verification remains
unauthenticated. A failed or ambiguous operation must be reconciled against its
recorded intent; do not delete journals to force another mutation. Later release
activation rejects missing prior editions and stale pointer updates.


### Improve a published GitHub release page

The GitHub page can be edited to make downloads and startup instructions clearer.
The signed `release-notes.md` asset, source tag, downloads and Latest pointer stay
unchanged. This is an editorial operation, not a new product release.

Review a `release-page-editorial-revision` record with adjacent previous/new body
files; `pages/0.1.4/revision.json` is a concrete example. The record pins both bodies,
the release ID/tag/source, the original notes and the exact asset manifest. Retain
its SHA-256 independently. Nothing discovers or trusts revisions automatically.

```sh
python3 zooglass/releases/edit_release_page.py edit \
  --revision /path/to/revision.json --revision-sha256 REVIEWED_REVISION_HASH \
  --assets /path/to/release-assets --assets-sha256 RETAINED_ASSET_MANIFEST_HASH \
  --publication-journal /path/to/release-journal/github \
  --journal /path/to/separate-editorial-journal \
  --approved-revision-sha256 REVIEWED_REVISION_HASH
```

The command verifies every asset against the original publication journal, checks
the public release and Latest, then records intent before one PATCH changing the body and explicitly retaining
the existing tag (matching GitHub CLI handling).
It checks everything again afterwards. Following a lost response, rerun with the
same journal: the command can confirm the new body, but never repeats the write.
If the old or an unexpected body remains, inspect the release and retained intent;
do not delete the journal to force another attempt. GitHub offers no atomic body
compare-and-swap here, so coordinate editorial work with other maintainers.

For read-only verification, use `verify` with the same revision, assets and
publication-journal arguments; omit `--journal` and `--approved-revision-sha256`.
These commands use the existing `ZOOGLASS_GITHUB_TOKEN` transport and account check.

Default verification still requires the original signed notes as the page body.
For subsequent maintenance with an approved edit, explicitly supply:

- `--page-revision` and `--page-revision-sha256` to `verify-public-service`.
- A `pageRevision` reference (`path`, `sha256`) in a documentation request for
  `prepare-activation`, `promote-github-latest` or `closeout`.

These options apply only to already-published release observations. Draft creation,
draft verification and initial publication still require the signed notes. Run
maintenance with tooling that supports the explicit revision; frozen historical
tooling intentionally rejects edited prose. Original signed assets and historical
verification/closeout records remain unchanged. The separate editorial journal
records the new body and unchanged publication identity.

## Rehearse browser downloads

The [browser distribution](../../docs/design/integrations/browser-distribution.md)
is experimental. CI runs the 0.1.6 fixture against the candidate service
and published 0.1.5 service.
Do not publish rehearsal packages or use them as an npm version reservation.

From the same clean checkout, install Workbench dependencies with
`npm ci --prefix workbench`. Add `--browser` to the
[disposable signing preparation](#rehearse-signing-and-publication-recovery).
This compiles the browser client twice and checks both downloads for byte
equality. The existing Java release package stays unchanged. A second manifest
signed by the same disposable key records its hash, the combined candidate
hash, source commit, service JAR, browser download hashes and sizes, and tool
versions. Keep `browserManifestSha256` from `reference.json` separately.

For qualification, prepare the published 0.1.5 JAR and install the three pinned
Playwright engines. Use an empty output path and the retained pin.

```sh
python3 zooglass/releases/browser_qualification.py \
  --directory zooglass/target/combined-signing-rehearsal/browser \
  --pin RETAINED_BROWSER_MANIFEST_SHA256 \
  --previous /path/to/zooglass-0.1.5.jar \
  --output zooglass/target/browser-qualification
```

The verifier checks the pinned inventory and signature before installing the
tarball offline in a temporary TypeScript application. It serves the extracted
ZIP from an isolated directory. Each JAR runs the public order page and the
protected clearing scenario in Chromium, Firefox and WebKit. Compare the JAR
hashes in the report to distinguish the CI candidate from the published service.

```mermaid
flowchart LR
  rehearsal["prepare_package_rehearsal.py"] -->|verified Java package and disposable key| browser["browser_candidate.py"]
  browser -->|two preparations| pack["clients/browser/release/prepare.py"]
  browser -->|signed inventory and independent pin| checks["browser_qualification.py"]
  checks -->|tarball| consumer["clients/browser/release/consumer.py"]
  checks -->|ZIP and two prepared services| tests["Workbench public and protected browser checks"]
```

CI runs this check alongside candidate HA without a Maven build. A successful
report covers these examples only. It confers no registry rights and leaves
release admission, publication and versioned documentation pending.

## Browser registry adapter

For releases after 0.1.4 follow the [browser publication sequence](#publish-a-browser-release)
alongside the Java and documentation steps. Keep one journal for the entire release.

The plan binds the owner, complete previous tag map, signed browser transfer,
coordinated package, prepared asset manifest and exact tarball. The first
write makes the version public under `candidate`. Moving `latest` requires
a separate approval and the recorded publication result.

Both steps take the shared promotion lock. They check ownership and public
state, save the intent, attempt one CLI write and verify the result through
anonymous HTTPS. The registry must report the expected SHA-512 integrity
and serve the exact tarball. An interrupted operation can record a matching
result on resume. If the intent exists but the expected state is missing,
follow [npm recovery](#recover-an-npm-operation). Keep the journal intact.

Use an interactive terminal with the operator’s npm home login. Both npm writes
let the installed CLI handle two-factor challenges directly. Never put a code
or token into a release request or journal. An interactive session is required
before reserving a write. CI uses fixtures for all registry operations.

## Browser release checks

Run the read-only owner check from a machine signed in to npm. Supply the
expected username independently. The command reads the account name and
its role in the ZooGlass organisation from the public npm registry.

```sh
python3 zooglass/releases/npm_owner.py --account YOUR_NPM_USERNAME
```

An owner match confirms the account and role at that moment. It does not
test package availability, two-factor authentication or permission to publish
a particular version. Keep this check separate from offline verification.

Format 2 adds two directory references under `browser`. Each contains a
relative `path` and an independently retained `sha256`.

- `candidate` pins the signed browser `manifest.json`. The browser release
  must share the Java package's signer, source, version, combined manifest
  and service bytes. Both archive hashes must appear in the documentation.
- `qualification` pins `report.json`. The verifier checks the four TAP logs
  against the report and requires all twelve named results. Test each client
  against its matching service and the pinned preceding service release.

```mermaid
flowchart LR
  signed["Signed browser inventory"] --> gate["browser_admission.py"]
  results["Pinned report and four TAP logs"] --> gate
  gate --> join["admission.py"]
  java["Verified Java package"] --> join
  docs["Versioned documentation"] --> join
  join --> summary["Offline inspection"]
```

A rehearsal signature cannot qualify a release. The release inventory must
carry the signed purpose `browser-release-candidate`. The qualification
command requires the same explicit `--purpose` and defaults to rehearsal.

### Sign the browser downloads

After verifying the coordinated Java package, use the same signing identity
and clean checkout. Prepare the Workbench dependencies first. Keep registry
credentials out of this environment. Supply the independently retained Java
package manifest hash, trusted public key and full primary fingerprint.

```sh
python3 zooglass/releases/prepare_browser_release.py \
  --package "$PACKAGE" --package-sha256 "$PACKAGE_SHA256" \
  --public-keyring "$PUBLIC_KEY" --primary-fingerprint "$FINGERPRINT" \
  --signing-home "$SIGNING_HOME" --output "$BROWSER_OUTPUT"
```

Retain the printed manifest hash separately. Use it as `--pin` with
`browser_qualification.py`, passing `--directory "$BROWSER_OUTPUT"` and
`--purpose browser-release-candidate`. Keep the report hash separately too.
The trust decision rests on the operator's independently verified signing
identity. A successful local run with a disposable key is only a rehearsal.

```mermaid
flowchart TD
  record["Pinned predecessor"] --> prepare["prepare_qualification.py"]
  prepare --> checks["Binary and source checks"]
  checks --> package["Signed Java package"]
  package --> signing["prepare_browser_release.py"]
  signing --> downloads["Signed browser inventory"]
  downloads --> verify["browser_qualification.py"]
```

### Prepare browser release assets offline

Use the [browser edition instructions](../../docs/publishing/README.md#add-a-browser-edition)
to prepare a numbered documentation preview. Once the complete format 2
request passes admission, use `coordinated_publication.py prepare-assets`
with that same request and retained hash. This step runs offline before
any staging or publication.

The format 2 index adds a `browser` section naming the npm package, ZIP,
tarball, versioned browser manifest and detached manifest signature. Look
up each filename in `assets` for its exact URL, byte count and SHA-256.
Verify the manifest signature with the coordinated release signing key,
then compare each download with the signed `files` entries. The service
checksum file still covers only the service distribution.

Preparation rechecks the key, service JAR, signed package and browser inputs
on resume. Keep the original directories intact. The 0.1.4 asset format
is unchanged.


## Publish a browser release

Keep the admission request, prepared assets, original journal and independent
digests available throughout. The commands below extend the existing service
and embedded release procedure. Use the same `--request`, `--request-sha256`,
`--assets`, `--assets-sha256` and `--journal` arguments as for `prepare-draft`.
A computed digest identifies a proposal. Obtain approval before using it for
a write.

1. Stage Central and prepare the GitHub draft as usual. Run
   `coordinated_publication.py` with `prepare-npm-plan --account USERNAME`.
   Check the owner, version, hashes and all prior tags. Pass the approved
   `planSha256` to `promote-central` as `--approved-npm-plan-sha256` alongside
   its existing approvals. Any change to the observed tags stops promotion.
2. After the public Central consumer passes, run `prepare-npm-publication`
   with the same `--public-central-report` and `--public-central-report-sha256`
   as `publish-github`. Review the returned plan. Run `publish-npm` with these
   arguments and `--approved-npm-sha256` set to the approved `approvalSha256`.
   **This publishes the version publicly.** If the response is lost, repeat the approved command with
   `--observe-only` to reconcile its intent without a registry write. Never delete
   the intent to force a retry.
3. Run `publish-github`. After checking the draft assets it rechecks the npm
   publication against that release ID, public Central report and package.
   Run `verify-public-service` followed by `verify-public-browser` with
   `--public-service DIR --public-service-sha256 REPORT_HASH --output NEW_DIR`.
   Keep the returned consumer report digest separately.
4. Add `publicBrowser` to the `prepare-activation` request. Its `path` names
   the consumer directory and `sha256` pins its report. The previous website
   version and GitHub release must match the retained activation and both
   live pointers. Deploy and verify the numbered edition before preparing
   latest.
5. Include this additional field in each subsequent latest preparation,
   promotion and closeout request. Paths are relative to the request file.
   Use the same evidence and journal throughout.

```json
{
  "browser": {
    "admission": "admission.json",
    "assets": "release-assets",
    "service": "public-service",
    "consumer": {"path": "public-browser", "sha256": "CONSUMER_REPORT_HASH"},
    "journal": "release-journal"
  }
}
```

Run `prepare-latest` and retain its approval digest. The private journal binds
that digest to the browser evidence and prior tags. The website receives
the existing public approval format. Deploy and verify website latest, then
run `promote-github-latest` with its activation approval.

Use the same request fields as `closeout` for `prepare-npm-latest` and
`promote-npm-latest`, changing the `command` field and retaining each request
digest. Run both with `documentation_publication.py`. The latter requires
`--approved-npm-sha256` naming the approved `approvalSha256` from the former.
It rechecks the completed GitHub promotion and current website before
moving npm latest. Finally run `closeout`. All three pointers and the
downloaded package must still match. Only this result marks the release ready.

## Recover an npm operation

Keep the same journal, command arguments and original approval. After a
successful CLI exit, the publisher checks immediately and waits up to two
minutes in total between reads while the preceding registry state remains
unchanged. Network time is additional. Unexpected versions, tags, metadata
or archive bytes stop verification. No read retries a write.

For a missing response or a delayed package, add `--observe-only` to
`publish-npm` or `promote-npm-latest`. This requires an existing intent and
the publisher login. It checks prerequisites again and records a matching
result without starting an interactive npm operation. If the state still
differs, check the organisation inventory and contact npm if necessary.
A 404, timeout or expired link alone cannot establish that a write failed.

### Expired authentication

Only use this procedure after independent review confirms the CLI ended
and the challenge expired **without approval**. A successful CLI exit,
processing notification, possible approval or unknown outcome requires
read-only reconciliation. Keep codes, tokens and challenge URLs out of
all records. Have the account holder ready when starting the command.

1. Set `OP` to `npm-publish` or `npm-latest`. The journal must contain the
   original `OP.intent.json` and the tool's `OP.unconfirmed.json` for that
   failed CLI invocation. Never manufacture a missing record.
2. Record redacted evidence of termination, the authentication outcome and
   the registry investigation in `OP.auth-evidence.txt`. In the same journal
   create `OP.auth-recovery.json` using the actual operation and SHA-256
   hashes of the three files. For publication the decision looks like this.

```json
{
  "operation": "npm-publish",
  "intentSha256": "SHA256_OF_ORIGINAL_INTENT",
  "failureSha256": "SHA256_OF_UNCONFIRMED_RECORD",
  "evidenceSha256": "SHA256_OF_REVIEWED_EVIDENCE",
  "processEnded": true,
  "authentication": "expired-without-approval",
  "decision": "authorise-one-new-challenge"
}
```

3. Obtain explicit approval of the decision file's SHA-256. Append
   `--approved-auth-recovery-sha256 DECISION_SHA256` to the original command.
   This is an operator decision. The CLI cannot establish what happened on
   the account holder's device. The publisher checks the original operation,
   owner, two-factor policy, registry and prerequisites under the shared lock.
   It reserves `OP.attempt-2.intent.json` before one new CLI invocation.
   If the original result is already visible it records that result instead.
   Never delete or replace an attempt record. After a second interruption
   use observation only and escalate any unresolved state.

### First publication

On 0.1.5 npm retained a temporary `0.0.0-stage` record and set both
`candidate` and `latest` on the first publication. Verification recognises
only the pinned placeholder metadata alongside 0.1.5, with no tags pointing
to the placeholder. The original release plan and journal record the early
tag as an observation. No separate npm tag write took place. Later releases
must preserve the previous latest tag until their explicit promotion.
