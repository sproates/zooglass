# Distributing the browser viewer

The [viewer](../../../clients/browser/README.md) is experimental. Local packaging
is available. The [signed rehearsal](../../../zooglass/releases/README.md#rehearse-browser-downloads)
checks a coordinated candidate. [Offline release checks](../../../zooglass/releases/README.md#browser-release-checks)
define the evidence required for the first browser version. A numbered documentation preview is available locally. Registry publication and public release assets remain planned. No browser package was part of ZooGlass 0.1.4.

## Two ways to use the same code

A developer with a build tool can install the npm tarball and import
`@zooglass/browser`. TypeScript resolves the declarations through the same
package entry point. A developer serving static files can unpack the ZIP,
open the included Orders page and copy its relative import into a module
script. Both paths use the same native modules and shared number decoder.

The [preparation tool](../../../clients/browser/release/prepare.py) compiles
into a fresh directory. It accepts only the known JS and declaration files.
It stages the package separately so the source directory stays private.
The ZIP includes the example instead of the declarations. Both include the
licence and [usage guide](../../../clients/browser/release/usage.md).

```mermaid
flowchart LR
  source["Browser sources and shared codec"] -->|compile once| modules["Checked module inventory"]
  modules -->|JS and declarations| npm["npm tarball"]
  modules -->|JS and order page| zip["Static ZIP"]
  npm -->|install offline| app["Independent TypeScript application"]
  zip -->|serve beside ZooGlass| page["Plain browser"]
```

The [archive checks](../../../clients/browser/release/test_distribution.py)
compare two independent preparations and verify the contents against the
files used by the browser suite. SHA-256 checksums detect changes. Release
authentication will require the signed coordinated package.

## Proposed release contract

Extend the [coordinated release](../service-releases.md) from the first
edition that includes the viewer. Use the same source commit, tag and version
for service, embedded library and client. Include browser API, numeric types,
minimum browser targets and wire compatibility in the shared version decision.
Older releases keep their original manifests and downloads.

1. **Prepare.** Verify control of the npm scope and publishing identity before
   choosing the public name. Record Node, npm and TypeScript versions. Build
   twice from the pinned source. Require identical archives. Bind both hashes
   and sizes into the signed release inventory and GitHub draft. Keep the npm
   tarball as a release asset so the exact package can be installed offline.
2. **Qualify.** Install that tarball in a clean application. Check the public
   exports and declarations. Serve the extracted ZIP with the candidate service
   and run the Orders walkthrough in all three engines. Check protected access
   and compatibility with the prior supported service. Verify the documentation
   examples against these same bytes before any public write.
3. **Publish.** Extend the release journal with the registry name, version,
   integrity and previous distribution tags. After approval, publish the
   qualified tarball under a non-default tag. This makes the version public.
   Read it back and compare the downloaded bytes before completing GitHub
   publication. A non-default tag does not make a package private.
4. **Verify and promote.** Verify the public GitHub assets, registry tarball,
   installed consumer, static page and numbered website edition. Only then
   advance the latest pointers. Check the observed previous value before each
   change. Record and verify every change separately.

The [offline recovery rehearsal](../../../zooglass/releases/README.md#rehearse-browser-publication-and-recovery)
models interrupted operations and checks the two browser downloads. Its
external observations are synthetic. The [publication procedure](../../../zooglass/releases/README.md#publish-a-browser-release)
uses separate approvals for the public version and latest tag. The first
public browser release remains pending.

Publication across registries cannot be atomic. On interruption, inspect the
actual version and tags before retrying. Resume a matching publication.
Stop on different bytes, changed ownership or an unexpected tag. Never
overwrite a published version or silently rebuild it. If an immutable
publication is wrong, issue a corrected coordinated version.

## Website

The [offline asset builder](../../../zooglass/releases/README.md#prepare-browser-release-assets-offline)
checks the same ZIP and tarball hashes as the numbered documentation.
The [edition tool](../../publishing/README.md#add-a-browser-edition) adds a
service chapter to future editions. The chapter covers the versioned install command, ZIP and checksum, a working order page,
public recovery, protected clearing and the tested browser matrix. It retains the
direct WebSocket walkthrough for readers implementing the protocol themselves.
Only editions that ship the client should offer its downloads. Switching to
an older edition should take readers to its service guide or edition overview.
