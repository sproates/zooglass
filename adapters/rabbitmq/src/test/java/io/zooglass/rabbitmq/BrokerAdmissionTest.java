package io.zooglass.rabbitmq;

import com.rabbitmq.client.AMQP;
import com.rabbitmq.client.ShutdownSignalException;
import java.nio.file.Path;

/** Real TLS/ACL probe, launched against a separately provisioned finite fixture. */
public final class BrokerAdmissionTest {
    public static void main(String[] args) throws Exception {
        var config = AdapterConfig.read(Path.of(args[0]));
        String mode = args[1];
        if (mode.equals("http")) {
            try (var admission = TopologyAdmission.create(config, System.getenv())) { admission.verify(); }
        } else {
            try (var connection = BrokerSecurity.connectFactory(config, System.getenv()).newConnection()) {
                BrokerSecurity.verifyConnection(config, connection);
                {
                    var channel = connection.createChannel();
                    if (mode.equals("amqp")) {
                        if (channel.queueDeclarePassive(config.queue()).getConsumerCount() != 0)
                            throw new AssertionError("Unexpected competing consumer");
                    } else if (mode.equals("acl")) {
                        try {
                            channel.queueDeclare("forbidden", true, false, false, null);
                            throw new AssertionError("Adapter was allowed to configure resources");
                        } catch (java.io.IOException | ShutdownSignalException refused) { denied(refused); }
                        {
                            var writer = connection.createChannel();
                            writer.confirmSelect();
                            try {
                                writer.basicPublish(config.exchange(), config.routingKeys().getFirst(),
                                        new AMQP.BasicProperties.Builder().deliveryMode(2).build(), new byte[]{1});
                                writer.waitForConfirmsOrDie(3000);
                                throw new AssertionError("Adapter was allowed to publish");
                            } catch (java.io.IOException | ShutdownSignalException refused) { denied(refused); }
                        }
                    } else throw new IllegalArgumentException("Unknown probe mode");
                }
            }
        }
        System.out.println("Broker admission " + mode + " passed");
    }

    private static void denied(Throwable failure) {
        for (Throwable cause = failure; cause != null; cause = cause.getCause()) {
            if (cause instanceof ShutdownSignalException shutdown
                    && shutdown.getReason() instanceof AMQP.Channel.Close close && close.getReplyCode() == 403) return;
        }
        throw new AssertionError("Expected a broker ACCESS_REFUSED channel close", failure);
    }
}
