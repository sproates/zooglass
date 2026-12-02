package io.zooglass.client;

/** A receipt is evidence, not an automatic decision to checkpoint an upstream source. */
public sealed interface DeliveryResult {
    int attempts();

    record Received(Receipt receipt, int attempts) implements DeliveryResult {}

    record Unresolved(PreparedPublication publication, Reason reason, int attempts,
                      boolean mayHaveSent, Receipt lastProcessingFailure) implements DeliveryResult {}

    enum Reason {
        NETWORK, TIMEOUT, ACCESS_REFUSED, PROTOCOL_FAILURE,
        ABORTED, CLOSED, DEADLINE, PROCESSING_FAILURE
    }
}
