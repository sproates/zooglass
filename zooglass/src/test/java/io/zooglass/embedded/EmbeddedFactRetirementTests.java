package io.zooglass.embedded;

import static io.zooglass.embedded.EmbeddedFactFixtures.*;
import static io.zooglass.embedded.EmbeddedFactPublicationTests.score;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.MethodSource;
import org.junit.jupiter.params.provider.ValueSource;

class EmbeddedFactRetirementTests {
    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(strings = {"memory", "sqlite"})
    void canonicalControlsAdvanceEqualAndMixedFloorsWhileBackwardsRejectsAtomically(String storage) {
        var options = storage.equals("sqlite")
                ? EmbeddedOptions.sqlite(directory.resolve("floors.sqlite"), 1) : EmbeddedOptions.memory(1);
        try (var runtime = EmbeddedRuntime.open(configuration(storage, 10), options)) {
            runtime.publish(points(1, 1, 1, "0.1"));
            runtime.publish(points(2, 2, 1, "0.2"));
            var control = new FactRetirementReceipt.Control("corrected", "game", List.of("goals", "score"), 2);
            var applied = runtime.retireFacts(retire("corrected", 2));
            assertThat(applied).isEqualTo(new FactRetirementReceipt("factRetirement",
                    storage.equals("sqlite") ? "committed" : "applied", null, control, 3L,
                    Map.of("goals", 2L, "score", 2L), List.of("corrected")));
            score(runtime, "corrected", "0.2");
            assertThat(snapshot(runtime, "corrected").at("/data/goals/0/birthSequence").longValue()).isEqualTo(2);
            runtime.retireFacts(retire("original", 2));
            assertThat(runtime.retireFacts(retire("corrected", 2))).isEqualTo(new FactRetirementReceipt(
                    "factRetirement", "unchanged", null, control, 4L, Map.of("goals", 2L, "score", 2L), List.of()));
            runtime.retireFacts(retire("corrected", "[\"score\"]", 4));
            var before = snapshot(runtime, "corrected");
            var backwards = runtime.retireFacts(retire("corrected", 3));
            assertThat(backwards).isEqualTo(new FactRetirementReceipt("factRetirement", "rejected", "backwardsFactFloor",
                    new FactRetirementReceipt.Control("corrected", "game", List.of("goals", "score"), 3),
                    5L, Map.of(), List.of()));
            assertThat(snapshot(runtime, "corrected")).isEqualTo(before);
            var mixed = runtime.retireFacts(retire("corrected", 4));
            assertThat(mixed.status()).isEqualTo(storage.equals("sqlite") ? "committed" : "applied");
            assertThat(mixed.version()).isEqualTo(6L);
            assertThat(mixed.floors()).containsExactlyInAnyOrderEntriesOf(Map.of("goals", 4L, "score", 4L));
            assertThat(snapshot(runtime, "corrected").at("/data/goals")).isEmpty();
            score(runtime, "corrected", "0");
            assertThat(snapshot(runtime, "corrected").at("/status/publication").asText()).isEqualTo("ready");
        }
    }

    @Test
    void tombstonesKeepCapacityUntilRetirementAndRejectedCreateCanBeRetried() {
        try (var runtime = EmbeddedRuntime.open(configuration("memory", 1), EmbeddedOptions.memory(1))) {
            runtime.publish(points(1, 1, 1, "1"));
            runtime.publish(event(2, 1, 2, "retract", "{}"));
            assertThat(snapshot(runtime, "corrected").at("/status/fields/goals/facts/retainedCount").longValue()).isEqualTo(1);
            assertThat(snapshot(runtime, "corrected").at("/status/fields/goals/facts/activeCount").longValue()).isZero();
            var before = snapshot(runtime, "corrected");
            String newBirth = points(3, 3, 1, "2");
            assertThat(runtime.publish(newBirth).reason()).isEqualTo("factLimit");
            assertThat(snapshot(runtime, "corrected")).isEqualTo(before);
            runtime.retireFacts(retire("corrected", 3));
            // First-fact view still retains its active birth, so retiring one view is insufficient.
            assertThat(runtime.publish(newBirth).reason()).isEqualTo("factLimit");
            runtime.retireFacts(retire("original", 3));
            assertThat(runtime.publish(newBirth).status()).isEqualTo("applied");
            score(runtime, "corrected", "2");
            assertThat(snapshot(runtime, "corrected").at("/data/goals/0/birthSequence").longValue()).isEqualTo(3);
        }
    }

    static Stream<String> malformedControls() {
        String valid = retire("corrected", 2);
        return Stream.of(null, "", "null", "[]", "{}", valid + " {}",
                valid.replace("\"viewId\":\"corrected\"", "\"viewId\":\"corrected\",\"viewId\":\"corrected\""),
                valid.replace("\"minimumBirthSequence\":2", "\"minimumBirthSequence\":2,\"extra\":true"),
                valid.replace("\"minimumBirthSequence\":2", "\"minimumBirthSequence\":\"2\""),
                valid.replace("\"minimumBirthSequence\":2", "\"minimumBirthSequence\":2.0"),
                retire("corrected", 0), retire("corrected", -1), retire("corrected", 9007199254740992L),
                retire("corrected", "[]", 2), retire("corrected", "[\"goals\",\"goals\"]", 2),
                retire("corrected", "[null]", 2), retire("corrected", "[1]", 2),
                retire("corrected", "[\" \"]", 2), valid.replace("\"game\"", "\"\\uD800\""),
                valid.replace("\"corrected\"", "\" \""));
    }

    @ParameterizedTest
    @MethodSource("malformedControls")
    void malformedRetirementHasNullControlAndVersionAndDoesNotFailOwner(String input) {
        try (var runtime = EmbeddedRuntime.open(configuration("memory", 10), EmbeddedOptions.memory(1))) {
            assertThat(runtime.retireFacts(input)).isEqualTo(new FactRetirementReceipt(
                    "factRetirement", "rejected", "invalidFactRetirement", null, null, Map.of(), List.of()));
            assertThat(snapshot(runtime, "corrected").path("version").longValue()).isZero();
            assertThat(runtime.publish(points(1, 1, 1, "1")).status()).isEqualTo("applied");
        }
    }

    @Test
    void parsedRejectionsRetainCanonicalControlAndSafeIntegerBoundariesAreAccepted() {
        try (var runtime = EmbeddedRuntime.open(configuration("memory", 10), EmbeddedOptions.memory(1))) {
            runtime.publish(points(1, 1, 1, "1"));
            assertThat(runtime.retireFacts(retire("absent", 2))).isEqualTo(new FactRetirementReceipt(
                    "factRetirement", "rejected", "unknownView",
                    new FactRetirementReceipt.Control("absent", "game", List.of("goals", "score"), 2),
                    1L, Map.of(), List.of()));
            var missing = runtime.retireFacts(retire("corrected", "[\"score\",\"missing\"]", 2));
            assertThat(missing.reason()).isEqualTo("unknownFactField");
            assertThat(missing.control().fields()).containsExactly("missing", "score");
            assertThat(missing.floors()).isEmpty();
            assertThat(missing.version()).isEqualTo(1L);
            assertThat(runtime.retireFacts(retire("corrected", 1)).status()).isEqualTo("unchanged");
            var maximum = runtime.retireFacts(retire("corrected", 9007199254740991L));
            assertThat(maximum.status()).isEqualTo("applied");
            assertThat(maximum.floors()).containsExactlyInAnyOrderEntriesOf(
                    Map.of("goals", 9007199254740991L, "score", 9007199254740991L));
        }
    }

    @Test
    void publicReceiptCopiesNestedCollectionsAndRuntimeResultsStayDetached() {
        var fields = new ArrayList<>(List.of("goals", "score"));
        var control = new FactRetirementReceipt.Control("corrected", "game", fields, 2);
        var floors = new HashMap<>(Map.of("goals", 2L, "score", 2L));
        var changes = new ArrayList<>(List.of("corrected"));
        var expected = new FactRetirementReceipt("factRetirement", "applied", null, control, 2L, floors, changes);
        fields.clear();
        floors.clear();
        changes.clear();
        assertThat(expected.control().fields()).containsExactly("goals", "score");
        assertThat(expected.floors()).containsExactlyInAnyOrderEntriesOf(Map.of("goals", 2L, "score", 2L));
        assertThat(expected.changedViews()).containsExactly("corrected");
        FactRetirementReceipt actual;
        try (var runtime = EmbeddedRuntime.open(configuration("memory", 10), EmbeddedOptions.memory(1))) {
            runtime.publish(points(1, 1, 1, "1"));
            actual = runtime.retireFacts(retire("corrected", 2));
            runtime.retireFacts(retire("corrected", 3));
        }
        assertThat(actual).isEqualTo(expected);
        assertThatThrownBy(() -> actual.control().fields().clear()).isInstanceOf(UnsupportedOperationException.class);
        assertThatThrownBy(() -> actual.floors().clear()).isInstanceOf(UnsupportedOperationException.class);
        assertThatThrownBy(() -> actual.changedViews().clear()).isInstanceOf(UnsupportedOperationException.class);
    }
}
