package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;
import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.ViewRegistrationResult;
import java.nio.file.Path;
import java.util.List;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.json.JsonMapper;

/** Finite observation, not a performance threshold or capacity benchmark. */
@Timeout(60)
class EmbeddedRegistrationCostTest {
    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(ints = {100, 1000})
    void observeRegistrationAndQueuedPublicationAtTwoRetainedStateSizes(int rows) throws Exception {
        var configuration = new RuntimeConfiguration(2, "sqlite", 2000, 10, 3,
                List.of(new RuntimeConfiguration.Source("fleet", "trip-1")),
                List.of(IdentityFixtures.view("original", "latestBySequence")));
        String json = new JsonMapper().writeValueAsString(configuration);
        try (var runtime = EmbeddedRuntime.open(json, EmbeddedOptions.sqlite(directory.resolve("cost.sqlite"), 1))) {
            for (int entity = 0; entity < rows; entity++) {
                assertThat(runtime.publish(input(entity, 1)).status()).isEqualTo("committed");
            }
            var ownerField = EmbeddedRuntime.class.getDeclaredField("owner");
            ownerField.setAccessible(true);
            var owner = ownerField.get(runtime);
            var coordinatorField = EmbeddedRuntimeOwner.class.getDeclaredField("coordinator");
            coordinatorField.setAccessible(true);
            Object coordinator = coordinatorField.get(owner);
            for (int sample = 0; sample < 3; sample++) {
                int sequence = sample + 2;
                var publication = new FutureTask<Long>(() -> {
                    assertThat(runtime.publish(input(0, sequence)).status()).isEqualTo("committed");
                    return System.nanoTime();
                });
                Thread publisher = Thread.ofPlatform().daemon().unstarted(publication);
                long start;
                long registered;
                try {
                    synchronized (coordinator) {
                        publisher.start();
                        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
                        while (publisher.getState() != Thread.State.BLOCKED && !publication.isDone()
                                && System.nanoTime() < deadline) Thread.sleep(1);
                        assertThat(publisher.getState()).isEqualTo(Thread.State.BLOCKED);
                        String definition = """
                                {"id":"added-%d","fields":{"position":{"sourceId":"fleet",
                                 "type":"position","mode":"latestBySequence"}}}
                                """.formatted(sample);
                        start = System.nanoTime();
                        assertThat(runtime.registerView(definition)).isEqualTo(ViewRegistrationResult.REGISTERED);
                        registered = System.nanoTime();
                    }
                    long completed = publication.get(10, TimeUnit.SECONDS);
                    assertThat(runtime.snapshot("added-" + sample, "0").orElseThrow().version()).isEqualTo(rows + sample + 1L);
                    System.out.printf(java.util.Locale.ROOT,
                            "REGISTRATION_COST initialRows=%d sample=%d registerMs=%.3f queuedPublicationMs=%.3f%n",
                            rows, sample + 1, (registered - start) / 1e6, (completed - start) / 1e6);
                } finally {
                    publisher.join(10_000);
                    assertThat(publisher.isAlive()).isFalse();
                }
            }
        }
    }

    private static String input(int entity, int sequence) {
        return """
                {"sourceId":"fleet","epoch":"trip-1","sourceEntityId":"%d","publicationSequence":%d,
                 "type":"position","payload":{"speed":12}}
                """.formatted(entity, sequence);
    }
}
