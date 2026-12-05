package io.zooglass.rabbitmq;

import com.rabbitmq.client.AMQP;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.atomic.AtomicBoolean;

/** Independent publisher/queue observer for the real-service tests. Never used by the adapter. */
public final class BrokerControl {
    public static void main(String[] args) throws Exception {
        var config = AdapterConfig.read(Path.of(args[0]));
        var factory = BrokerSecurity.connectFactory(config, System.getenv());
        factory.setUsername("fixture-admin");
        try (var connection = factory.newConnection(); var channel = connection.createChannel()) {
            if (args[1].equals("publish") || args[1].equals("publish-priority")) {
                var returned = new AtomicBoolean();
                channel.addReturnListener(ignored -> returned.set(true));
                channel.confirmSelect();
                var properties = new AMQP.BasicProperties.Builder().deliveryMode(2);
                if (args[1].equals("publish-priority")) properties.priority(0);
                channel.basicPublish(config.exchange(), config.routingKeys().getFirst(), true,
                        properties.build(), Files.readAllBytes(Path.of(args[2])));
                channel.waitForConfirmsOrDie(3000);
                if (returned.get()) throw new AssertionError("Confirmed publication was returned");
                System.out.println("confirmed");
            } else if (args[1].equals("count")) {
                System.out.println(channel.queueDeclarePassive(config.queue()).getMessageCount());
            } else if (args[1].equals("consumers")) {
                System.out.println(channel.queueDeclarePassive(config.queue()).getConsumerCount());
            } else throw new IllegalArgumentException("Unsupported fixture command");
        }
    }
}
