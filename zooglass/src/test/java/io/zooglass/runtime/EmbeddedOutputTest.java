package io.zooglass.runtime;

import static io.zooglass.runtime.StateRowJson.JSON;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedOutput;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.RuntimeClosedException;
import io.zooglass.embedded.RuntimeUnavailableException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.time.Duration;
import java.util.UUID;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;

@Timeout(30)
class EmbeddedOutputTest {
    static final String CONFIG = """
            {"contractVersion":2,"storage":"sqlite","maxStreams":10,"identityWindow":10,
             "maxHistoryEntries":10,"sources":[{"id":"orders","epoch":"v1"}],
             "views":[{"id":"summary","fields":{
              "order":{"sourceId":"orders","type":"updated","mode":"latestBySequence"}}}]}
            """;
    static final EmbeddedOutput.Options LIMITS = new EmbeddedOutput.Options("worker", 2, 8192, 4096);
    @TempDir Path directory;

    static String event(String entity, int sequence) {
        return """
                {"sourceId":"orders","epoch":"v1","sourceEntityId":"%s","publicationSequence":%d,
                 "type":"updated","payload":{"value":"café","amount":12345678901234567890.123456789}}
                """.formatted(entity, sequence);
    }

    private EmbeddedOptions options() {
        return EmbeddedOptions.sqlite(directory.resolve("orders"), 2);
    }

    @Test
    void multibytePropertyNamesAcceptedByIngressRemainReadableAndAcknowledgeable() {
        var limits = new EmbeddedOutput.Options("worker", 1, 131072, 131072);
        String key = "界".repeat(20_000);
        EmbeddedOutput.Change first;
        try (var owner = EmbeddedRuntime.createWithOutput(CONFIG, options(), limits)) {
            var publication = event("A", 1).replace("value", key);
            assertThat(owner.publish(publication).status()).isEqualTo("committed");
            first = owner.output().peek().orElseThrow();
            assertThat(JSON.readTree(first.json()).at("/snapshot/data/order").has(key)).isTrue();
        }
        try (var owner = EmbeddedRuntime.reopenWithOutput(CONFIG, options(), limits, first.feedId())) {
            var feed = owner.output();
            assertThat(feed.peek()).contains(first);
            feed.acknowledge(first.feedId(), first.offset());
            assertThat(feed.peek()).isEmpty();
        }
    }

    @Test
    void retryAtCapacityAndRestartPreserveOffsetsAcrossEntities() throws Exception {
        EmbeddedOutput.Change first;
        EmbeddedOutput.Change second;
        var retry = event("B", 2);
        try (var owner = EmbeddedRuntime.createWithOutput(CONFIG, options(), LIMITS);
                var live = owner.subscribe("summary", "B")) {
            var feed = owner.output();
            var id = feed.status().feedId();
            assertThat(feed.status()).isEqualTo(new EmbeddedOutput.Status(id, LIMITS, null, 0, 0, 0, 0, 0, 0));
            assertThat(feed.peek()).isEmpty();
            assertThat(live.next(Duration.ZERO).orElseThrow().version()).isZero();
            owner.publish(event("A", 1));
            first = feed.peek().orElseThrow();
            assertThat(first.offset()).isOne();
            assertThat(first.feedId()).isEqualTo(id);
            assertThat(JSON.readTree(first.json()).get("snapshot"))
                    .isEqualTo(JSON.readTree(owner.snapshot("summary", "A").orElseThrow().json()));
            assertThat(first.json()).contains("12345678901234567890.123456789");
            owner.publish(event("B", 1));
            var before = live.next(Duration.ZERO).orElseThrow();
            assertThat(owner.publish(retry).reason()).isEqualTo("outputFull");
            assertThat(owner.publish(event("B", 1)).status()).isEqualTo("duplicate");
            assertThat(feed.peek()).contains(first);
            assertThat(feed.status().fullRefusals()).isOne();
            long size = feed.status().pendingBytes();
            feed.acknowledge(id, 1);
            second = feed.peek().orElseThrow();
            assertThat(second.offset()).isEqualTo(2);
            assertThat(feed.status().pendingBytes()).isEqualTo(size - first.json().getBytes(StandardCharsets.UTF_8).length);
            assertThat(owner.snapshot("summary", "B")).contains(before);
            assertThat(live.next(Duration.ZERO)).isEmpty();
            assertThat(owner.publish(retry).status()).isEqualTo("committed");
            assertThat(live.next(Duration.ZERO).orElseThrow().version()).isEqualTo(3);
        }
        var id = first.feedId();
        try (var owner = EmbeddedRuntime.reopenWithOutput(CONFIG, options(), LIMITS, id)) {
            var feed = owner.output();
            assertThat(feed.peek()).contains(second);
            assertThat(feed.status().fullRefusals()).isZero();
            feed.acknowledge(id, 1);
            assertThat(feed.peek()).contains(second);
            feed.acknowledge(id, 2);
            assertThat(feed.peek().orElseThrow().offset()).isEqualTo(3);
            feed.acknowledge(id, 3);
            assertThat(feed.status()).isEqualTo(new EmbeddedOutput.Status(id, LIMITS, null, 3, 3, 0, 0, 0, 0));
        }
        try (var owner = EmbeddedRuntime.reopenWithOutput(CONFIG, options(), LIMITS, id)) {
            assertThat(owner.output().peek()).isEmpty();
            owner.output().acknowledge(id, 1);
            assertThat(owner.publish(retry).status()).isEqualTo("duplicate");
            assertThat(owner.output().peek()).isEmpty();
            owner.publish(event("A", 2));
            assertThat(owner.output().peek().orElseThrow().offset()).isEqualTo(4);
        }
    }

    @Test
    void invalidOperationsDoNotPoisonTheOwnerAndClosureInvalidatesTheHandle() {
        EmbeddedOutput feed;
        try (var owner = EmbeddedRuntime.createWithOutput(CONFIG, options(), LIMITS)) {
            feed = owner.output();
            assertThatThrownBy(() -> owner.registerView("{}")).isInstanceOf(UnsupportedOperationException.class);
            var id = feed.status().feedId();
            assertThatThrownBy(() -> feed.acknowledge(id, 1)).isInstanceOf(IllegalArgumentException.class);
            owner.publish(event("A", 1));
            owner.publish(event("B", 1));
            var before = feed.status();
            for (long offset : new long[] {-1, 0, 2, Long.MAX_VALUE}) {
                assertThatThrownBy(() -> feed.acknowledge(id, offset)).isInstanceOf(IllegalArgumentException.class);
            }
            assertThatThrownBy(() -> feed.acknowledge(null, 1)).isInstanceOf(IllegalArgumentException.class);
            assertThatThrownBy(() -> feed.acknowledge(UUID.randomUUID(), 1)).isInstanceOf(IllegalArgumentException.class);
            assertThat(feed.status()).isEqualTo(before);
            feed.acknowledge(id, 1);
            assertThatThrownBy(() -> feed.acknowledge(UUID.randomUUID(), 1)).isInstanceOf(IllegalArgumentException.class);
            assertThat(feed.peek().orElseThrow().offset()).isEqualTo(2);
        }
        assertThatThrownBy(feed::peek).isInstanceOf(RuntimeClosedException.class);
        assertThatThrownBy(feed::status).isInstanceOf(RuntimeClosedException.class);
        assertThatThrownBy(() -> feed.acknowledge(null, 1)).isInstanceOf(RuntimeClosedException.class);
        assertThatThrownBy(() -> EmbeddedRuntime.reopenWithOutput(CONFIG, options(), LIMITS, UUID.randomUUID()))
                .isInstanceOf(RuntimeUnavailableException.class);
        assertThatThrownBy(() -> EmbeddedRuntime.open(CONFIG, options())).isInstanceOf(RuntimeUnavailableException.class);
        try (var ordinary = EmbeddedRuntime.open(CONFIG.replace("sqlite", "memory"), EmbeddedOptions.memory(1))) {
            assertThatThrownBy(ordinary::output).isInstanceOf(UnsupportedOperationException.class);
        }
    }

    @Test
    void oversizedAndTotalByteLimitsAreDistinctAndReleasedExactly() {
        int size;
        var input = event("A", 1);
        try (var probe = EmbeddedRuntime.createWithOutput(CONFIG, EmbeddedOptions.sqlite(directory.resolve("probe"), 1), LIMITS)) {
            probe.publish(input);
            size = probe.output().peek().orElseThrow().json().getBytes(StandardCharsets.UTF_8).length;
        }
        var limits = new EmbeddedOutput.Options("worker", 10, size, size);
        try (var owner = EmbeddedRuntime.createWithOutput(CONFIG, options(), limits)) {
            var feed = owner.output();
            assertThat(owner.publish(input.replace("café", "larger")).reason()).isEqualTo("outputRecordTooLarge");
            assertThat(feed.status().oversizedRefusals()).isOne();
            assertThat(feed.peek()).isEmpty();
            assertThat(owner.publish(input).status()).isEqualTo("committed");
            assertThat(feed.status().pendingBytes()).isEqualTo(size);
            var other = event("B", 1);
            assertThat(owner.publish(other).reason()).isEqualTo("outputFull");
            feed.acknowledge(feed.status().feedId(), 1);
            assertThat(owner.publish(other).status()).isEqualTo("committed");
            assertThat(feed.status().pendingBytes()).isEqualTo(size);
        }
    }

    @Test
    void simultaneousAcknowledgementsOfOneHeadCannotConsumeItsSuccessor() throws Exception {
        try (var owner = EmbeddedRuntime.createWithOutput(CONFIG, options(), LIMITS);
                var workers = Executors.newFixedThreadPool(2)) {
            var feed = owner.output();
            var id = feed.status().feedId();
            owner.publish(event("A", 1));
            owner.publish(event("B", 1));
            var start = new java.util.concurrent.CyclicBarrier(2);
            java.util.concurrent.Callable<Void> attempt = () -> {
                start.await(5, TimeUnit.SECONDS);
                feed.acknowledge(id, 1);
                return null;
            };
            var first = workers.submit(attempt);
            var second = workers.submit(attempt);
            first.get(10, TimeUnit.SECONDS);
            second.get(10, TimeUnit.SECONDS);
            assertThat(feed.peek().orElseThrow().offset()).isEqualTo(2);
        }
    }
}
