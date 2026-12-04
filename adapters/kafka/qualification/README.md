# Kafka client API qualification

This is a finite API probe for the [proposed Java Kafka adapter](../../../docs/design/integrations/kafka-client-qualification.md).
It is not an adapter, service integration test or production support claim. It creates
and removes disposable topics/groups inside its own single-broker container.

Prerequisites: Docker, Java 25 with `javac`, Python 3.9+ and a free loopback port.
No ZooGlass service artifact is involved. Preparation compiles only the probe;
the runner never builds Java or downloads dependencies.

From the repository root, explicitly prepare the pinned broker and client artifacts:

```sh
docker pull apache/kafka@sha256:1213eb3943d551e5ed1fca7a4e109001cee35770b66a02a0c37a8964efe09b69
adapters/kafka/qualification/prepare.sh /tmp/zooglass-kafka-probe
```

The destination must not exist. Preparation extracts the client and dependencies
from that image, compiles `ClientProbe.java`, and records a local manifest of source,
class and library hashes. The manifest checks consistency, not publisher authenticity.

Run the prepared probe:

```sh
python3 adapters/kafka/qualification/run.py /tmp/zooglass-kafka-probe
```

Use `--port 19093` if the default 19092 is occupied. The runner refuses changed
artifacts/source, uses the pinned local image, waits at most 60 seconds for broker
readiness, and gives the probe 90 seconds. Preparation and execution each remove
their own container and anonymous volumes on ordinary success or failure. Abrupt
termination or Docker daemon failure can leave a container. Check the
`zooglass.task=kafka-client-qualification` label and confirm that the fixture
is abandoned before using `docker rm -fv CONTAINER_ID` on that container.
No shared broker or cloud account is used.
The test listener binds only to loopback and has no TLS/authentication; production
security behaviour is qualified separately by the adapter TLS/SCRAM proof.
The broker defaults to a 65536-byte decompression bound; probe topics explicitly
use 131072 bytes so the deliberate 65536-byte oversized-fetch record remains valid.
That API probe limit is not the adapter profile. Broker and client JVMs disable
Base64 intrinsics pending a patched JDK; see [security maintenance](../README.md#security-maintenance).

A passing JSON result names the observed API checks. The test deliberately proves
that fetch-byte limits allow an oversized first batch. It also checks manual offsets,
replay, aborted transaction gaps, pause/resume, topic recreation, exact large
checkpoint round trips and a bounded unavailable-broker operation. It does not claim
that a producer acknowledgement or consumer checkpoint means ZooGlass has applied
anything. No ZooGlass publication is sent.

```mermaid
flowchart LR
    S[ClientProbe.java] -->|Explicit compile| P[prepare.sh]
    I[Pinned Kafka image] -->|Extract exact client JARs| P
    P -->|Classes, libraries and identity manifest| A[Prepared directory]
    A -->|Verify hashes and source| R[run.py]
    R -->|Own bounded local fixture| B[Disposable Kafka broker]
    R -->|Run prepared probe| C[ClientProbe class]
    C -->|Independent API assertions| B
    C -->|Pass record or failure| E[Console evidence]
```
