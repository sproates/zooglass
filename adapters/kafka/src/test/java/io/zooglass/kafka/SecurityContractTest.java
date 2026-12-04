package io.zooglass.kafka;

import java.util.List;
import java.util.Map;
import java.util.Objects;
import org.apache.kafka.common.security.JaasContext;

/** Explicit security choices and legacy journal identity, without external services. */
public final class SecurityContractTest {
    public static void main(String[] args) throws Exception {
        var local = new AdapterConfig("127.0.0.1:9092", "cluster", "group", "http://127.0.0.1:8080",
                "v1", "dedicated fixture", true, 10, 1000000, 1000, 10, List.of(new AdapterConfig.Topic(
                "orders", "AAAAAAAAAAAAAAAAAAAAAQ", "feed", "run", "reading", List.of(new AdapterConfig.Start(0, 0)),
                List.of(new AdapterConfig.RequiredField("view", "value")))));
        // Captured from the prepared #245 classes before changing the configuration record.
        equal("6eb11ac0cf4dba5b7c82592606e592d3f82dbd899535132fc4e03818710241eb", local.digest());
        String oldJson = AdapterConfig.JSON.writeValueAsString(local);
        if (oldJson.contains("brokerSecurity")) throw new AssertionError("Absent security changed old identity");
        equal(local, AdapterConfig.JSON.readValue(oldJson, AdapterConfig.class));
        invalid(() -> AdapterConfig.JSON.readValue(oldJson.replace("127.0.0.1:9092", "broker.example:9092"), AdapterConfig.class));
        var security = new BrokerSecurity("SASL_SSL", "SCRAM-SHA-256", "reader", "a".repeat(64));
        String secureJson = oldJson.substring(0, oldJson.length() - 1) + ",\"brokerSecurity\":"
                + AdapterConfig.JSON.writeValueAsString(security) + "}";
        var remote = AdapterConfig.JSON.readValue(secureJson.replace("127.0.0.1:9092", "broker.example:9092"), AdapterConfig.class);
        equal(security, remote.brokerSecurity());
        if (local.digest().equals(remote.digest())) throw new AssertionError("Security choice missing from journal identity");
        invalid(() -> new BrokerSecurity("SASL_PLAINTEXT", "SCRAM-SHA-256", "reader", "a".repeat(64)));
        invalid(() -> new BrokerSecurity("SASL_SSL", "PLAIN", "reader", "a".repeat(64)));
        invalid(() -> new BrokerSecurity("SASL_SSL", "SCRAM-SHA-256", "reader\n", "a".repeat(64)));
        invalid(() -> security.properties(Map.of()));
        for (String host : List.of("https://broker:9092", "broker", "broker:0", "broker:65536", "broker:9092/path", "a,b:9092", "-bad:9092")) {
            if (BrokerSecurity.validBootstrap(host)) throw new AssertionError("Ambiguous bootstrap admitted");
        }
        for (String host : List.of("localhost:9092", "kafka-1.example.net:9092", "10.20.0.1:9092")) {
            if (!BrokerSecurity.validBootstrap(host)) throw new AssertionError("Explicit bootstrap refused");
        }
        String principal = "fixture\"\\reader";
        String password = "fixture;\"\\secret=option";
        var parsed = JaasContext.loadClientContext(Map.of("sasl.jaas.config", new org.apache.kafka.common.config.types.Password(
                BrokerSecurity.jaas(principal, password)))).configurationEntries();
        equal(1, parsed.size());
        equal(principal, parsed.getFirst().getOptions().get("username"));
        equal(password, parsed.getFirst().getOptions().get("password"));
        equal(2, parsed.getFirst().getOptions().size());
        decompressionPolicy();
        System.out.println("Kafka security configuration contract passed");
    }
    private static void decompressionPolicy() {
        for (String limit : new String[] {null, "2147483647", "65537", "0", "65536"}) {
            var entries = new java.util.ArrayList<>(List.of(
                    new org.apache.kafka.clients.admin.ConfigEntry("cleanup.policy", "delete"),
                    new org.apache.kafka.clients.admin.ConfigEntry("compression.type", "uncompressed"),
                    new org.apache.kafka.clients.admin.ConfigEntry("max.message.bytes", "65536")));
            if (limit != null) entries.add(new org.apache.kafka.clients.admin.ConfigEntry("max.decompressed.message.bytes", limit));
            try {
                Broker.checkPolicy(new org.apache.kafka.clients.admin.Config(entries));
            } catch (IllegalStateException refused) {
                if ("65536".equals(limit)) throw new AssertionError("Bounded decompression policy refused", refused);
                if (!refused.getMessage().contains("max.decompressed.message.bytes")) throw refused;
                continue;
            }
            if (!"65536".equals(limit)) throw new AssertionError("Missing or unsupported decompression bound admitted: " + limit);
        }
    }
    private static void equal(Object expected, Object actual) {
        if (!Objects.equals(expected, actual)) throw new AssertionError("Security contract differs");
    }
    interface Checked { void run() throws Exception; }
    private static void invalid(Checked operation) throws Exception {
        try { operation.run(); }
        catch (IllegalArgumentException | tools.jackson.core.JacksonException expected) { return; }
        throw new AssertionError("Expected security configuration refusal");
    }
}
