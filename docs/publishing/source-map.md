# Documentation publishing source map

Core owns pinned technical content and artifact provenance. The separate website
repository owns layout, navigation, Markdown rendering and Javadoc presentation.

```mermaid
flowchart TD
  catalogue["catalogue.json"] -->|edition identities and explicit incomplete status| schema["catalogue.py"]
  browser["browser_edition.py"] -->|browser archive pins and service chapter| schema
  browser -->|derived candidate plan| export
  transferBrowser["Verified browser transfer"] -->|ZIP and npm tarball| prepare
  prepare["prepare.py"] -->|validate selected edition| schema
  prepare -->|explicit download or pinned local candidate| inputs["prepared evidence and original Javadoc"]
  handoff["handoff.py"] -->|pinned request and resumable edition exports| export
  handoff -->|closed immutable preview handoff| transfer["handoff.json + edition bundles"]
  transfer -->|explicit verified import| website
  plans["plans/version.json"] -->|topic IDs, profiles and exact guide revision| export["export.py"]
  export -->|offline revalidation| prepare
  export -->|pinned blobs and Markdown version expansion| git["pinned Git source"]
  manuals["zooglass/docs/service/*.md"] -->|service walkthrough, operations and integrations| git
  references["zooglass/docs/{protocol,storage,access,HA} guides"] -->|versioned detailed references and applicability| git
  profiles["zooglass/docs/configuration-profiles.md"] -->|profile applicability and shared strategy inventory| git
  embedded["zooglass/docs/embedded/*.md"] -->|Java quick start, HTTP example, ownership and controls| git
  history["historical/{version,common}/*.md"] -->|audited retrospective guides; registration only where released| git
  export -->|deterministic preview content and file inventory| bundle["content.zip + retained SHA-256"]
  bundle -->|offline import| website["website renderer and version navigation"]
```

Preparation checks the release evidence chain and Javadoc inventory. Export never
fetches dependencies or reads mutable guide files from the checkout. Bundle
verification requires the independently retained archive hash and expected edition;
it checks the exact content inventory and original Javadoc identity.
