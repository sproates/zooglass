package io.zooglass.client;

import java.net.ProtocolException;
import java.net.http.HttpClient;
import java.net.http.WebSocket;
import java.net.http.WebSocketHandshakeException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** Attempt-local callbacks cannot publish a result or send after this owner is retired. */
final class WebSocketAttempt implements WebSocket.Listener, AutoCloseable {
    record Result(Receipt receipt, DeliveryResult.Reason reason, boolean retry) {}

    private final ProducerSettings settings;
    private final PreparedPublication publication;
    private final long deadline;
    private final CompletableFuture<Result> result = new CompletableFuture<>();
    private final StringBuilder text = new StringBuilder();
    private CompletableFuture<WebSocket> handshake;
    private WebSocket socket;
    private int receivedBytes;
    private boolean sent;
    private boolean finished;

    WebSocketAttempt(ProducerSettings settings, PreparedPublication publication, long deadline) {
        this.settings = settings;
        this.publication = publication;
        this.deadline = deadline;
    }

    synchronized void start(HttpClient client) {
        if (finished) return;
        if (expired()) { fail(DeliveryResult.Reason.TIMEOUT, true); return; }
        try {
            handshake = client.newWebSocketBuilder()
                    .header("Authorization", "Bearer " + settings.bearer)
                    .buildAsync(settings.endpoint, this);
            handshake.whenComplete((ignored, error) -> {
                if (error != null) transportError(error);
            });
            if (finished) handshake.cancel(true);
        } catch (RuntimeException error) {
            fail(DeliveryResult.Reason.NETWORK, false);
        }
    }

    Result await() throws InterruptedException {
        try {
            return result.get(Math.max(0, deadline - System.nanoTime()), TimeUnit.NANOSECONDS);
        } catch (TimeoutException timeout) {
            synchronized (this) { fail(DeliveryResult.Reason.TIMEOUT, true); }
            return result.join();
        } catch (ExecutionException impossible) {
            throw new IllegalStateException("Attempt result completed exceptionally", impossible);
        }
    }

    @Override public synchronized void onOpen(WebSocket opened) {
        socket = opened;
        if (finished) { opened.abort(); return; }
        if (expired()) { fail(DeliveryResult.Reason.TIMEOUT, true); return; }
        if (!opened.getSubprotocol().isEmpty()) {
            fail(DeliveryResult.Reason.PROTOCOL_FAILURE, false);
            return;
        }
        // Close and cancellation share this lock with the send handoff.
        sent = true;
        try {
            opened.sendText(publication.text(), true).whenComplete((ignored, error) -> {
                if (error != null) transportError(error);
            });
            if (!finished) opened.request(1);
        } catch (RuntimeException error) {
            fail(DeliveryResult.Reason.NETWORK, true);
        }
    }

    @Override public synchronized CompletionStage<?> onText(WebSocket webSocket, CharSequence data, boolean last) {
        if (finished) return null;
        if (!sent) { fail(DeliveryResult.Reason.PROTOCOL_FAILURE, false); return null; }
        int bytes = data.toString().getBytes(StandardCharsets.UTF_8).length;
        if (bytes > settings.maxReceiptBytes - receivedBytes) {
            fail(DeliveryResult.Reason.PROTOCOL_FAILURE, false);
            return null;
        }
        receivedBytes += bytes;
        text.append(data);
        if (last) {
            try {
                Receipt receipt = Receipt.parse(text.toString(), publication.identity(), settings.maxReceiptBytes);
                if (expired()) fail(DeliveryResult.Reason.TIMEOUT, true);
                else finish(new Result(receipt, null, false));
            } catch (IllegalArgumentException error) {
                fail(DeliveryResult.Reason.PROTOCOL_FAILURE, false);
            }
        } else webSocket.request(1);
        return null;
    }

    @Override public synchronized CompletionStage<?> onBinary(WebSocket socket, ByteBuffer data, boolean last) {
        fail(DeliveryResult.Reason.PROTOCOL_FAILURE, false);
        return null;
    }

    @Override public synchronized CompletionStage<?> onClose(WebSocket socket, int status, String reason) {
        if (status == 1008) fail(DeliveryResult.Reason.ACCESS_REFUSED, false);
        else if (status == 1002 || status == 1003 || status == 1007 || status == 1009)
            fail(DeliveryResult.Reason.PROTOCOL_FAILURE, false);
        else fail(DeliveryResult.Reason.NETWORK, true);
        return null;
    }

    @Override public void onError(WebSocket socket, Throwable error) { transportError(error); }

    private synchronized void transportError(Throwable error) {
        while ((error instanceof java.util.concurrent.CompletionException
                || error instanceof ExecutionException) && error.getCause() != null) error = error.getCause();
        if (error instanceof WebSocketHandshakeException handshakeError) {
            int status = handshakeError.getResponse().statusCode();
            if (status == 401 || status == 403) fail(DeliveryResult.Reason.ACCESS_REFUSED, false);
            else if (status >= 500) fail(DeliveryResult.Reason.NETWORK, true);
            else fail(DeliveryResult.Reason.PROTOCOL_FAILURE, false);
        } else if (error instanceof ProtocolException) {
            fail(DeliveryResult.Reason.PROTOCOL_FAILURE, false);
        } else fail(DeliveryResult.Reason.NETWORK, true);
    }

    synchronized boolean mayHaveSent() { return sent; }
    private boolean expired() { return deadline - System.nanoTime() <= 0; }
    private void fail(DeliveryResult.Reason reason, boolean retry) { finish(new Result(null, reason, retry)); }

    private void finish(Result outcome) {
        if (finished) return;
        finished = true;
        result.complete(outcome);
        if (socket != null) socket.abort();
        if (handshake != null) handshake.cancel(true);
        text.setLength(0);
    }

    @Override public synchronized void close() { fail(DeliveryResult.Reason.ABORTED, false); }
}
