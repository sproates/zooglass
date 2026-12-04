# RabbitMQ client API qualification

A finite real-broker probe for the [proposed Java input profile](../../../docs/design/integrations/rabbitmq-client-qualification.md).
This is not an adapter and sends no publication to ZooGlass.

Requires Docker, Java 25 with javac and Python 3.9+. Prepare explicitly from the
repository root:

    docker pull rabbitmq@sha256:d74949457982b2e9d353f8c983f6b490b3b19b83c75209761c338df4c886fc52
    python3 adapters/rabbitmq/qualification/prepare.py /tmp/zooglass-rabbit-probe
    python3 adapters/rabbitmq/qualification/run.py /tmp/zooglass-rabbit-probe

Preparation downloads two SHA-256-pinned JARs from Maven Central and compiles only
ClientProbe.java. It does not resolve a Maven tree or build ZooGlass. The destination
must be new. Test execution checks the prepared inventory and source hashes, never
downloads or compiles, and uses the pinned image already present locally.
A manifest checks consistency, not publisher authenticity.

The runner owns a disposable single-node broker with a loopback-only AMQP port,
prefetch-one consumers and fixed test-only credentials. No management port is
published. Use --port to select another port (default 15673). Broker startup is
bounded to 60 seconds, probe execution to 90 seconds and JVM heap to 64 MiB.
Cleanup removes only its uniquely named, labelled container and anonymous volumes.
After an abrupt kill, inspect the zooglass.task=rabbitmq-client-qualification label
before removing an abandoned fixture; never prune unrelated containers or volumes.

The JSON pass record lists the observed API groups. Probe fixtures intentionally
include rejected input and a default-policy loss control. They do not qualify
ZooGlass receipts, journal recovery, TLS, broker failover or uninterrupted operation.
Do not copy the test credential or permissive broker user into a deployment.

Source ownership: prepare.py owns downloads/compilation and the identity manifest;
run.py verifies artifacts and owns broker lifecycle; ClientProbe.java owns the
bounded API assertions. The adapter implementation remains a separate delivery.
