package io.zooglass.rabbitmq;

import io.zooglass.client.DeliveryResult;
import io.zooglass.client.Producer;
import io.zooglass.rabbitmq.journal.Journal;

/** Durable receipt resolution has no broker channel or delivery-tag authority. */
final class PublicationRecovery {
    static void resolve(Journal journal, Producer producer, Journal.Input input) throws Exception {
        var outcome = producer.deliver(input.publication());
        if (!(outcome instanceof DeliveryResult.Received received)) {
            var unresolved = (DeliveryResult.Unresolved) outcome;
            journal.hold(input, unresolved.reason().name(), unresolved.lastProcessingFailure());
            throw new IllegalStateException("Publication unresolved; explicit held retry required");
        }
        var receipt = received.receipt();
        if (!receipt.durable() || !receipt.assess(input.required()).status().equals("passed")) {
            journal.hold(input, "required-evidence", receipt);
            throw new IllegalStateException("Required durable receipt evidence missing");
        }
        journal.resolve(input, receipt);
    }

    private PublicationRecovery() {}
}
