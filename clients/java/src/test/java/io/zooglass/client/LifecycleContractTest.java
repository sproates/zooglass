package io.zooglass.client;

import java.net.http.WebSocket;
import java.nio.ByteBuffer;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

/** Deterministic late-callback checks complement the real socket tests. */
public final class LifecycleContractTest {
    private static final String RAW = """
            {"sourceId":"feed","epoch":"run","sourceEntityId":"item","publicationSequence":1,"type":"reading","payload":{}}
            """;
    private static final ProducerSettings SETTINGS = new ProducerSettings(
            "http://127.0.0.1:12345", "fixture-operator-token-at-least-32-characters");

    public static void main(String[] args) throws Exception {
        var publication = PreparedPublication.prepare(RAW);
        var retired = new WebSocketAttempt(SETTINGS, publication, System.nanoTime() + TimeUnit.SECONDS.toNanos(5));
        var socket = new Socket();
        retired.close();
        retired.onOpen(socket);
        retired.onText(socket, "malformed late reply", true);
        check(socket.sends == 0 && socket.aborted && !retired.mayHaveSent());
        check(retired.await().reason() == DeliveryResult.Reason.ABORTED);

        var sent = new WebSocketAttempt(SETTINGS, publication, System.nanoTime() + TimeUnit.SECONDS.toNanos(5));
        var opened = new Socket();
        sent.onOpen(opened);
        sent.close();
        check(sent.mayHaveSent() && opened.sends == 1 && opened.aborted);
        sent.onClose(opened, 1008, "late denial");
        check(sent.await().reason() == DeliveryResult.Reason.ABORTED);
        try (var producer = new Producer(SETTINGS)) {
            producer.close();
            var result = (DeliveryResult.Unresolved) producer.deliver(publication);
            check(result.reason() == DeliveryResult.Reason.CLOSED && result.attempts() == 0 && !result.mayHaveSent());
        }
        try (var producer = new Producer(SETTINGS)) {
            Thread.currentThread().interrupt();
            var result = (DeliveryResult.Unresolved) producer.deliver(publication);
            check(result.reason() == DeliveryResult.Reason.ABORTED && result.attempts() == 0 && Thread.currentThread().isInterrupted());
            Thread.interrupted();
        }
        System.out.println("Publication lifecycle contract passed");
    }

    private static void check(boolean condition) {
        if (!condition) throw new AssertionError("Lifecycle contract failed");
    }

    private static final class Socket implements WebSocket {
        int sends;
        boolean aborted;
        @Override public CompletableFuture<WebSocket> sendText(CharSequence data, boolean last) {
            sends++;
            return CompletableFuture.completedFuture(this);
        }
        @Override public CompletableFuture<WebSocket> sendBinary(ByteBuffer data, boolean last) { throw new AssertionError(); }
        @Override public CompletableFuture<WebSocket> sendPing(ByteBuffer data) { throw new AssertionError(); }
        @Override public CompletableFuture<WebSocket> sendPong(ByteBuffer data) { throw new AssertionError(); }
        @Override public CompletableFuture<WebSocket> sendClose(int code, String reason) { throw new AssertionError(); }
        @Override public void request(long count) {}
        @Override public String getSubprotocol() { return ""; }
        @Override public boolean isOutputClosed() { return aborted; }
        @Override public boolean isInputClosed() { return aborted; }
        @Override public void abort() { aborted = true; }
    }
}
