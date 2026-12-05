package io.zooglass.rabbitmq;

import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse.BodyHandlers;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.HashSet;
import java.util.Map;
import java.util.concurrent.TimeUnit;
import tools.jackson.databind.JsonNode;

/** Read-only admission of the explicitly provisioned RabbitMQ 4.4.1 profile. */
public final class TopologyAdmission implements AutoCloseable {
    private final AdapterConfig config;
    private final HttpClient http;
    private final String authorization;
    private final String api;

    private TopologyAdmission(AdapterConfig config, HttpClient http, String authorization) {
        this.config = config;
        this.http = http;
        this.authorization = authorization;
        this.api = (config.security().tls() ? "https://" : "http://") + config.host() + ":" + config.managementPort() + "/api/";
    }

    public static TopologyAdmission create(AdapterConfig config, Map<String,String> environment) throws Exception {
        String authorization = config.security().authorization(environment);
        return new TopologyAdmission(config, config.security().managementClient(environment), authorization);
    }

    public void verify() throws Exception {
        var user = get("whoami");
        text(user, "name", config.security().principal());
        var tags = user.path("tags");
        require(tags.isArray() && tags.size() == 1 && "management".equals(tags.get(0).stringValue()),
                "Broker account must have only the management tag");

        var overview = get("overview?columns=cluster_name,rabbitmq_version");
        text(overview, "cluster_name", config.clusterName());
        text(overview, "rabbitmq_version", BrokerSecurity.BROKER_VERSION);
        String vhost = segment(config.virtualHost()) + "/";
        String queue = "queues/" + vhost + segment(config.queue());
        verifyExchange(get("exchanges/" + vhost + segment(config.exchange()) + "?disable_stats=true"));
        verifyQueue(get(queue + "?disable_stats=true"));
        verifyBindings(get(queue + "/bindings"));
    }

    private static String segment(String value) {
        return URLEncoder.encode(value, StandardCharsets.UTF_8).replace("+", "%20");
    }

    private JsonNode get(String path) throws Exception {
        var request = HttpRequest.newBuilder(URI.create(api + path)).GET()
                .header("Accept", "application/json").header("Authorization", authorization)
                .timeout(Duration.ofSeconds(3)).build();
        var response = http.sendAsync(request, BodyHandlers.limiting(BodyHandlers.ofByteArray(), AdapterConfig.JSON_BYTES));
        try {
            // Bound completion of the body as well as connection and response headers.
            var reply = response.get(3, TimeUnit.SECONDS);
            if (reply.statusCode() != 200)
                throw new IllegalStateException("RabbitMQ management GET returned HTTP " + reply.statusCode());
            String json = StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(reply.body())).toString();
            return AdapterConfig.JSON.readTree(json);
        } finally {
            if (!response.isDone()) response.cancel(true);
        }
    }

    private void verifyExchange(JsonNode exchange) {
        text(exchange, "vhost", config.virtualHost());
        text(exchange, "name", config.exchange());
        text(exchange, "type", "direct");
        bool(exchange, "durable", true);
        bool(exchange, "auto_delete", false);
        bool(exchange, "internal", false);
        emptyObject(exchange, "arguments");
        // This endpoint omits policy when no exchange policy applies.
        require(!exchange.has("policy"), "Unexpected exchange policy");
    }

    private void verifyQueue(JsonNode queue) {
        text(queue, "vhost", config.virtualHost());
        text(queue, "name", config.queue());
        text(queue, "type", "quorum");
        text(queue, "state", "running");
        bool(queue, "durable", true);
        bool(queue, "auto_delete", false);
        bool(queue, "exclusive", false);
        bool(queue, "internal", false);
        number(queue, "delivery_limit", -1);
        // With stats disabled this endpoint reads the current policy fields from the queue.
        require(queue.path("policy").isNull() && queue.path("operator_policy").isNull(),
                "Expected no applied queue or operator policy");
        emptyObject(queue, "effective_policy_definition");

        var arguments = queue.path("arguments");
        require(arguments.isObject() && arguments.size() == 6, "Unexpected queue arguments");
        text(arguments, "x-queue-type", "quorum");
        number(arguments, "x-delivery-limit", -1);
        number(arguments, "x-max-length", config.queueLimits().messages());
        number(arguments, "x-max-length-bytes", config.queueLimits().bytes());
        number(arguments, "x-consumer-timeout", config.queueLimits().consumerTimeoutMs());
        text(arguments, "x-overflow", "reject-publish");
    }

    private void verifyBindings(JsonNode bindings) {
        var missing = new HashSet<>(config.routingKeys());
        require(bindings.isArray() && bindings.size() == missing.size() + 1, "Unexpected queue bindings");
        boolean defaultSeen = false;
        for (var binding : bindings) {
            text(binding, "vhost", config.virtualHost());
            text(binding, "destination_type", "queue");
            text(binding, "destination", config.queue());
            emptyObject(binding, "arguments");
            if ("".equals(binding.path("source").stringValue())) {
                text(binding, "routing_key", config.queue());
                require(!defaultSeen, "Duplicate default exchange binding");
                defaultSeen = true;
            } else {
                text(binding, "source", config.exchange());
                require(missing.remove(binding.path("routing_key").stringValue()), "Unexpected routing key");
            }
        }
        require(defaultSeen && missing.isEmpty(), "Incomplete queue bindings");
    }

    private static void text(JsonNode node, String key, String expected) {
        var actual = node.path(key);
        require(actual.isString() && expected.equals(actual.stringValue()), "Unexpected broker field: " + key);
    }

    private static void bool(JsonNode node, String key, boolean expected) {
        var actual = node.path(key);
        require(actual.isBoolean() && actual.booleanValue() == expected, "Unexpected broker flag: " + key);
    }

    private static void number(JsonNode node, String key, long expected) {
        var actual = node.path(key);
        require(actual.isIntegralNumber() && actual.canConvertToLong() && actual.longValue() == expected,
                "Unexpected broker limit: " + key);
    }

    private static void emptyObject(JsonNode node, String key) {
        var value = node.path(key);
        require(value.isObject() && value.isEmpty(), "Unexpected broker properties: " + key);
    }

    private static void require(boolean valid, String message) {
        if (!valid) throw new IllegalStateException(message);
    }

    @Override public void close() { http.shutdownNow(); }
}
