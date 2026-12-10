# Historical embedded documentation audit

These draft retrospective guides cover published embedded 0.1.0–0.1.3 only.
They do not change published artifacts or create historical service distributions.
This record combines source review with the bounded execution described below;
it is not permission to mark an edition complete.

| Release | Immutable release source | Capability difference |
| --- | --- | --- |
| 0.1.0 | `5ca59abfc7fcdf526a12cb38f3e52994c79b402c` | First release: memory/SQLite, ordinary/fact fields, progress, retirement, pull subscriptions. |
| 0.1.1 | `48552c7f6f6f0c514adf4b0b6404ead8426d555f` | Documentation patch; supported behaviour/API unchanged. |
| 0.1.2 | `101f223b2e93a73e93cff1bcddd71f031cc795cc` | Documentation patch; binary JAR identical to 0.1.1. |
| 0.1.3 | `44dfe50d859958da000d8db57f4e632764468f58` | Adds `registerView` and `ViewRegistrationResult`; separate registration chapter. |

Read the release records and catalogue artifact hashes alongside this audit. Source
inspection compared `EmbeddedProfile`, `EmbeddedOptions`, `EmbeddedSubscription`
and `ConfigurationValidation` at all four tags: these files are byte-identical.
`RuntimeConfiguration` is identical through 0.1.2; its 0.1.3 change adds contextual
view parsing used by registration, not a new configuration family. The 0.1.3
public facade adds registration; historical common chapters do not call that API.

The common tutorial is adapted from the current manual's complete Java program.
Its `open`, `publish`, `snapshot`, options and close calls exist in all four releases.
Its ordinary runtime configuration uses the unchanged validated profile. The exact Java code block matches the program executed against all four hash-verified
published libraries and their prepared dependency pins. Memory, fresh SQLite and
separate-process restart passed for each. Public API inspection also confirms that
only 0.1.3 exposes `registerView`. No runtime builds or downloads were required. The tested binary SHA-256 values
are recorded below and agree with the public release catalogue.

Version-specific setup pages select exact Maven coordinates. The 0.1.1 original
Javadoc embeds a 0.1.0 dependency; 0.1.2 embeds 0.1.1. Setup pages disclose those
historical inconsistencies. Original Javadoc archives remain byte-preserved, and
rendered API pages should carry an edition-specific notice pointing to corrected
setup. Historical `main` links must not become authority for old capabilities.

The original integration recipe does not exist at the 0.1.0 source tag. Later copies
still open with 0.1.0 setup; the 0.1.3 copy also contains registration. The drafts
therefore separate version setup, common supported material and 0.1.3 registration
instead of republishing that mixed recipe as four complete manuals.

## Qualification and remaining publication gates

- Retrospective export plans pin the reviewed guide source and retain each original release/artifact identity.
- Check matching queue/profile rejection and subscription contracts using existing
  release evidence; do not imply current candidate checks establish them historically.
- For 0.1.3, retain registration/pending-intent recovery evidence; earlier plans must
  omit the registration topic and version switching must report it unavailable.
- Detailed configuration/progress/facts/SQLite references passed historical semantic review, including the pending-capacity correction below.
- All five preview editions pass local link/anchor validation across 353 HTML pages. Browser checks cover corrected setup, preserved original APIs and unavailable registration topics with JavaScript disabled.

The execution evidence covers the tutorial paths, not a repeat of every historical
runtime campaign. Historical completion, publication integration and owner visual
acceptance remain separate gates.

## Published binary pins used for tutorial execution

| Version | Library SHA-256 |
| --- | --- |
| 0.1.0 | `d9879bc1b1bf272ead11d5a7ae1f0b49937bf3fb247e06222db3606d40d09201` |
| 0.1.1 | `422b2b30d380ac39c78d6f0bd96bfd4b687a4b0ec2ea585a28175dd49922d0df` |
| 0.1.2 | `422b2b30d380ac39c78d6f0bd96bfd4b687a4b0ec2ea585a28175dd49922d0df` |
| 0.1.3 | `bca1405fc00214fb8634fbd61e6a276dce8bc3d7f15ca6d93096b8665ce02514` |

The on-site historical references adapt the shared configuration, publications,
progress, facts and SQLite material. Service endpoint commands and tenant adoption
were removed; Java outcomes replace network failure semantics. Source comparisons
show that the shared strategy and storage implementations did not change between
0.1.0 and 0.1.3; the intervening runtime changes concern view registration and its
configuration diagnostics. Historical source/schema explanations do not imply an
upgrade qualification from an earlier public embedded release before 0.1.0.

The pending-capacity correction was also executed against all four published
libraries: with one pending slot, the first pre-create fact-floor reservation is
accepted and a second entity is rejected with `pendingViewLimit`. Ordinary
progress-only state remains distinct. The corrected references passed re-review.
