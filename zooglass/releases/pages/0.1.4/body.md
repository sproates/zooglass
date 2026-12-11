ZooGlass maintains live views from events produced by independent systems. You can run it as a standalone service or embed it in a Java application.

## Run the service

**[Download ZooGlass 0.1.4 for Java 25](https://github.com/sproates/zooglass/releases/download/v0.1.4/zooglass-0.1.4-service.zip).** The ZIP includes the executable JAR, example configurations and startup instructions. You don't need Maven or a source checkout.

Follow the [installation and first-view guide](https://zooglass.io/documentation/0.1.4/service/getting-started/) to verify the download and extract it. From the extracted `zooglass-0.1.4` directory, start the Orders example. These commands use a POSIX shell; the guide includes PowerShell instructions:

```sh
java --enable-native-access=ALL-UNNAMED -jar zooglass-0.1.4.jar \
  --server.address=127.0.0.1 --server.port=8080 \
  --zooglass.config="file:$PWD/examples/orders-memory.json"
```

In a second terminal in the same directory, check readiness. Once the health response reports `UP`, run the example client to send events and see the resulting view. The client needs Node 26:

```sh
curl --fail http://127.0.0.1:8080/actuator/health
node examples/run-example.mjs orders
```

Start a fresh Orders process before repeating the example. It listens only on your machine. The [service documentation](https://zooglass.io/documentation/0.1.4/service/) covers configuration, persistence, connecting your own sources and deployment.

## Use the Java library

For an existing Java 25 application, add the library from Maven Central:

```xml
<dependency>
  <groupId>io.zooglass</groupId>
  <artifactId>zooglass-embedded</artifactId>
  <version>0.1.4</version>
</dependency>
```

Start with the [embedded Java guide](https://zooglass.io/documentation/0.1.4/embedded/getting-started/) and [API reference](https://zooglass.io/documentation/0.1.4/embedded/api/io/zooglass/embedded/package-summary.html).

## What changed in 0.1.4

- First coordinated release of the service and Java library, with matching versioned documentation.
- Service distribution with runnable Orders and persistent SQLite Sales examples.
- Javadoc uses this release's Maven coordinates and version. The supported embedded API and five runtime dependencies are unchanged from 0.1.3.
- Service HTTP and WebSocket components use Tomcat 11.0.30.

**Upgrading a SQLite store?** Stop its sole owner and take a consistent backup first. Don't assume an older version can reopen an upgraded store. Rollback uses the previous binary and its backup, losing any later writes.

<details>
<summary>Other downloads and verification</summary>

The service ZIP above is the usual starting point. The separate JAR is for users who already have their own configuration. The Java library is distributed through Maven Central.

`SHA256SUMS` and `SHA256SUMS.asc` verify the JAR, service ZIP and distribution manifest. Follow the installation guide to verify the signing identity and downloaded files.

The documentation archives, release package and JSON manifests retain documentation and release-verification material; you don't need them to run the service or use the library.

This release was checked for reproducibility, compatibility with the published 0.1.3 library and SQLite store, extracted examples, protected access, PostgreSQL interoperability, browser and Kafka/RabbitMQ examples, and fourteen bounded HA cases.

[Original release notes](https://github.com/sproates/zooglass/releases/download/v0.1.4/release-notes.md) · [Runtime source](https://github.com/sproates/zooglass/commit/269add5790936fb581f28a21723a5cbb4c82d2a3)

</details>
