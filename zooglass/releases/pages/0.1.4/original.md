# ZooGlass 0.1.4

ZooGlass 0.1.4 is the first coordinated release of the standalone service and embedded Java library. Both use the same runtime source and release version, with [versioned service guides, embedded guides and Javadoc](https://zooglass.io/documentation/0.1.4/).

The service distribution includes an executable JAR, runnable Orders and SQLite Sales examples, startup instructions, licence texts and third-party notices. Run it with Java 25; the bundled example clients use Node 26. No source checkout or Maven build is needed to run the service.

The service includes Tomcat 11.0.30, with the HTTP and WebSocket components on the same reviewed patch version.

For an existing Java application, use `io.zooglass:zooglass-embedded:0.1.4`. The supported embedded API and five runtime dependencies are unchanged from 0.1.3. Generated Javadoc now uses the release's own Maven coordinates and version. Service and library packaging identify the same [source commit](https://github.com/sproates/zooglass/commit/269add5790936fb581f28a21723a5cbb4c82d2a3).

Release qualification covers reproducible build pairs, compatibility with the published 0.1.3 library and SQLite store, the extracted service examples, protected access, PostgreSQL interoperability, browser and mixed Kafka/RabbitMQ examples, and fourteen bounded HA cases. The evidence distinguishes these checks from registry download verification and publication status.

Before upgrading an existing SQLite store, stop its sole owner and take a consistent backup. Compatibility is directional: do not assume an older version can reopen a store after an upgrade. Rollback uses the previous binary and its backup and may lose later writes.

The service release includes signed checksums. Verify the signing identity and `SHA256SUMS.asc`, then check the downloaded JAR, service ZIP and distribution manifest against `SHA256SUMS` before use. Historical versions 0.1.0–0.1.3 remain embedded-only releases.
