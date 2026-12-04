import com.rabbitmq.client.*;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;

/** Finite real-broker API evidence, not a ZooGlass adapter. */
public final class ClientProbe {
    private final ConnectionFactory factory;
    private final List<String> passed = new ArrayList<>();

    ClientProbe(int port) {
        factory = new ConnectionFactory();
        factory.setHost("127.0.0.1");
        factory.setPort(port);
        factory.setUsername("probe");
        factory.setPassword("probe-local-only");
        factory.setAutomaticRecoveryEnabled(false);
        factory.setTopologyRecoveryEnabled(false);
        factory.setRequestedFrameMax(8192);
        factory.setMaxInboundMessageBodySize(32769); // Inclusive 32768-byte admission.
        factory.setConnectionTimeout(3000);
        factory.setHandshakeTimeout(3000);
        factory.setChannelRpcTimeout(3000);
        factory.setShutdownTimeout(1000);
        factory.setRequestedHeartbeat(5);
    }

    private Connection connect() throws Exception { return factory.newConnection(); }
    private static void require(boolean value, String message) {
        if (!value) throw new AssertionError(message);
    }
    private static byte[] bytes(String text) { return text.getBytes(StandardCharsets.UTF_8); }
    private static Map<String,Object> policy() {
        return new HashMap<>(Map.of("x-queue-type", "quorum", "x-delivery-limit", -1,
                "x-max-length-bytes", 1_048_576, "x-max-length", 1024, "x-overflow", "reject-publish"));
    }
    private static void queue(Channel c, String name) throws Exception {
        c.queueDeclare(name, true, false, false, policy());
    }
    private static AMQP.BasicProperties properties(String id) {
        return new AMQP.BasicProperties.Builder().deliveryMode(2).contentType("application/json")
                .messageId(id).build();
    }
    private static void publish(Channel c, String exchange, String key, String id, byte[] body)
            throws Exception {
        c.basicPublish(exchange, key, true, properties(id), body);
        c.waitForConfirmsOrDie(3000);
    }
    private static GetResponse get(Channel c, String queue) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(3);
        do {
            GetResponse value = c.basicGet(queue, false);
            if (value != null) return value;
            Thread.sleep(10);
        } while (System.nanoTime() < deadline);
        throw new AssertionError("No delivery from " + queue);
    }
    private static void ack(Channel c, GetResponse message) throws Exception {
        c.basicAck(message.getEnvelope().getDeliveryTag(), false);
        c.basicQos(1); // RPC barrier on this channel, not a production ack receipt.
    }

    private void routing() throws Exception {
        try (Connection conn = connect(); Channel c = conn.createChannel()) {
            c.confirmSelect();
            c.exchangeDeclare("events", "direct", true);
            queue(c, "application");
            c.queueBind("application", "events", "payment");
            publish(c, "events", "payment", "before", bytes("before binding"));
            queue(c, "adapter");
            c.queueBind("adapter", "events", "payment");
            require(c.basicGet("adapter", false) == null, "Binding must not reconstruct history");
            publish(c, "events", "payment", "after", bytes("after binding"));
            require(get(c, "application").getProps().getMessageId().equals("before"), "Existing app queue lost input");
            require(get(c, "application").getProps().getMessageId().equals("after"), "App queue did not get its own copy");
            require(get(c, "adapter").getProps().getMessageId().equals("after"), "Adapter queue missing routed input");
            ArrayBlockingQueue<Return> returns = new ArrayBlockingQueue<>(1);
            c.addReturnListener((ReturnListener) (code, text, exchange, key, props, body) ->
                    returns.add(new Return(code, text, exchange, key, props, body)));
            publish(c, "events", "unbound", "returned", bytes("unroutable"));
            Return returned = returns.poll(3, TimeUnit.SECONDS);
            require(returned != null && returned.getReplyCode() == 312
                    && returned.getExchange().equals("events") && returned.getRoutingKey().equals("unbound")
                    && returned.getProperties().getMessageId().equals("returned")
                    && Arrays.equals(returned.getBody(), bytes("unroutable")),
                    "Expected NO_ROUTE for the confirmed unroutable publication");
        }
        passed.add("routing-boundary-and-independent-queue");
    }

    private void prefetchAndChannelOwnership() throws Exception {
        try (Connection producer = connect(); Channel p = producer.createChannel()) {
            queue(p, "prefetch");
            p.confirmSelect();
            byte[] original = bytes("{\"entity\":\"order-1\",\"revision\":9007199254740991,\"value\":\"paid\"}");
            publish(p, "", "prefetch", "payment-1", original);
            publish(p, "", "prefetch", "payment-2", bytes("second"));
            Connection old = connect();
            Channel oldChannel;
            Delivery first;
            try {
                oldChannel = old.createChannel();
                ArrayBlockingQueue<Delivery> deliveries = new ArrayBlockingQueue<>(2);
                oldChannel.basicQos(1);
                oldChannel.basicConsume("prefetch", false, (tag, d) -> deliveries.add(d), tag -> {});
                first = deliveries.poll(3, TimeUnit.SECONDS);
                require(first != null && first.getProperties().getMessageId().equals("payment-1")
                        && Arrays.equals(original, first.getBody()), "Unexpected first callback");
                require(deliveries.poll(250, TimeUnit.MILLISECONDS) == null, "Prefetch leaked a second delivery");
                require(p.queueDeclarePassive("prefetch").getMessageCount() == 1,
                        "Expected the second confirmed message to remain ready on the broker");
            } finally {
                old.abort(1000);
            }
            try (Connection replacement = connect(); Channel current = replacement.createChannel()) {
                GetResponse redelivery = get(current, "prefetch");
                require(redelivery.getEnvelope().isRedeliver(), "Missing redelivery marker");
                require(Arrays.equals(original, redelivery.getBody()), "Redelivery changed body");
                require(redelivery.getProps().getMessageId().equals("payment-1"), "Redelivery changed identity");
                require(first.getEnvelope().getDeliveryTag() == redelivery.getEnvelope().getDeliveryTag(),
                        "Fixture should demonstrate reused channel-scoped tag");
                boolean refused = false;
                try { oldChannel.basicAck(first.getEnvelope().getDeliveryTag(), false); }
                catch (AlreadyClosedException expected) { refused = true; }
                require(refused, "Old raw channel unexpectedly accepted ack");
                ack(current, redelivery);
            }
            // Saved resolution would allow progress even if the old acknowledgement succeeded.
            try (Connection next = connect(); Channel c = next.createChannel()) {
                GetResponse second = get(c, "prefetch");
                require(second.getProps().getMessageId().equals("payment-2"), "Acknowledged item reappeared or next lost");
                ack(c, second);
                require(c.basicGet("prefetch", false) == null, "Queue should now be empty");
            }
        }
        passed.add("prefetch-one-redelivery-tag-reuse-and-no-redelivery-after-ack");
    }

    private void deliveryLimits() throws Exception {
        try (Connection conn = connect(); Channel c = conn.createChannel()) {
            queue(c, "retained");
            var defaults = policy(); defaults.remove("x-delivery-limit");
            c.queueDeclare("default-limit", true, false, false, defaults);
            c.confirmSelect();
            publish(c, "", "retained", "retained", bytes("retained"));
            publish(c, "", "default-limit", "default", bytes("default"));
            for (int count = 0; count < 24; count++) {
                var item = failedDelivery(c, "retained", "retained", count);
                c.basicReject(item.getEnvelope().getDeliveryTag(), true);
            }
            ack(c, failedDelivery(c, "retained", "retained", 24));
            // RabbitMQ 4.4.1 drops when the failed delivery count exceeds 20.
            for (int count = 0; count <= 20; count++) {
                var item = failedDelivery(c, "default-limit", "default", count);
                c.basicReject(item.getEnvelope().getDeliveryTag(), true);
            }
            publish(c, "", "default-limit", "marker", bytes("after last rejection"));
            var marker = get(c, "default-limit");
            require(marker.getProps().getMessageId().equals("marker"), "Default limit did not drop input");
            ack(c, marker);
            require(c.basicGet("default-limit", false) == null, "Unexpected input behind the marker");
        }
        passed.add("explicit-delivery-limit-and-default-drop-negative-control");
    }

    private static GetResponse failedDelivery(Channel c, String queue, String id, int count) throws Exception {
        GetResponse item = get(c, queue);
        require(item.getProps().getMessageId().equals(id)
                && item.getEnvelope().isRedeliver() == (count > 0), "Unexpected delivery from " + queue);
        if (count > 0) {
            var headers = item.getProps().getHeaders();
            Object failures = headers == null ? null : headers.get("x-delivery-count");
            require(failures instanceof Number number && number.longValue() == count,
                    "Expected x-delivery-count " + count + " from " + queue + ", got " + failures);
        }
        return item;
    }

    private void overflow() throws Exception {
        try (Connection conn = connect(); Channel c = conn.createChannel()) {
            var bounded = policy(); bounded.put("x-max-length", 2);
            c.queueDeclare("overflow", true, false, false, bounded);
            c.confirmSelect();
            List<String> confirmed = new ArrayList<>();
            boolean rejected = false;
            for (int i = 0; i < 20; i++) {
                String id = "overflow-" + i;
                c.basicPublish("", "overflow", true, properties(id), bytes(id));
                if (!c.waitForConfirms(3000)) { rejected = true; break; }
                confirmed.add(id);
            }
            require(rejected && confirmed.size() >= 2, "Expected the queue to fill before a publisher nack");
            for (String id : confirmed) {
                GetResponse item = get(c, "overflow");
                require(id.equals(item.getProps().getMessageId()) && Arrays.equals(bytes(id), item.getBody()),
                        "Overflow did not retain confirmed input " + id + " in publish order");
                ack(c, item);
            }
            require(c.basicGet("overflow", false) == null, "Unexpected input after all confirmed messages");
        }
        passed.add("reject-publish-preserves-confirmed-inputs");
    }

    private void bodyBounds() throws Exception {
        try (Connection conn = connect(); Channel c = conn.createChannel()) {
            queue(c, "bounds"); c.confirmSelect();
            publish(c, "", "bounds", "at-limit", new byte[32768]);
            publish(c, "", "bounds", "over-limit", new byte[32769]);
            Connection reader = connect();
            try {
                require(reader.getFrameMax() == 8192, "Unexpected negotiated frame limit");
                Channel r = reader.createChannel();
                CompletableFuture<ShutdownSignalException> shutdown = new CompletableFuture<>();
                reader.addShutdownListener(shutdown::complete);
                ArrayBlockingQueue<Delivery> deliveries = new ArrayBlockingQueue<>(2);
                r.basicQos(1);
                r.basicConsume("bounds", false, (tag, d) -> deliveries.add(d), tag -> {});
                Delivery atLimit = deliveries.poll(3, TimeUnit.SECONDS);
                require(atLimit != null && atLimit.getProperties().getMessageId().equals("at-limit")
                        && atLimit.getBody().length == 32768, "Did not receive the maximum admitted body");
                r.basicAck(atLimit.getEnvelope().getDeliveryTag(), false);
                ShutdownSignalException reason = shutdown.get(3, TimeUnit.SECONDS);
                Throwable cause = reason.getCause();
                require(cause instanceof IllegalStateException && cause.getMessage().contains(
                                "Message body is too large (32769), maximum configured size is 32769"),
                        "Unexpected reason for client shutdown: " + cause);
                require(!reader.isOpen() && deliveries.isEmpty(), "Oversized body reached the delivery callback");
            } finally {
                reader.abort(1000);
            }
            // A larger, explicitly configured observer proves the unacked input remains.
            factory.setMaxInboundMessageBodySize(65537);
            try (Connection observer = connect(); Channel r = observer.createChannel()) {
                var item = get(r, "bounds");
                require(item.getProps().getMessageId().equals("over-limit")
                                && item.getBody().length == 32769 && item.getEnvelope().isRedeliver(),
                        "Oversized input was silently removed");
                ack(r, item);
            } finally { factory.setMaxInboundMessageBodySize(32769); }
        }
        passed.add("inclusive-client-body-bound-and-unacked-retention");
    }

    private void queueCancellation() throws Exception {
        try (Connection conn = connect(); Channel admin = conn.createChannel();
             Channel consumer = conn.createChannel()) {
            String name = "cancelled";
            queue(admin, name);
            admin.confirmSelect();
            CompletableFuture<String> cancelled = new CompletableFuture<>();
            CompletableFuture<Delivery> delivered = new CompletableFuture<>();
            consumer.basicQos(1);
            String registered = consumer.basicConsume(name, false, (tag, d) -> delivered.complete(d),
                    (CancelCallback) cancelled::complete);
            publish(admin, "", name, "outstanding", bytes("outstanding"));
            require(delivered.get(3, TimeUnit.SECONDS).getProperties().getMessageId().equals("outstanding"),
                    "Expected outstanding delivery before queue deletion");
            admin.queueDelete(name);
            require(registered.equals(cancelled.get(3, TimeUnit.SECONDS)), "Wrong consumer cancellation");
            consumer.basicQos(1); // The subscription ended while its channel was still usable.

            Channel observer = conn.createChannel();
            try {
                observer.queueDeclarePassive(name);
                throw new AssertionError("Deleted queue was still present");
            } catch (IOException expected) {
                var shutdown = observer.getCloseReason();
                require(shutdown != null && shutdown.getReason() instanceof AMQP.Channel.Close close
                                && close.getReplyCode() == 404,
                        "Expected NOT_FOUND on passive declaration, got " + expected);
            } finally {
                if (observer.isOpen()) observer.close();
            }
            queue(admin, name);
            publish(admin, "", name, "replacement", bytes("replacement"));
            var next = admin.queueDeclarePassive(name);
            require(next.getConsumerCount() == 0 && next.getMessageCount() == 1,
                    "Recreated queue unexpectedly inherited the cancelled subscription");
        }
        passed.add("broker-cancel-on-delete-without-recreating-consumer");
    }

    public static void main(String[] args) throws Exception {
        ClientProbe probe = new ClientProbe(Integer.parseInt(args[0]));
        probe.routing();
        probe.prefetchAndChannelOwnership();
        probe.deliveryLimits();
        probe.overflow();
        probe.bodyBounds();
        probe.queueCancellation();
        System.out.println("{\"status\":\"passed\",\"checks\":\"" + String.join(",", probe.passed) + "\"}");
    }
}
