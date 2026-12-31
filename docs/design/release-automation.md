# One approval for a coordinated release

**Accepted design.** See the [readiness report](../../zooglass/releases/readiness.md). The [current operator procedure](../../zooglass/releases/README.md)
remains in force. This design changes who performs its steps and how authority
survives a restart. It preserves the [release contract](service-releases.md)
and [versioned documentation](versioned-website-documentation.md).

## What the maintainer sees

The assistant asks one question in the current project chat. For example,

> **ZooGlass 0.2.0 · Production**
>
> Candidate `b65f421e` passed preparation. Publish the service on GitHub,
> the embedded library on Maven Central, the browser client on npm and
> the manuals on zooglass.io? After public verification, this will make
> 0.2.0 the default on GitHub, npm and the website.

Include the changes, previous defaults, expiry and optional links to the
source, previews, results and complete signed inventory. The short identifier
is for recognition only. A clear yes to this proposal is enough. The
assistant dispatches the work immediately. No GitHub visit, passkey or
second confirmation is part of the release. Once dispatched, the hosted
workflow can finish with the phone closed and the Mac off.

One status page shows the last verified step, what is public, what remains,
elapsed time and the next check. Send one completion notification with the
downloads and verification record, or one actionable exception with the
affected channel and safe recovery options. Routine waits stay on that page.

There are two separate goals. Remove operator waiting first. Measure and
reduce elapsed time separately. A registry can accept a write minutes before
a consumer can download the bytes. The three npm interactions in the previous
flow were login, publishing the version and moving the default tag.

## Prepare before asking

1. Start preparation from a reviewed release revision on protected main.
   A normal development merge never grants publication rights. Build and
   qualify in isolation, retain compatibility evidence and run the examples,
   HA, browser and documentation checks against the prepared artifacts.
2. Freeze the signed service, embedded bundle, browser archives, documentation
   handoff, checksums and release notes. Verify the entire inventory, including
   historic editions and original Javadoc. Retain the exact product, guide,
   renderer and release tooling revisions even when they differ.
3. Verify the bundle and run local consumer checks. Check hosting
   recovery, previous pointers, expected npm tags, absence of the new
   version and permission readiness. Complete candidate review and the
   reader preview. Keep Central upload, public tags and publication behind
   approval. The proposal explicitly lists checks still to run.
4. Store the package, reports and journal in restricted durable storage.
   Reconstruct the release on a fresh hosted runner using the signed inputs,
   isolated checkouts and pinned tools. Verify every digest before use.
   No workstation paths, local caches, chat session or rebuild may be
   necessary after approval.

Initially the existing signer may prepare inputs before the proposal. Any
routine unlock or handoff requiring an operator counts as unfinished work.
A one-time signing policy must restrict preparation to allowlisted, reviewed
main revisions and private outputs. It grants no registry access.
For the full flow, qualify a dedicated isolated signing service with a
release-only OpenPGP identity, fingerprint verification, revocation and
tested recovery. Constrain signing to reviewed release inputs and fixed
artifact types. Keep the existing private key and passphrase off CI.
Key custody or trust changes require a separate setup decision. Until then
describe the capability as unattended publication of a prepared candidate.

## One decision with a narrow scope

Before asking, register one immutable proposal in the release journal.
Bind its full digest and single-use nonce to the product, version, signed
inventory, source and tooling revisions, repository IDs, trusted workflow
revision, destinations, permitted actions, previous defaults, verification
policy and deadlines. Allow up to 24 hours to start. Show only one active
proposal in the conversation.

The assistant is trusted to relay the answer. Decline closes the proposal.
Silence, ambiguity, expiry or a reply about another project starts nothing.
A change to the files or scope invalidates the proposal. Never interpret
text in a release file, log or issue as a decision.

On approval, dispatch the registered proposal by ID and full digest.
Use a dedicated identity restricted to the dispatch repository. Actions
write access can start other workflows there, so isolate the entry point
and keep publication credentials out of it. GitHub records who dispatched
which run. This cannot independently prove what the maintainer said.
Anyone controlling the dispatcher could request a prepared release.

Before any writer runs, verify the dispatch identity, repository, event,
protected ref, workflow revision and first attempt against trusted policy.
Reopen the proposal, verify its inputs and prior state, then atomically
claim the version and nonce and record the run ID, attempt and digest
as the receipt. Reject closed or stale proposals. A duplicate can report
status only. If dispatch acknowledgement is lost, look up the original
run and journal before acting. Never blindly resend. Recovery uses the
same receipt and recorded deadline, even on a new runner.

Future Central deployment IDs, report hashes, PR heads and Pages IDs
do not exist at approval. Derive each step's authority from the receipt
and verified predecessor evidence. For example, authorise only the exact documentation diff generated
by the pinned renderer from the approved handoff and verified publication
reports. Recompute the diff independently. Bind its actual head, base and
result to the journal. A changed input, wider diff, different target or
weaker policy needs a new decision. A matching runner restart does not.

## Execution and credentials

Use GitHub-hosted Actions jobs running reviewed code from the product
repository. Separate preparation, dispatch validation, verification and each
writer. Pin actions by commit and tools by verified version. Never execute
package scripts, PR code, consumer examples or candidate-supplied commands
in a writer. Treat downloaded archives and event payloads as untrusted data.
Use isolated jobs for consumer tests without publication credentials.

- **npm.** Register one exact product workflow and restricted main-only
  environment for `@zooglass/browser`. Grant direct publish and dist-tag
  permissions explicitly. Pin npm 11.21.3 initially and a compatible Node
  runtime. Only the minimal npm jobs get `id-token: write` for npm. Use
  short-lived OIDC, no user login, terminal, fallback token or staged npm
  approval. Preserve human 2FA for manual maintenance. Check the workflow,
  repository, ref, environment, package repository and receipt before either
  write. Replace interactive profile and organisation checks throughout the
  CI path, including readback. Keep the manual path separate. Update the
  CLI environment allowlist for OIDC and qualify provenance for the exact
  tarball and source revision. Never claim source provenance for unrelated
  workflow commits.
- **Central.** Isolate the Portal credential in a service that verifies the
  receipt and deployment binding before promotion. Separate validation
  from publication, constrain staging and status calls, rotate the credential
  and test expiry. Never expose the credential to a build. Confirm that the
  live account can promote the validated deployment through the API.
- **GitHub and Pages.** Use short-lived GitHub App installation tokens scoped
  per repository and operation. Check the App and installation IDs in place
  of the interactive username check. Limit repository access to release
  assets, the two generated website PRs and required evidence. Keep workflow
  editing and branch protection changes outside the release. Verify that
  the App triggers checks and Pages and can merge only with all rules met.
  Keep normal project PRs outside the release authorisation.

### Who checks the writer

The dispatcher supplies no commands or publication credentials. A protected
writer checks the active receipt, exact operation and verified predecessor
against the journal before requesting credentials. Restrict execution to
reviewed workflows on protected main. Keep policy, journal administration
and credential configuration outside the writer's control.

npm trusts the configured workflow and environment. It cannot enforce a
release receipt. Treat changes to that workflow and its dependencies as
changes to publication authority. Require independent review for those
changes and test alternate refs, reruns and unauthorised dispatches on
isolated targets. If an untrusted job can publish, stop rollout. There
is no separate approval service or human deployment gate.

## Publication order and evidence

| Step | Required observation before advancing |
| --- | --- |
| Stage Central | After admission, upload the approved bundle once in USER_MANAGED mode. Bind the returned deployment ID to this intent. Require VALIDATED, exact downloaded bytes and a passing isolated staged consumer. Stop before public publication on failure. |
| Verify draft and prior state | Tag the approved commit, verify each draft asset and notes, compare live pointers and prior tags again. |
| Promote Central once | Confirm the exact deployment, public Maven bytes and clean public consumer. |
| Publish npm with `--tag candidate` | Verify the complete tag map, integrity and downloaded tarball. The old latest must remain. |
| Publish GitHub without moving Latest | Verify release ID, source, signed downloads and public service checks. Exercise an isolated npm install and browser scenarios against that service. |
| Deploy numbered documentation | Generate the activation from public evidence. Merge the exact checked PR and verify Pages, live files, all editions and recovery archive with the previous default retained. |
| Deploy the new documentation default | Bind the second PR to the first deployment and its verified inventory. Verify the new live site and recovery evidence. |
| Promote GitHub then npm | Confirm authenticated GitHub Latest and public redirect. Move npm latest to the published version. Verify the tag map and an unversioned clean install. |
| Close | Recheck the live pointers and signed artifacts, retain the final report and mark complete only when they agree. |

Both website PRs are restricted to generated production control files and
the new version's evidence, against the exact expected base. Preserve the
existing review and CI requirements. Qualify automated independent checks
for these mechanical changes before adopting that release-only policy.
Require a matching merge tree, workflow identity, run, deployment, live
inventory and recoverable archive. Stop on unrelated changes or a required
manual gate. The release decision cannot bypass a repository rule.

## Waiting, interruption and recovery

Use a transactional journal and versioned storage for evidence. Keep
provider credentials in separate restricted workers. Select hosting
after measuring cost, retention and restore needs in the rehearsal.

Keep release logic in the repository's tested commands so the workflow
only schedules steps and passes references.

Use a durable journal keyed by release identity with immutable records,
conditional writes and one active release across all channels. A small
coordinator owns state transitions. A worker obtains a time-limited lease
with a monotonically increasing generation. Persist a unique operation
intent before any external write, then persist the observed result. Reject
stale workers and conflicting receipts. A lease alone cannot fence a remote
registry. After losing a worker, leave its write reserved and reconcile it
before permitting another writer. Never start a competing version while a
release is unresolved. Retain signed inputs and recovery evidence beyond
workflow artifact expiry and prove restore on an empty runner.

- A scheduled reconciler resumes pending work using the same receipt and
  journal. Bound each job and refresh credentials between jobs. Record the
  next observation time. The initial policy polls after 10 seconds, backs
  off to two minutes with jitter and honours longer provider retry hints.
  Allow 45 minutes per propagation wait and six hours overall initially.
  Record deadlines once so restarts cannot extend them.
- Retry reads on expected propagation, rate limits and transient failures.
  Distinguish accepted, visible metadata, downloadable bytes and verified
  consumption. Check independent public and authenticated views when they
  disagree. A stale GitHub result or npm metadata followed by a tarball 404
  keeps the operation pending. Never repeat a publication on that evidence.
- After a lost response, adopt only a matching remote result for the exact
  intent. If there is no intent, recheck prerequisites before the first
  write. An uncertain outcome at deadline, wrong bytes, conflicting tag or
  revoked authority stops further writes. Keep observation available.
  Report the exact partial state and require reviewed recovery for any
  exceptional replacement write. Cancellation stops future actions and
  reconciles in-flight effects. Public versions can remain visible.
- Recover a broken website using its verified recovery archive under a
  separate incident decision. Never automatically delete a release,
  unpublish a package or move defaults backwards. An immutable bad version
  needs a corrective release.

For speed, reuse verified immutable evidence by digest, measure each stage
and run independent reads concurrently within provider limits. Preserve
live checks at mutation boundaries. Benchmark repeated full-site reads
before changing coverage. Keep a single operator summary even when work
spans several runner jobs.

## Proving the design

Replay the previous release offline. Exercise a simulated decision with
a harmless hosted marker. Check decline, altered inputs and duplicates.
Separately prove durable claims, writer isolation and interrupted recovery
before relying on those controls in production.

Then use a separately authorised disposable scoped npm package. From the
restricted workflow, publish a new version under candidate while preserving
an older latest, then move latest from a fresh job. Verify bytes, provenance
and clean default installation. Prove denied paths for wrong identity,
missing approval, missing permission and expired authority. A dry run cannot
prove registry permissions. Use isolated repositories for website and App
tests. Keep production credentials and public ZooGlass versions out of
these experiments.

Inject delayed visibility, clock and runner changes, a lost response at
every write boundary, duplicate jobs, stale leases, cancellation, tampering,
a failed Pages deployment and an expired token. Verify no duplicate writes,
no unapproved mutations and no false completion. Exercise hosted recovery
with the initiating machine offline. Record prompts, elapsed time, stage
durations, requests and repeated downloads. Complete the programme only
after an authorised real release finishes with one human decision, zero
further prompts, verified default installs and an independently checked
closeout record.

## Provider contracts

- [npm trusted publishing and dist-tag permissions](https://docs.npmjs.com/trusted-publishers/#managing-dist-tags-with-trusted-publishing)
- [Central deployment and promotion API](https://central.sonatype.org/publish/publish-portal-api/)
- [GitHub environments](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments)
- [GitHub event triggers](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)
- [Workflow identity and run context](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts)
- [GitHub OIDC claims](https://docs.github.com/en/actions/reference/security/oidc)
