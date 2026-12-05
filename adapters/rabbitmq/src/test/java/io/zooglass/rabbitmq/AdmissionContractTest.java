package io.zooglass.rabbitmq;

import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CopyOnWriteArrayList;

/** Finite JSON and HTTP contract checks; broker TLS and ACLs are verified by the separate live fixture. */
public final class AdmissionContractTest {
    private static final String CONFIG = """
            {"host":"127.0.0.1","amqpPort":5672,"managementPort":15672,"clusterName":"fixture",
             "virtualHost":"/input","exchange":"events","queue":"input","routingKeys":["orders"],
             "queueLimits":{"messages":100,"bytes":1048576,"consumerTimeoutMs":60000},
             "source":{"sourceId":"feed","epoch":"v1","type":"payment","required":[{"viewId":"orders","field":"payment"}]},
             "origin":"http://127.0.0.1:9999","queueContinuity":"from-creation","targetContinuity":"store-1",
             "limits":{"maxRecords":10,"maxBytes":65536,"receiptBytes":2048,"maxStreams":5},
             "security":{"profile":"loopback-plaintext","principal":"adapter"}}
            """;
    private static final String QUEUE = """
            {"name":"input","vhost":"/input","durable":true,"auto_delete":false,"exclusive":false,
             "type":"quorum","state":"running","internal":false,"policy":null,"operator_policy":null,
             "delivery_limit":-1,"effective_policy_definition":{},"arguments":{"x-queue-type":"quorum",
             "x-delivery-limit":-1,"x-overflow":"reject-publish","x-max-length":100,
             "x-max-length-bytes":1048576,"x-consumer-timeout":60000}}
            """;
    private static final String EXCHANGE = """
            {"name":"events","vhost":"/input","type":"direct","durable":true,"auto_delete":false,
             "internal":false,"arguments":{}}
            """;
    private static final String BINDINGS = """
            [{"source":"","vhost":"/input","destination_type":"queue","destination":"input",
              "routing_key":"input","arguments":{}},
             {"source":"events","vhost":"/input","destination_type":"queue","destination":"input",
              "routing_key":"orders","arguments":{}}]
            """;
    private static final String OVERVIEW = "{\"cluster_name\":\"fixture\",\"rabbitmq_version\":\"4.4.1\"}";
    private static final Map<String,String> ENV = Map.of("ZOOGLASS_RABBITMQ_PASSWORD", "unit-fixture");
    private static final String WHOAMI_PATH = "/api/whoami";
    private static final String WHOAMI = "{\"name\":\"adapter\",\"tags\":[\"management\"]}";
    private static final String OVERVIEW_PATH = "/api/overview?columns=cluster_name,rabbitmq_version";
    private static final String QUEUE_PATH = "/api/queues/%2Finput/input?disable_stats=true";
    private static final String BINDINGS_PATH = "/api/queues/%2Finput/input/bindings";
    private static final String EXCHANGE_PATH = "/api/exchanges/%2Finput/events?disable_stats=true";

    private interface Action { void run() throws Exception; }

    private static void require(boolean condition, String detail) {
        if (!condition) throw new AssertionError(detail);
    }

    private static void refuses(Action action, String detail) throws Exception {
        try { action.run(); }
        catch (RuntimeException | IOException | java.util.concurrent.ExecutionException expected) { return; }
        throw new AssertionError("Expected refusal: " + detail);
    }

    private static AdapterConfig read(Path file, String json) throws Exception {
        Files.writeString(file, json);
        return AdapterConfig.read(file);
    }

    private static void config(Path file) throws Exception {
        var config = read(file, CONFIG);
        require(config.digest().equals(read(file, " " + CONFIG).digest()), "Formatting changed journal identity");
        for (String[] edit : List.of(new String[]{"store-1", "restored-store"}, new String[]{"from-creation", "another-queue"},
                new String[]{"\"epoch\":\"v1\"", "\"epoch\":\"v2\""}, new String[]{"60000", "120000"},
                new String[]{"15672", "15673"}, new String[]{"\"adapter\"", "\"replacement\""}))
            require(!read(file, CONFIG.replace(edit[0], edit[1])).digest().equals(config.digest()), "Unbound: " + edit[0]);
        for (String invalid : List.of(CONFIG.replace("15672", "\"15672\""), CONFIG.replace("100,", "100.0,"),
                CONFIG.replace("\"fixture\"", "12"), CONFIG.replace("\"amqpPort\":", "\"secret\":1,\"amqpPort\":"),
                CONFIG.replace("\"queue\":", "\"queue\":\"other\",\"queue\":"), CONFIG + "{}", CONFIG.replace("\"/input\"", "\"..\""),
                CONFIG.replace("\"host\":\"127.0.0.1\"", "\"host\":\"broker.example\""), CONFIG.replace("loopback-plaintext", "tls"),
                CONFIG.replace("[\"orders\"]", "[\"orders\",\"orders\"]"), CONFIG.replace("\"maxStreams\":5", "\"maxStreams\":null"),
                CONFIG + " ".repeat(65536)))
            refuses(() -> read(file, invalid), "invalid configuration");
        Files.write(file, new byte[]{(byte) 0xc3, (byte) 0x28});
        refuses(() -> AdapterConfig.read(file), "invalid UTF-8");

        var factory = BrokerSecurity.connectFactory(config, ENV);
        require(!factory.isAutomaticRecoveryEnabled() && !factory.isTopologyRecoveryEnabled()
                && factory.getRequestedFrameMax() == 8192 && factory.getChannelRpcTimeout() == 3000
                && factory.getVirtualHost().equals("/input"), "Unsafe connection defaults");
        refuses(() -> BrokerSecurity.connectFactory(config, Map.of()), "missing broker credential");
        String tls = CONFIG.replace("\"loopback-plaintext\"", "\"tls\",\"caSha256\":\"" + "a".repeat(64) + "\"");
        var remote = read(file, tls);
        refuses(() -> BrokerSecurity.connectFactory(remote, ENV), "missing TLS trust input");
        var badCa = Map.of("ZOOGLASS_RABBITMQ_PASSWORD", "unit-fixture", "ZOOGLASS_RABBITMQ_CA_FILE", file.toString());
        refuses(() -> BrokerSecurity.connectFactory(remote, badCa), "invalid AMQP certificate");
        refuses(() -> TopologyAdmission.create(remote, badCa), "invalid HTTPS certificate");
    }

    private static void management(Path file) throws Exception {
        var replies = new java.util.concurrent.ConcurrentHashMap<>(Map.of(WHOAMI_PATH, WHOAMI, OVERVIEW_PATH, OVERVIEW,
                QUEUE_PATH, QUEUE, EXCHANGE_PATH, EXCHANGE, BINDINGS_PATH, BINDINGS));
        var requested = new CopyOnWriteArrayList<String>();
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 4);
        server.createContext("/", exchange -> {
            try (exchange) {
                String path = exchange.getRequestURI().toASCIIString();
                requested.add(path);
                String basic = Base64.getEncoder().encodeToString("adapter:unit-fixture".getBytes(StandardCharsets.UTF_8));
                String reply = replies.get(path);
                if (!exchange.getRequestMethod().equals("GET") || !("Basic " + basic).equals(exchange.getRequestHeaders().getFirst("Authorization"))
                        || reply == null) {
                    exchange.sendResponseHeaders(403, -1);
                } else if (reply.equals("redirect")) {
                    exchange.getResponseHeaders().set("Location", "/other");
                    exchange.sendResponseHeaders(302, -1);
                } else {
                    byte[] bytes = reply.getBytes(StandardCharsets.UTF_8);
                    exchange.sendResponseHeaders(200, bytes.length);
                    exchange.getResponseBody().write(bytes);
                }
            }
        });
        server.start();
        try {
            var config = read(file, CONFIG.replace("15672", String.valueOf(server.getAddress().getPort())));
            try (var admission = TopologyAdmission.create(config, ENV)) {
                admission.verify();
                require(requested.equals(List.of(WHOAMI_PATH, OVERVIEW_PATH, EXCHANGE_PATH, QUEUE_PATH, BINDINGS_PATH)),
                        "Unexpected management request sequence");
                var negatives = new LinkedHashMap<String,List<String>>();
                negatives.put(WHOAMI_PATH, List.of(WHOAMI.replace("adapter", "other"), WHOAMI.replace("management", "administrator"),
                        WHOAMI.replace("[\"management\"]", "[\"management\",\"policymaker\"]")));
                negatives.put(OVERVIEW_PATH, List.of(OVERVIEW.replace("4.4.1", "4.4.0"), OVERVIEW.replace("fixture", "other")));
                negatives.put(EXCHANGE_PATH, List.of(EXCHANGE.replace("\"arguments\":{}", "\"policy\":\"\",\"arguments\":{}"),
                        EXCHANGE.replace("\"arguments\":{}", "\"policy\":\"unsafe\",\"arguments\":{}"),EXCHANGE.replace("direct", "topic"), EXCHANGE.replace("true", "false")));
                negatives.put(QUEUE_PATH, List.of(QUEUE.replace("reject-publish", "drop-head"), QUEUE.replace("-1", "20"),
                        QUEUE.replace("1048576", "1048577"), QUEUE.replace("\"x-max-length\":100", "\"x-max-length\":100.0"),
                        QUEUE.replace("\"policy\":null", "\"policy\":\"ttl\""), QUEUE.replace("\"operator_policy\":null", "\"operator_policy\":\"admin\""),
                        QUEUE.replace("\"policy\":null,", ""),
                        QUEUE.replace("\"effective_policy_definition\":{}", "\"effective_policy_definition\":{\"message-ttl\":10}"),
                        QUEUE.replace("\"effective_policy_definition\":{},", ""), QUEUE.replace("\"x-queue-type\":", "\"x-dead-letter-exchange\":\"dlx\",\"x-queue-type\":"),
                        QUEUE.replace("60000", "120000"), QUEUE + "{}", " ".repeat(65537), "redirect"));
                negatives.put(BINDINGS_PATH, List.of("[]", BINDINGS.replace("orders", "other"), BINDINGS.replace("events", "extra"),
                        BINDINGS.replace("\"routing_key\":\"input\"", "\"routing_key\":\"other\""),
                        BINDINGS.replace("\"arguments\":{}", "\"arguments\":{\"x\":1}")));
                for (var path : negatives.entrySet()) {
                    String original = replies.get(path.getKey());
                    for (String invalid : path.getValue()) {
                        replies.put(path.getKey(), invalid);
                        refuses(admission::verify, "management response " + path.getKey());
                    }
                    replies.put(path.getKey(), original);
                }
                require(!requested.contains("/other"), "Followed credentialed redirect");
                replies.remove(BINDINGS_PATH);
                refuses(admission::verify, "denied scoped bindings GET");
            }
        } finally { server.stop(0); }
    }

    private static void status(Path file) throws Exception {
        var config = read(file, CONFIG);
        Path parent = Files.createTempDirectory("rabbitmq-status-");
        Path directory = parent.resolve("journal");
        var input = FoundationTest.input("a", 1);
        try {
            try (var journal = io.zooglass.rabbitmq.journal.Journal.create(directory, config.digest(), config.limits())) {
                var child = new ProcessBuilder(Path.of(System.getProperty("java.home"), "bin", "java").toString(),
                        "--enable-native-access=ALL-UNNAMED", "-cp", System.getProperty("java.class.path"),
                        RabbitInput.class.getName(), "resume", file.toString(), directory.toString(),
                        config.queueContinuity(), config.targetContinuity());
                child.environment().keySet().removeIf(key -> key.startsWith("ZOOGLASS_"));
                var process = child.redirectErrorStream(true).start();
                try {
                    require(process.waitFor(5, java.util.concurrent.TimeUnit.SECONDS), "Resume waited on broker before ownership");
                    String output = new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
                    require(process.exitValue() != 0 && output.contains("Failure: IOException"),
                            "Resume accessed broker before acquiring ownership: " + output);
                } finally { if (process.isAlive()) process.destroyForcibly().waitFor(); }
            }
            statusOutput(file, directory, "unresolved=none stop=none");
            try (var journal = io.zooglass.rabbitmq.journal.Journal.open(directory, config.digest(), config.limits())) {
                journal.admit(input);
            }
            statusOutput(file, directory, "unresolved=pending stop=none");
            try (var journal = io.zooglass.rabbitmq.journal.Journal.open(directory, config.digest(), config.limits())) {
                journal.hold(input, "required-evidence", null);
            }
            statusOutput(file, directory, "unresolved=held stop=none");
            try (var journal = io.zooglass.rabbitmq.journal.Journal.open(directory, config.digest(), config.limits())) {
                journal.stopIntake("body-limit", null);
            }
            statusOutput(file, directory, "unresolved=held stop=body-limit");
            try (var journal = io.zooglass.rabbitmq.journal.Journal.open(directory, config.digest(), config.limits())) {
                journal.resumeIntake(); journal.retryHeld();
                journal.resolve(input, FoundationTest.receipt(input, "committed", "sqlite", "payment"));
            }
            statusOutput(file, directory, "unresolved=none stop=none");
        } finally {
            try (var files = Files.walk(parent)) {
                for (Path path : files.sorted(java.util.Comparator.reverseOrder()).toList()) Files.delete(path);
            }
        }
    }

    private static void statusOutput(Path config, Path journal, String expected) throws Exception {
        var output = new java.io.ByteArrayOutputStream();
        var original = System.out;
        try (var capture = new java.io.PrintStream(output, true, StandardCharsets.UTF_8)) {
            System.setOut(capture);
            RabbitInput.main(new String[]{"status", config.toString(), journal.toString()});
        } finally { System.setOut(original); }
        String text = output.toString(StandardCharsets.UTF_8);
        require(text.contains(expected), "Wrong offline status: " + text);
        require(!text.contains("amount") && !text.contains("9007199254740993"), "Status exposed retained payload");
    }

    public static void main(String[] args) throws Exception {
        Path file = Files.createTempFile("rabbitmq-admission-", ".json");
        try { config(file); management(file); status(file); }
        finally { Files.delete(file); }
        System.out.println("RabbitMQ configuration and management HTTP contracts passed");
    }

    private AdmissionContractTest() {}
}
