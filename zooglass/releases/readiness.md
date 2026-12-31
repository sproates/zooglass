# Can one approval release ZooGlass?

**30 December 2026 · Rehearsal only.** Keep production on the
[operator procedure](README.md). The [design](../../docs/design/release-automation.md)
now uses one decision in the project chat. The assistant relays that
decision. The dispatch identifies the executor and candidate, without
independent evidence of the human reply.

## Hosted rehearsal

The sandbox used a **simulated yes** for ZooGlass demo-1. The only permitted
effect is a message in a job summary. The [sandbox workflow](https://github.com/sproates/zooglass-release-check/blob/edb7455080e96f7dbd5c3cbfc39dd0d7b770ff18/.github/workflows/chat-rehearsal.yml)
has no checkout, publication
credentials or token permissions. The local driver accepted only an explicit
approval and the frozen SHA-256. Decline, an unclear reply and a changed
proposal file produced no dispatch.

The hosted check recomputes the digest from the scope, repository, actor,
workflow reference, revision and allowed run and attempt. Two deliberate
test dispatches bypassed the local driver to exercise rejection on GitHub.
All three runs completed on the reviewed revision. The validation logs
confirmed the outcomes below. Only the matching request ran the final step.

| Request | Run | Observed result |
| --- | --- | --- |
| Matching proposal | 52840049223 | Accepted, recorded once |
| Same proposal again | 52840178554 | Duplicate, marker skipped |
| Altered scope digest | 52840184089 | Changed candidate, marker skipped |

All three runs were green, including both rejections. This sandbox reserves only run 1, attempt 1
of a new workflow. Even an invalid first request consumes the slot.
Production needs an atomic claim per proposal in the journal. This exercise
cannot prove assistant interpretation, restricted dispatch credentials,
registry access, writer isolation or durable recovery.

## Offline baseline · 29 December 2026

The original experiment modelled both GitHub review and an independent
approval service in memory. Those assumptions are historical. The ordering and
recovery cases remain useful for testing the new approach.

### Evidence and repeatability

From the repository root with Python 3.11 or newer, run the synthetic tests
without credentials or prepared Java artifacts.

```sh
python3 -B zooglass/releases/test_release_rehearsal.py
python3 -B zooglass/releases/test_release_replay.py
```

With the **original retained 0.1.6 release directory**, also run the
following command. Public downloads alone do not contain the operator
journal. Keep that directory private.

```sh
python3 -B zooglass/releases/replay_release.py /path/to/retained-release
```

The reader pins a fixed inventory of historical JSON records before
interpreting any fields. It hashes the package manifest, admission request,
Central bundle, 15 public assets, redacted recovery evidence and both site
archives. It cross-checks the recorded staged and public consumer results,
npm integrity and intent links, GitHub assets, website inventories and
closeout. It needs no provider client. It does not rebuild, verify signatures
again, fetch the live site or execute a package. A mismatched inventory
stops the exercise. Never change the pin to accommodate an unexplained diff.

The original records matched with network and filesystem writes denied.
Both site reports contained 886 files and matched their deployment inventories.
The final report hash was
`38d6102fc76e62769c479ad7e8467320ad3d0c0e9f8a580d59ef4a9b13ca8912`.

The two traces then project the verified outcomes onto the proposed policy.
They are separate from the real sequence, which used an interactive login,
a missed challenge, a reviewed replacement and a final tag challenge.

| Simulated case | Required outcome |
| --- | --- |
| Approve the registered candidate | One decision, ten ordered operations, one reservation per operation |
| Replace worker after npm candidate reservation | Original worker fenced, replacement observes that intent and proceeds to closeout |
| Decline or lose authority | No new reservation, including after replacement |
| Wrong candidate, intent, generation or predecessor | No progress |
| Altered workflow skipping local checks, wrong ref, issuer, event, repository or dependency | Independent model rejects the request |
| Protection disabled, bypassed or offline | Model grants no reservation |

The model assumes honest provider observations and an independent authority
that survives a worker change in memory. It does not verify tokens, restart
the authority, prevent remote writes by an already running process or test
real phone rendering. The historical inventory includes future results.
It is a regression fixture, never an input to a live approval.

## Where the current process depends on a person

| Boundary | Current code or evidence | Required change and minimum authority |
| --- | --- | --- |
| Preparation and signing | [Admission](admission.py) reopens checkouts, prepared harnesses and report paths. A local signer supplies OpenPGP signatures. | Read reviewed revisions and pinned dependencies. Allow an isolated signer to sign only admitted artifact types for eligible revisions. No publisher credentials in builds. |
| Review | [Coordinated CLI](coordinated_publication.py) takes operation-specific approval hashes. | One chat decision for a frozen proposal. Validate dispatch identity and policy, then claim the proposal once in the journal. Derive later authorisations from verified predecessors. |
| Central | [Staging](central_publication.py) and [promotion](../embedded/central.py) use a credential-owning client and exact package, bundle and consumer pins. | Confine the Portal credential to an isolated worker. After review, allow USER_MANAGED upload, status, staged download and one promotion of the bound ID. No automatic drop or replacement. |
| npm | [Owner checks](npm_owner.py) require a user profile and organisation roster. [Registry writes](npm_registry.py) require a terminal and suppress provenance. [Publication](browser_publication.py) and [closeout](browser_closeout.py) both depend on this path. | Separate CI identity checks from manual recovery. Permit OIDC only in the dedicated product workflow with the protected environment. Preserve manual 2FA. Verify tags, provenance and public bytes without credentials. |
| Release and website | [GitHub mutations](github_client.py) check an individual login. Pages needs two controlled PRs and [deployment evidence](pages_evidence.py). | Mint repository-scoped App tokens for contents on the product and contents plus pull requests on the website. Read checks, Actions, deployments, metadata and run history where required. No workflow editing, admin or protection bypass for the publisher. |
| Defaults and closeout | [Latest checks](documentation_closeout.py) recheck the live site and previous intent. GitHub's anonymous API temporarily disagreed with its public redirect. | Use authenticated read evidence and a separate public redirect check. Reconcile existing intents without reissuing writes. Preserve reports and verify an unversioned install. Include root and component README versions and links in the release audit. |

During 0.1.6 the npm CLI returned success before metadata appeared. The
tarball was still unavailable after metadata became visible. The two-minute
readback ended too early. A waiting job should report those states separately
and resume polling from its recorded deadline. A 404 cannot authorise a
second write. Use the [design's recovery limits](../../docs/design/release-automation.md#waiting-interruption-and-recovery).

## Runner and custody requirements

- The current [Java CI job](../../.github/workflows/zooglass.yml) is read-only
  on Ubuntu with a 20-minute timeout. Keep it for contract checks. It cannot
  own a multi-provider release. The [Pages workflow](https://github.com/sproates/zooglass-website/blob/936c61417fcd4c4e5e6fd9196cd6680a3bd3f23f/.github/workflows/pages.yml)
  already separates build and deployment. Keep Pages write and identity
  permissions confined to its deploy job. Pin actions and tool downloads
  before enabling publisher jobs.
- Recreate clean product, guide and website checkouts at their individual
  commits. Retain the original request layout and relative references,
  public verification key and fingerprint, signed package, Maven seed,
  candidate and prepared harness, HA fault agent, all qualification reports,
  original Javadoc, handoff and preview, notes, previous activation, site
  recovery archives, approvals, intents, results and final report. Keep
  personal caches, private keys and login sessions out of the transfer.
- Test restoration with JDK 25, Maven wrapper and offline dependencies,
  Python, GnuPG, Node 26, pinned npm, the browser toolchain and its three
  engines, and isolated HA services. Prove portability of platform-specific
  evidence or prepare on the target platform from the outset. Never silently
  replace signed bytes after approval.
- Assign separate custodians or roles for signer recovery, workflow policy,
  object storage and provider credentials. Prove encrypted recovery and
  revocation with disposable keys first. The actual signing identity remains
  with its existing custodian. A tested restore, credential rotation and a
  decision about hosted signing are prerequisites for unattended operation.

## Threats that determine whether to proceed

| Failure or attack | Control and hosted test still required |
| --- | --- |
| A maintainer approves different bytes or a rerun inherits approval | Freeze scope, digest, nonce and deadline before display. Bind the receipt to the first valid dispatch. Reject a changed manifest, actor, run or expired receipt. |
| A changed workflow asks npm directly | Treat protected workflow maintainers as trusted. Prove that untrusted changes cannot reach a privileged job. Try omitting every in-job check, changing a pinned action, using a fork, another environment or an unapproved operation. |
| Branch rule removed or environment recreated under the same name | npm trusts workflow configuration independently of the journal. Model denial alone cannot guarantee provider denial. Restrict administration, audit trust changes and test rule loss on isolated targets. If access remains possible outside the accepted trust boundary, stop. |
| A valid writer attempts a different operation | npm permissions are broader than a single release intent. Constrain the reviewed workflow to a fixed command and package, immutable inputs and no scripts. Test a substituted target and pin all dependencies. |
| An expired worker races its replacement | Persist reservation before dispatch. Test concurrent and duplicate jobs, crash after each remote write, lost replies and stale observations with a transactional store. |
| A deployment or release asset changes externally | Check exact base, diff, merged tree, release ID, inventory, live manifest and prior defaults. Preserve partial state and stop. |
| A token, archive or signing key leaks | Isolate signers and writers from consumers, redact logs, scope retention, remove access and rehearse revocation and restore. |

## Feasibility, costs and next experiment

[GitHub-hosted standard runners](https://docs.github.com/en/billing/concepts/product-billing/github-actions)
in public repositories have no runner-minute charge. That is the starting
compute estimate, conditional on keeping sensitive artifacts out of public
workflow logs and storage. Larger runners and private compute need a separate
estimate. The retained assets occupied about 176 MiB and the two recovery
ZIPs about 70 MiB each. Twelve equivalent releases would retain about
3.7 GiB for those items alone, before reports, harnesses, replicas and
backups. Budget separately for storage, egress, the App, journal, signing
and monitoring. No hosting supplier or paid tier has been selected. Measure
runner minutes and transferred bytes on isolated infrastructure before
committing to recurring costs.

At the original inspection, product main required CI, the website had
a Pages branch policy and neither had the full writer controls. Qualify
the protected workflow, dispatch permissions and writer isolation before
granting publication rights on isolated targets.

Then, with separate setup authority, use a disposable package with an older
default. Grant [npm trusted publishing](https://docs.npmjs.com/trusted-publishers/#managing-dist-tags-with-trusted-publishing)
direct publish and dist-tag permissions explicitly. Pin npm 11.21.3 initially.
Prove both operations in separate hosted jobs without login, token fallback
or further review. Exercise [Central's API](https://central.sonatype.org/publish/publish-portal-api/)
and App-driven website delivery separately. Keep production disabled until
all independent checks, recovery and key custody requirements pass.
