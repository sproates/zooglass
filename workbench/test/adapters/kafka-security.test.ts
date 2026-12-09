import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import {
  access,
  mkdtemp,
  readFile,
  readdir,
  rm,
  writeFile,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import {
  secureBroker,
  recordingRelay,
  fingerprint,
} from "./kafka-security-support.js";
import { protectedAuthority } from "../browser/support/protected-authority.js";
import { startZooGlassSession } from "../../src/service/zooglass-session.js";
import {
  bearer,
  classpath,
  execute,
  java as contractJava,
  root,
  rows,
} from "./kafka-support.js";

test(
  "Kafka TLS, SCRAM and ACL refusals preserve target resolution and checkpoint ownership",
  { timeout: 240000 },
  async (t) => {
    await execute("python3", [join(root, "artifacts.py"), "--check"]);
    assert.match(
      (await contractJava("SecurityContractTest", [])).stdout,
      /security configuration contract passed/,
    );
    const directory = await mkdtemp(join(tmpdir(), "kafka-security-"));
    t.after(() => rm(directory, { recursive: true, force: true }));
    const password = randomBytes(24).toString("hex"),
      wrongPassword = randomBytes(24).toString("hex");
    const broker = await secureBroker(t, directory, password);
    const { details } = broker;
    const authority = await protectedAuthority(t);
    let operatorPort = 0;
    const service = await startZooGlassSession({
      configuration: {
        contractVersion: 2,
        storage: "sqlite",
        maxStreams: 10,
        identityWindow: 10,
        maxHistoryEntries: 10,
        sources: [{ id: "feed", epoch: "run" }],
        views: [
          {
            id: "view",
            fields: {
              value: {
                sourceId: "feed",
                type: "reading",
                mode: "latestBySequence",
              },
            },
          },
        ],
      },
      databasePath: join(directory, "runtime.sqlite"),
      protectedAccess: {
        keyStore: authority.store,
        keyStorePassword: authority.password,
        trustStore: authority.trustStore,
        trustStorePassword: authority.password,
        tenant: "acceptance",
        policyUrl: authority.origin + "/policy",
        serviceToken: authority.serviceToken,
        origin: authority.origin,
        operatorPort,
        operatorToken: bearer,
      },
    });
    operatorPort = Number(new URL(service.operatorBaseUrl!).port);
    t.after(() => service.close());
    const relay = await recordingRelay(t, operatorPort);
    const config = {
      bootstrap: details.bootstrap,
      clusterId: details.clusterId,
      groupId: details.group,
      origin: relay.origin,
      mappingVersion: "v1",
      continuityDeclaration: "Dedicated fixture and continuous target history",
      dedicatedTopicsSinceCreation: true,
      maxRecords: 10,
      maxBytes: 1048576,
      receiptBytes: 65536,
      maxStreams: 10,
      brokerSecurity: {
        protocol: "SASL_SSL",
        mechanism: "SCRAM-SHA-256",
        principal: "adapter",
        caSha256: await fingerprint(details.caFile),
      },
      topics: [
        {
          name: details.topic,
          topicId: details.topicId,
          sourceId: "feed",
          epoch: "run",
          type: "reading",
          starts: [{ partition: 0, offset: 0 }],
          required: [{ viewId: "view", field: "value" }],
        },
      ],
    };
    const file = join(directory, "config.json"),
      journal = join(directory, "journal");
    function noSecret(output: string | Buffer) {
      for (const secret of [password, wrongPassword, bearer])
        assert.ok(!output.includes(secret), "Credential leaked into evidence");
    }
    async function java(
      name: string,
      args: string[],
      caFile = details.caFile,
      suppliedPassword = password,
      expectFailure = false,
    ) {
      try {
        const { stdout, stderr } = await execute(
          "java",
          [
            "--enable-native-access=ALL-UNNAMED",
            "-XX:-UseBASE64Intrinsics",
            "-cp",
            classpath,
            "io.zooglass.kafka." + name,
            ...args,
          ],
          {
            timeout: 35000,
            env: {
              ...process.env,
              ZOOGLASS_OPERATOR_TOKEN: bearer,
              ZOOGLASS_KAFKA_CA_FILE: caFile,
              ZOOGLASS_KAFKA_PASSWORD: suppliedPassword,
            },
          },
        );
        noSecret(stdout);
        noSecret(stderr);
        if (expectFailure)
          assert.fail("Adapter accepted denied broker conditions");
        return stdout;
      } catch (error) {
        const e = error as { code?: number; stdout?: string; stderr?: string };
        noSecret(e.stdout ?? "");
        noSecret(e.stderr ?? "");
        if (!expectFailure || e.code !== 1) throw error;
        assert.match(e.stderr ?? "", /Adapter stopped/);
        return "";
      }
    }
    const tlsDirectory = join(directory, "tls");
    const malformed = join(tlsDirectory, "malformed.pem"),
      chain = join(tlsDirectory, "chain.pem");
    const trusted = await readFile(details.caFile, "utf8");
    await writeFile(malformed, "invalid certificate");
    await writeFile(chain, trusted + trusted);
    const leaf = join(tlsDirectory, "leaf.crt"),
      expired = join(tlsDirectory, "expired-ca.pem");
    const localFailures = [
      { ca: details.caFile, pin: await fingerprint(details.wrongCaFile) },
      { ca: leaf, pin: await fingerprint(leaf) },
      { ca: expired, pin: await fingerprint(expired) },
      { ca: malformed, pin: config.brokerSecurity.caSha256 },
      { ca: chain, pin: config.brokerSecurity.caSha256 },
    ];
    for (const { ca, pin } of localFailures) {
      await writeFile(
        file,
        JSON.stringify({
          ...config,
          brokerSecurity: { ...config.brokerSecurity, caSha256: pin },
        }),
      );
      assert.match(
        await java("SecurePermissionProbe", [file, "certificate"], ca),
        /denied certificate/,
      );
      await java(
        "KafkaInput",
        ["init", file, journal, "1"],
        ca,
        password,
        true,
      );
      await assert.rejects(access(journal), { code: "ENOENT" });
    }
    // Exercise the actual connection before any journal exists. A changed CA or
    // hostname must never pass this test merely by triggering journal digest refusal.
    const failures = [
      {
        check: "tls",
        config: {
          ...config,
          bootstrap: details.bootstrap.replace("localhost", "127.0.0.1"),
        },
      },
      {
        check: "tls",
        config: {
          ...config,
          brokerSecurity: {
            ...config.brokerSecurity,
            caSha256: await fingerprint(details.wrongCaFile),
          },
        },
        ca: details.wrongCaFile,
      },
      { check: "sasl", config, password: wrongPassword },
      { check: "describe", config },
    ];
    for (const item of failures) {
      if (item.check === "describe") await broker.command("deny-config");
      await writeFile(file, JSON.stringify(item.config));
      assert.match(
        await java(
          "SecurePermissionProbe",
          [file, item.check],
          item.ca,
          item.password,
        ),
        new RegExp("denied " + item.check),
      );
      await java(
        "KafkaInput",
        ["init", file, journal, "1"],
        item.ca,
        item.password,
        true,
      );
      await assert.rejects(access(journal), { code: "ENOENT" });
      assert.equal(relay.sent.length, 0);
    }
    assert.equal((await broker.command("checkpoint")).offset, null);
    await broker.command("grant-config");
    await writeFile(file, JSON.stringify(config));
    const run = (command: string, fail = false) =>
      java(
        "KafkaInput",
        [command, file, journal, "1"],
        details.caFile,
        password,
        fail,
      );
    await run("init");
    await broker.command("append");
    await run("run");
    assert.equal((await broker.command("checkpoint")).offset, 1);
    assert.equal(relay.sent.length, 1);
    assert.equal(JSON.parse(relay.sent[0]).payload.amount, 1);

    await broker.command("append");
    await broker.command("deny-commit");
    assert.match(
      await java("SecurePermissionProbe", [file, "commit", "1"]),
      /denied commit/,
    );
    await run("run", true);
    assert.equal((await broker.command("checkpoint")).offset, 1);
    const resolved = await rows(journal);
    assert.deepEqual(
      resolved.map((r) => [r.record_offset, r.state]),
      [
        [0, "resolved"],
        [1, "resolved"],
      ],
    );
    assert.ok(resolved[1].receipt);
    const receipt = JSON.parse(resolved[1].receipt);
    assert.equal(receipt.status, "committed");
    assert.equal(receipt.reason, "sqlite");
    assert.equal(receipt.publicationSequence, 2);
    assert.equal(relay.sent.length, 2);
    assert.equal(JSON.parse(relay.sent[1]).payload.amount, 2);
    await broker.command("grant-commit");
    await run("run");
    assert.equal((await broker.command("checkpoint")).offset, 2);
    assert.equal(
      relay.sent.length,
      2,
      "A locally resolved publication was sent again",
    );
    await broker.command({
      checkLogSecrets: [password, wrongPassword, bearer],
    });
    noSecret(await readFile(file));
    for (const name of await readdir(journal))
      noSecret(await readFile(join(journal, name)));
  },
);
