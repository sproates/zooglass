package io.zooglass.rabbitmq;

import com.rabbitmq.client.ConnectionFactory;
import com.rabbitmq.client.DefaultSaslConfig;
import com.rabbitmq.client.Connection;
import com.rabbitmq.client.LongString;
import java.io.ByteArrayInputStream;
import java.net.http.HttpClient;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.time.Duration;
import java.util.Base64;
import java.util.HexFormat;
import java.util.Map;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLParameters;
import javax.net.ssl.TrustManagerFactory;

/** Both broker transports use the configured principal, CA and broker hostname. */
public record BrokerSecurity(String profile, String principal, String caSha256) {
    static final int FRAME_BYTES = 8192;
    static final String BROKER_VERSION = "4.4.1";

    public BrokerSecurity {
        if (!"tls".equals(profile) && !"loopback-plaintext".equals(profile))
            throw new IllegalArgumentException("Choose tls or loopback-plaintext");
        if (principal == null || !principal.matches("[A-Za-z0-9._@-]{1,128}"))
            throw new IllegalArgumentException("Invalid broker principal");
        if ("tls".equals(profile) ? caSha256 == null || !caSha256.matches("[0-9a-f]{64}") : caSha256 != null)
            throw new IllegalArgumentException("Declare a SHA-256 CA fingerprint for TLS only");
    }

    boolean tls() { return profile.equals("tls"); }

    public static ConnectionFactory connectFactory(AdapterConfig config, Map<String,String> environment) throws Exception {
        var factory = new ConnectionFactory();
        var security = config.security();
        factory.setHost(config.host());
        factory.setPort(config.amqpPort());
        factory.setVirtualHost(config.virtualHost());
        factory.setUsername(security.principal());
        factory.setPassword(password(environment));
        factory.setSaslConfig(DefaultSaslConfig.PLAIN);
        if (security.tls()) {
            factory.useSslProtocol(security.trustContext(environment));
            factory.enableHostnameVerification();
        }
        factory.setAutomaticRecoveryEnabled(false);
        factory.setTopologyRecoveryEnabled(false);
        factory.setRequestedFrameMax(FRAME_BYTES);
        factory.setMaxInboundMessageBodySize(InputMapping.BODY_BYTES + 1);
        factory.setConnectionTimeout(3000);
        factory.setHandshakeTimeout(3000);
        factory.setChannelRpcTimeout(3000);
        factory.setWorkPoolTimeout(3000);
        factory.setShutdownTimeout(1000);
        factory.setRequestedHeartbeat(5);
        return factory;
    }

    /** Validate the handshake before using this connection to replay or consume. */
    public static void verifyConnection(AdapterConfig config, Connection connection) {
        var properties = connection.getServerProperties();
        if (connection.getFrameMax() != FRAME_BYTES
                || !serverString(properties.get("cluster_name")).equals(config.clusterName())
                || !serverString(properties.get("product")).equals("RabbitMQ")
                || !serverString(properties.get("version")).equals(BROKER_VERSION))
            throw new IllegalStateException("Unexpected RabbitMQ handshake identity or negotiated frame limit");
    }

    private static String serverString(Object property) {
        if (property instanceof String text) return text;
        if (property instanceof LongString text) return text.toString();
        throw new IllegalStateException("Missing RabbitMQ handshake identity");
    }

    HttpClient managementClient(Map<String,String> environment) throws Exception {
        var builder = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1)
                .proxy(HttpClient.Builder.NO_PROXY).followRedirects(HttpClient.Redirect.NEVER)
                .connectTimeout(Duration.ofSeconds(3));
        if (tls()) {
            var parameters = new SSLParameters();
            parameters.setEndpointIdentificationAlgorithm("HTTPS");
            builder.sslContext(trustContext(environment)).sslParameters(parameters);
        }
        return builder.build();
    }

    String authorization(Map<String,String> environment) {
        byte[] credentials = (principal + ":" + password(environment)).getBytes(StandardCharsets.UTF_8);
        return "Basic " + Base64.getEncoder().encodeToString(credentials);
    }

    private static String password(Map<String,String> environment) {
        String secret = environment.get("ZOOGLASS_RABBITMQ_PASSWORD");
        if (secret == null || secret.isEmpty() || secret.length() > 4096
                || secret.codePoints().anyMatch(Character::isISOControl)
                || !StandardCharsets.UTF_8.newEncoder().canEncode(secret))
            throw new IllegalArgumentException("Supply ZOOGLASS_RABBITMQ_PASSWORD");
        return secret;
    }

    private SSLContext trustContext(Map<String,String> environment) throws Exception {
        String location = environment.get("ZOOGLASS_RABBITMQ_CA_FILE");
        if (location == null || !Path.of(location).isAbsolute())
            throw new IllegalArgumentException("Supply an absolute ZOOGLASS_RABBITMQ_CA_FILE path");
        byte[] bytes;
        try (var input = Files.newInputStream(Path.of(location))) { bytes = input.readNBytes(65537); }
        if (bytes.length > 65536) throw new IllegalArgumentException("Broker CA exceeds 64 KiB");
        String pem = new String(bytes, StandardCharsets.US_ASCII).strip();
        if (!pem.matches("(?s)-----BEGIN CERTIFICATE-----\\s+[A-Za-z0-9+/=\\r\\n]+\\s*-----END CERTIFICATE-----"))
            throw new IllegalArgumentException("Supply one PEM CA certificate");
        var ca = (X509Certificate) CertificateFactory.getInstance("X.509").generateCertificate(new ByteArrayInputStream(bytes));
        if (ca.getBasicConstraints() < 0 || !caSha256.equals(HexFormat.of().formatHex(
                MessageDigest.getInstance("SHA-256").digest(ca.getEncoded()))))
            throw new IllegalArgumentException("Wrong broker CA");
        ca.checkValidity();
        var trust = KeyStore.getInstance("PKCS12");
        trust.load(null, null);
        trust.setCertificateEntry("broker-ca", ca);
        var managers = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        managers.init(trust);
        var context = SSLContext.getInstance("TLS");
        context.init(null, managers.getTrustManagers(), null);
        return context;
    }
}
