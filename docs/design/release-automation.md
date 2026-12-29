# One approval for a coordinated release

**Accepted design.** See the [readiness report](../../zooglass/releases/readiness.md). The [current operator procedure](../../zooglass/releases/README.md)
remains in force. This design changes who performs its steps and how authority
survives a restart. It preserves the [release contract](service-releases.md)
and [versioned documentation](versioned-website-documentation.md).

## What the maintainer sees

When a candidate is ready, open one GitHub deployment review on a phone.
See the version, changes, source, previews, test results, current defaults,
destinations and a link to the exact signed inventory. Approving it authorises
publication of that candidate and promotion of all three defaults when their
checks pass. The maintainer can then close the phone and turn off the Mac.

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
   approval. The review explicitly lists checks still to run.
4. Store the package, reports and journal in restricted durable storage.
   Reconstruct the release on a fresh hosted runner using the signed inputs,
   isolated checkouts and pinned tools. Verify every digest before use.
   No workstation paths, local caches, chat session or rebuild may be
   necessary after approval.

Initially the existing signer may prepare inputs before the review. Any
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

Use one protected GitHub environment review on the product repository.
The sole reviewer must be able to approve a preparation they initiated.
Restrict deployments to protected main, disable bypass and prove the phone
path under the actual repository rules. Present the manifest digest and
preview before the review. The gated job can only record the decision.

GitHub review history identifies a run. It does not sign an artifact hash.
Before displaying a review, register exactly one immutable manifest digest,
environment ID and single-use nonce against a new run. Accept only attempt
one. Verify the gated job's signed OIDC issuer, audience, repository ID,
ref, workflow SHA, environment, run ID and attempt against that registration,
and check the allowed reviewer and decision in GitHub's review history.
Use a dedicated audience for this job and deny registry access. Reject
stale, conflicting or absent evidence. Resume in a separate execution
using the recorded receipt. Never use a reviewer rerun to authorise work.

Bind the decision to repository ID, reviewed workflow revision, run and
attempt, reviewer ID, candidate digest, version, source and tooling revisions,
Central bundle and coordinates, prior release and site identities, expected tag map,
target repositories, allowed operations, verification policy and expiry.
Record rejection as terminal. The decision service verifies GitHub's review
and run evidence and atomically issues one immutable receipt. A rerun cannot
mint a second receipt. Give the approval a proposed 24-hour window to begin.
Once started, allow only that release to progress within its recorded deadline.

Future Central deployment IDs, report hashes, PR heads and Pages IDs
do not exist at approval. Derive each step's authority from the receipt
and verified predecessor evidence. For example, authorise only the exact documentation diff generated
by the pinned renderer from the approved handoff and verified publication
reports. Recompute the diff independently. Bind its actual head, base and
result to the journal. A changed input, wider diff, different target or
weaker policy needs a new decision. A matching runner restart does not.

## Execution and credentials

Use GitHub-hosted Actions jobs running reviewed code from the product
repository. Separate preparation, the approval job, verification and each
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

npm trusts a configured workflow and environment. It cannot check the
release receipt. Use a separate execution environment protected by an
independently deployed GitHub App. The App must verify the active receipt,
reserved operation, exact workflow and dependency pins, event, repository,
ref and job identity before the job can start. Bind the grant to that
execution. Use one writer operation per execution and no untrusted jobs in
that environment. Enforce main-only access and disable bypass. Keep the
App, approval store and policy changes outside the writer's control.
Protect workflow and trust changes separately from normal releases.
Independent review applies to setup and changes to the automation. The
per-release check is automatic, with no second human reviewer.

GitHub custom deployment protection is in public preview. Prove the rule
can distinguish the required executions, including resumed runs, and test
a modified workflow omitting all in-job checks. Verify no alternative ref,
environment, token or dispatch path can publish. If the App is unavailable
or cannot enforce the policy, block rollout. Test loss of protection and
document how to revoke trust before maintenance. Neither repository currently
has a complete release environment configuration.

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

Start with a small hosted GitHub App for the review and execution policy,
a transactional store for the journal and a versioned object store for
evidence. Keep provider credentials in separate restricted workers. Select
hosting after measuring cost, retention and restore needs in the rehearsal.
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

First prove the review, receipt, independent gate and interrupted recovery
with every external write disabled. Replay the previous release offline
before enabling even a test publisher.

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
- [GitHub environments and reviewer rules](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments)
- [GitHub event triggers](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)
- [Workflow review history](https://docs.github.com/en/rest/actions/workflow-runs#get-the-review-history-for-a-workflow-run)
- [GitHub OIDC claims](https://docs.github.com/en/actions/reference/security/oidc)
