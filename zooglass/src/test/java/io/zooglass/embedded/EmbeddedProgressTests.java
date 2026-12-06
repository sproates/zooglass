package io.zooglass.embedded;

import static io.zooglass.embedded.EmbeddedProgressFixtures.*;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.MethodSource;
import org.junit.jupiter.params.provider.ValueSource;

class EmbeddedProgressTests {
    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void gapConfirmationLatePoliciesAndLatestControlRetryRetainTheirOwnVersions(String storage) {
        var file = directory.resolve("progress.sqlite");
        var options = storage.equals("sqlite") ? EmbeddedOptions.sqlite(file, 1) : EmbeddedOptions.memory(1);
        try (var runtime = EmbeddedRuntime.open(configuration(storage), options)) {
            var original = runtime.publish(event(40));
            runtime.publish(event(42));
            assertThat(input(runtime).path("missingRanges"))
                    .isEqualTo(JSON.readTree("[{\"from\":41,\"through\":41,\"status\":\"provisional\"}]"));
            var advance = runtime.advanceProgress(control(42));
            assertThat(advance).isEqualTo(new ProgressReceipt("watermark",
                    storage.equals("sqlite") ? "committed" : "applied", storage,
                    new PublicationReceipt.Stream("fleet", "v1", "car"), 42L, 3L, List.of("mixed")));
            assertThat(input(runtime).path("missingRanges"))
                    .isEqualTo(JSON.readTree("[{\"from\":41,\"through\":41,\"status\":\"confirmed\"}]"));
            assertThat(input(runtime).path("completeThrough").isNull()).isTrue();
            assertThat(runtime.publish(event(40)).targets()).isEqualTo(original.targets());
            assertThat(input(runtime).path("sourceContractViolated").booleanValue()).isFalse();

            var late = runtime.publish(event(41));
            assertThat(late.version()).isEqualTo(4L);
            assertThat(late.targets().getFirst().fields()).containsExactly(
                    new PublicationReceipt.Field("accept", "accepted", null, true),
                    new PublicationReceipt.Field("reject", "rejected", "behindWatermark", false));
            assertThat(snapshot(runtime).at("/publicationSequences/accept"))
                    .isEqualTo(JSON.readTree("[40,41,42]"));
            assertThat(snapshot(runtime).at("/publicationSequences/reject"))
                    .isEqualTo(JSON.readTree("[40,42]"));
            assertThat(input(runtime).path("completeness").asText()).isEqualTo("violated");
            assertThat(input(runtime).path("missingRanges")).isEmpty();
            assertThat(runtime.advanceProgress(control(42))).isEqualTo(new ProgressReceipt("watermark", "duplicate",
                    storage.equals("sqlite") ? "alreadyCommitted" : "alreadyApplied", advance.stream(), 42L, 3L, List.of()));
            var backwards = runtime.advanceProgress(control(41));
            assertThat(backwards.status()).isEqualTo("rejected");
            assertThat(backwards.reason()).isEqualTo("backwardsWatermark");
            assertThat(backwards.version()).isEqualTo(4L);
            assertThat(runtime.publish(event(39)).reason()).isEqualTo("beforeProgressStart");
        }
        if (storage.equals("sqlite")) {
            try (var reopened = EmbeddedRuntime.open(configuration(storage), options)) {
                assertThat(input(reopened).path("completeness").asText()).isEqualTo("violated");
                assertThat(reopened.publish(event(41)).status()).isEqualTo("duplicate");
                assertThat(reopened.advanceProgress(control(42)).version()).isEqualTo(3L);
                assertThat(reopened.advanceProgress(control(41)).reason()).isEqualTo("backwardsWatermark");
            }
        }
    }

    @Test
    void filledGapBeforeWatermarkEstablishesOnlyTheDeclaredCompletePrefix() {
        try (var runtime = EmbeddedRuntime.open(configuration("memory"), EmbeddedOptions.memory(1))) {
            runtime.publish(event(40));
            runtime.publish(event(42));
            runtime.publish(event(41));
            runtime.advanceProgress(control(42));
            assertThat(input(runtime).path("completeness").asText()).isEqualTo("completeThrough");
            assertThat(input(runtime).path("completeThrough").longValue()).isEqualTo(42);
            runtime.publish(event(44));
            assertThat(input(runtime).path("completeThrough").longValue()).isEqualTo(42);
            assertThat(input(runtime).path("missingRanges"))
                    .isEqualTo(JSON.readTree("[{\"from\":43,\"through\":43,\"status\":\"provisional\"}]"));
        }
    }

    static Stream<String> malformedControls() {
        String valid = control(40);
        return Stream.of(null, "", "null", "[]", "{}", valid + " {}",
                valid.replace("\"throughSequence\":40", "\"throughSequence\":40,\"throughSequence\":40"),
                valid.replace("\"throughSequence\":40", "\"throughSequence\":40,\"extra\":true"),
                valid.replace("\"throughSequence\":40", "\"throughSequence\":\"40\""),
                valid.replace("\"throughSequence\":40", "\"throughSequence\":40.0"),
                control(0), control(-1), control(9007199254740992L),
                valid.replace("\"fleet\"", "\" \""),
                valid.replace("\"car\"", "\"\\uD800\""));
    }

    @ParameterizedTest
    @MethodSource("malformedControls")
    void malformedControlsReturnNullableReceiptsWithoutPoisoningTheOwner(String text) {
        try (var runtime = EmbeddedRuntime.open(configuration("memory"), EmbeddedOptions.memory(1))) {
            assertThat(runtime.advanceProgress(text)).isEqualTo(new ProgressReceipt(
                    "watermark", "rejected", "invalidProgress", null, null, null, List.of()));
            assertThat(snapshot(runtime).path("version").longValue()).isZero();
            assertThat(runtime.advanceProgress(control(40)).status()).isEqualTo("applied");
        }
    }

    @Test
    void parsedRejectionsKeepIdentityAndCurrentVersionAndSafeIntegerMaximumIsAccepted() {
        try (var runtime = EmbeddedRuntime.open(configuration("memory"), EmbeddedOptions.memory(1))) {
            runtime.publish(event(40));
            var belowStart = runtime.advanceProgress(control(39));
            assertThat(belowStart).isEqualTo(new ProgressReceipt("watermark", "rejected", "invalidProgress",
                    new PublicationReceipt.Stream("fleet", "v1", "car"), 39L, 1L, List.of()));
            assertThat(runtime.advanceProgress(control("unknown", "car", 40)).reason()).isEqualTo("unknownSource");
            assertThat(runtime.advanceProgress(control(40).replace("v1", "wrong")).reason()).isEqualTo("unknownEpoch");
            assertThat(runtime.advanceProgress(control("shared", "car", 40)).reason()).isEqualTo("progressUntracked");
            var maximum = runtime.advanceProgress(control(9007199254740991L));
            assertThat(maximum.status()).isEqualTo("applied");
            assertThat(maximum.throughSequence()).isEqualTo(9007199254740991L);
            assertThat(maximum.version()).isEqualTo(2L);
        }
        String startsAtOne = configuration("memory").replace("\"startSequence\":40", "\"startSequence\":1");
        try (var runtime = EmbeddedRuntime.open(startsAtOne, EmbeddedOptions.memory(1))) {
            assertThat(runtime.advanceProgress(control(1)).status()).isEqualTo("applied");
        }
    }

    @Test
    void receiptCopiesItsListAndRemainsDetachedAfterLaterCallsAndClose() {
        var changes = new ArrayList<>(List.of("mixed"));
        var receipt = new ProgressReceipt("watermark", "applied", "memory",
                new PublicationReceipt.Stream("fleet", "v1", "car"), 40L, 1L, changes);
        changes.clear();
        assertThat(receipt.changedViews()).containsExactly("mixed");
        assertThatThrownBy(() -> receipt.changedViews().add("other")).isInstanceOf(UnsupportedOperationException.class);
        ProgressReceipt actual;
        try (var runtime = EmbeddedRuntime.open(configuration("memory"), EmbeddedOptions.memory(1))) {
            actual = runtime.advanceProgress(control(40));
            runtime.advanceProgress(control(42));
        }
        assertThat(actual).isEqualTo(receipt);
        assertThatThrownBy(() -> actual.changedViews().clear()).isInstanceOf(UnsupportedOperationException.class);
    }
}
