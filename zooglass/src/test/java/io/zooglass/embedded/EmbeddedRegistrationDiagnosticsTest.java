package io.zooglass.embedded;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.stream.Stream;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.MethodSource;
import org.junit.jupiter.api.Test;

class EmbeddedRegistrationDiagnosticsTest {
    private static final String VIEW = """
            {"id":"added","fields":{"value":{"sourceId":"feed","type":"reading","mode":"arrival"}}}
            """;

    static Stream<String> invalidDocuments() {
        return Stream.of(null, "", "{", "null", "[]", "42", VIEW + " {}",
                VIEW.replace("\"id\":\"added\"", "\"id\":\"added\",\"id\":\"secret-sentinel\""),
                VIEW.replace("\"mode\":\"arrival\"", "\"mode\":\"secret-sentinel\""),
                VIEW.replace("\"mode\":\"arrival\"", "\"mode\":42"),
                VIEW.replace("\"mode\":\"arrival\"", "\"mode\":\"arrival\",\"unknown\":\"secret-sentinel\""),
                VIEW.replace("\"sourceId\":\"feed\"", "\"sourceId\":\"secret-sentinel\""),
                VIEW.replace("\"value\":{", "\"value\":null,\"unused\":{")
        );
    }

    @ParameterizedTest
    @MethodSource("invalidDocuments")
    void invalidInputsAreSafeDiagnosticsAndDoNotPoisonAdmission(String document) {
        try (var runtime = EmbeddedRuntime.open(EmbeddedFixtures.configuration("memory"), EmbeddedOptions.memory(2))) {
            assertThatThrownBy(() -> runtime.registerView(document))
                    .isInstanceOfSatisfying(EmbeddedConfigurationException.class, failure -> {
                        assertThat(failure.getMessage()).doesNotContain("secret-sentinel");
                        assertThat(failure.getCause()).isNull();
                        assertThat(failure.getSuppressed()).isEmpty();
                        assertThat(failure.code()).startsWith("invalid-");
                    });
            assertThat(runtime.publish(EmbeddedFixtures.publication(1, "{}" )).status()).isEqualTo("applied");
            assertThat(runtime.registerView(VIEW)).isEqualTo(ViewRegistrationResult.REGISTERED);
        }
    }

    @Test
    void semanticDiagnosticUsesEscapedViewRelativeFieldPath() {
        try (var runtime = EmbeddedRuntime.open(EmbeddedFixtures.configuration("memory"), EmbeddedOptions.memory(1))) {
            String invalid = VIEW.replace("\"value\"", "\"a/b~c\"").replace("\"feed\"", "\"missing\"");
            assertThatThrownBy(() -> runtime.registerView(invalid))
                    .isInstanceOfSatisfying(EmbeddedConfigurationException.class,
                            failure -> assertThat(failure.path()).isEqualTo("/fields/a~1b~0c"));
        }
    }
}
