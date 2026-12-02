package io.zooglass.client;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.Base64;

/** Process boundary for the socket and prepared-service tests; never builds or starts a service. */
public final class DeliveryProbe {
    public static void main(String[] args) throws Exception {
        java.net.ProxySelector.setDefault(new java.net.ProxySelector() {
            @Override public java.util.List<java.net.Proxy> select(java.net.URI uri) {
                throw new AssertionError("Publication must bypass the process proxy");
            }
            @Override public void connectFailed(java.net.URI uri, java.net.SocketAddress address, java.io.IOException failure) {}
        });
        var settings = new ProducerSettings(args[0], args[1], 65536,
                Integer.parseInt(args[2]), Integer.parseInt(args[3]),
                Integer.parseInt(args[4]), Integer.parseInt(args[5]));
        var input = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        var publication = PreparedPublication.prepare(Base64.getDecoder().decode(input.readLine()), 65536);
        Thread delivery = Thread.currentThread();
        try (var producer = new Producer(settings)) {
            Thread.ofPlatform().daemon().start(() -> {
                try {
                    String command = input.readLine();
                    if ("close".equals(command)) producer.close();
                    if ("interrupt".equals(command)) delivery.interrupt();
                } catch (Exception error) { throw new IllegalStateException(error); }
            });
            switch (producer.deliver(publication)) {
                case DeliveryResult.Received received -> {
                    String assessment = received.receipt().assess(java.util.List.of(
                            new Receipt.RequiredTarget("view", "item", args.length > 6 ? args[6] : "value"))).status();
                    System.out.println("{\"kind\":\"receipt\",\"attempts\":" + received.attempts()
                            + ",\"durable\":" + received.receipt().durable()
                            + ",\"assessment\":\"" + assessment + "\",\"raw\":\""
                            + Base64.getEncoder().encodeToString(received.receipt().raw().getBytes(StandardCharsets.UTF_8)) + "\"}");
                }
                case DeliveryResult.Unresolved unresolved -> System.out.println(
                        "{\"kind\":\"unresolved\",\"attempts\":" + unresolved.attempts()
                        + ",\"mayHaveSent\":" + unresolved.mayHaveSent()
                        + ",\"reason\":\"" + unresolved.reason() + "\",\"processingFailure\":"
                        + (unresolved.lastProcessingFailure() != null) + "}");
            }
        }
    }
}
