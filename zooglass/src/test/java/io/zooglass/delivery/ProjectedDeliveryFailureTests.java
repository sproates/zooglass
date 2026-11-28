package io.zooglass.delivery;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mockStatic;

import io.zooglass.access.AdmissionAccess;
import io.zooglass.api.ViewSnapshot;
import io.zooglass.runtime.Publication;
import io.zooglass.runtime.RuntimeConfiguration;
import io.zooglass.runtime.ViewCoordinator;
import org.junit.jupiter.api.Test;
import org.springframework.web.socket.WebSocketSession;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.BooleanSupplier;

class ProjectedDeliveryFailureTests {
    private static final JsonMapper JSON = new JsonMapper();

    @Test
    void failureRecheckingAnUnknownViewGrantLeavesTheExistingSubscriptionActive() {
        try (var fixture = new Fixture()) {
            var viewer = fixture.open("viewer", "first");
            var checks = new AtomicInteger();
            var failure = new IllegalStateException("grant recheck failed");
            BooleanSupplier permitted = () -> {
                if (checks.incrementAndGet() == 1) {
                    return true;
                }
                throw failure;
            };
            assertThatThrownBy(() -> fixture.broadcaster.subscribe(viewer, "unknown", "second", permitted))
                    .isSameAs(failure);
            assertThat(fixture.drain()).isEmpty();
            fixture.runtime.apply(event("first"));
            assertThat(fixture.drain()).extracting(Frame::session).containsExactly(viewer);
        }
    }

    @Test
    void failedOpeningRemovesExistingSubscriptionsAndAdmitsNeitherOpeningFrame() {
        try (var fixture = new Fixture()) {
            var viewer = fixture.open("viewer", "first");
            var other = fixture.open("other", "first");
            try (var conversion = mockStatic(ViewSnapshot.class)) {
                conversion.when(() -> ViewSnapshot.from(any()))
                        .thenThrow(new IllegalStateException("conversion"));
                assertThat(fixture.broadcaster.subscribe(viewer, "view", "second", () -> true))
                        .isEqualTo(SnapshotBroadcaster.Admission.FAILED);
            }
            assertThat(fixture.drain()).isEmpty();
            assertThat(fixture.driver.stoppedSessions).containsExactly("viewer");
            fixture.runtime.apply(event("first"));
            assertThat(fixture.drain()).extracting(Frame::session).containsExactly(other);
            fixture.runtime.apply(event("second"));
            assertThat(fixture.drain()).isEmpty();
        }
    }

    @Test
    void failedLiveProjectionClosesInterestedSessionsAndLeavesInstalledPublicationVisible() {
        try (var fixture = new Fixture()) {
            fixture.open("one", "affected");
            fixture.open("two", "affected");
            var other = fixture.open("other", "unaffected");
            var publication = event("affected");
            try (var conversion = mockStatic(ViewSnapshot.class)) {
                conversion.when(() -> ViewSnapshot.from(any()))
                        .thenThrow(new IllegalStateException("conversion"));
                assertThat(fixture.runtime.apply(publication).status()).isEqualTo("applied");
            }
            assertThat(fixture.drain()).isEmpty();
            assertThat(fixture.driver.closes).containsExactly("one:1011", "two:1011");
            assertThat(fixture.runtime.apply(publication).status()).isEqualTo("duplicate");
            assertThat(fixture.runtime.projectedSnapshot("view", "affected")
                               .orElseThrow()
                               .data()
                               .get("value"))
                    .isEqualTo(JSON.readTree("{\"n\":1}"));
            fixture.runtime.apply(event("unaffected"));
            var frames = fixture.drain();
            assertThat(frames).extracting(Frame::session).containsExactly(other);
            assertThat(frames.getFirst().content().path("version").longValue()).isEqualTo(2);
        }
    }

    private record Frame(WebSocketSession session, JsonNode content) {
    }

    private static Publication event(String entity) {
        return new Publication(
                "feed", "run", entity, 1, "event", JSON.createObjectNode().put("n", 1));
    }

    private static final class Fixture implements AutoCloseable {
        final ControlledDeliveryDriver driver = new ControlledDeliveryDriver();
        final ViewCoordinator runtime = new ViewCoordinator(new RuntimeConfiguration(2, "memory", 8,
                4, 4, List.of(new RuntimeConfiguration.Source("feed", "run")),
                List.of(new RuntimeConfiguration.View("view",
                        Map.of("value",
                                new RuntimeConfiguration.Field("feed", "event", "arrival"))))));
        final SnapshotBroadcaster broadcaster =
                new SnapshotBroadcaster(JSON, runtime, new AdmissionAccess(), driver);

        WebSocketSession open(String id, String entity) {
            var session = ResumableWriterTests.session(id);
            broadcaster.registerSession(session);
            assertThat(broadcaster.subscribe(session, "view", entity, () -> true))
                    .isEqualTo(SnapshotBroadcaster.Admission.ADMITTED);
            assertThat(drain())
                    .extracting(frame -> frame.content().path("type").asString())
                    .containsExactly("subscribed", "view-update");
            return session;
        }

        List<Frame> drain() {
            var result = new ArrayList<Frame>();
            driver.runTurns();
            while (!driver.handoffs.isEmpty()) {
                var handoff = driver.handoffs.remove();
                result.add(new Frame(handoff.session(), JSON.readTree(handoff.payload())));
                handoff.finish();
                driver.runTurns();
            }
            return result;
        }

        public void close() {
            try {
                broadcaster.close();
            } finally {
                runtime.close();
            }
        }
    }
}
