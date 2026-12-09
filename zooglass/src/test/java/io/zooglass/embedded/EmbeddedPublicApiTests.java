package io.zooglass.embedded;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.lang.reflect.GenericArrayType;
import java.lang.reflect.Modifier;
import java.lang.reflect.ParameterizedType;
import java.lang.reflect.Type;
import java.lang.reflect.TypeVariable;
import java.lang.reflect.WildcardType;
import java.util.ArrayList;
import java.util.List;
import org.junit.jupiter.api.Test;

class EmbeddedPublicApiTests {
    @Test
    void receiptValuesDetachCollectionsAndPreserveNullableHistoricalEvidenceAndStatusLevels() {
        var changed = new ArrayList<>(List.of("good"));
        var fields = new ArrayList<>(List.of(
                new PublicationReceipt.Field("good", "accepted", null, true),
                new PublicationReceipt.Field("other", "rejected", "unavailable", false)));
        var target = new PublicationReceipt.Target("view", "item", "accepted", null, changed, fields);
        var targets = new ArrayList<>(List.of(target));
        var views = new ArrayList<>(List.of("view"));
        var receipt = new PublicationReceipt("committed", "sqlite", null, null, null, views, targets);
        changed.clear(); fields.clear(); targets.clear(); views.clear();
        assertThat(receipt.changedViews()).containsExactly("view");
        assertThat(receipt.targets()).containsExactly(target);
        assertThat(target.changedFields()).containsExactly("good");
        assertThat(target.status()).isEqualTo("accepted");
        assertThat(target.fields()).extracting(PublicationReceipt.Field::status).containsExactly("accepted", "rejected");
        assertThatThrownBy(() -> receipt.changedViews().clear()).isInstanceOf(UnsupportedOperationException.class);
        assertThatThrownBy(() -> receipt.targets().clear()).isInstanceOf(UnsupportedOperationException.class);
        assertThatThrownBy(() -> target.fields().clear()).isInstanceOf(UnsupportedOperationException.class);
        assertThatThrownBy(() -> target.changedFields().clear()).isInstanceOf(UnsupportedOperationException.class);

        var historical = new PublicationReceipt("duplicate", "alreadyCommitted", null, null, null, List.of(), null);
        var missingFields = new PublicationReceipt.Target("view", null, "rejected", "unknownEntityMapping", List.of(), null);
        assertThat(historical.targets()).isNull();
        assertThat(missingFields.fields()).isNull();
        assertThat(missingFields.entityId()).isNull();
        assertThat(new PublicationReceipt("rejected", "invalidEnvelope", null, null, null, List.of(), List.of()).targets()).isEmpty();
    }

    @Test
    void allDeclaredPublicSignaturesExposeOnlyJdkAndEmbeddedValuesIncludingGenericArguments() {
        for (Class<?> api : List.of(EmbeddedRuntime.class, EmbeddedOptions.class, EmbeddedOptions.Storage.class,
                ViewRegistrationResult.class, EmbeddedSnapshot.class, PublicationReceipt.class, PublicationReceipt.Stream.class,
                PublicationReceipt.Target.class, PublicationReceipt.Field.class, EmbeddedConfigurationException.class,
                RuntimeUnavailableException.class, RuntimeCloseException.class, RuntimeClosedException.class,
                SnapshotProjectionException.class, EmbeddedSubscription.class, SubscriptionClosedException.class,
                SubscriptionClosedException.Reason.class)) {
            admitted(api.getGenericSuperclass());
            for (Type contract : api.getGenericInterfaces()) admitted(contract);
            for (var method : api.getDeclaredMethods()) {
                if (!Modifier.isPublic(method.getModifiers())) continue;
                admitted(method.getGenericReturnType());
                for (Type argument : method.getGenericParameterTypes()) admitted(argument);
                for (Type failure : method.getGenericExceptionTypes()) admitted(failure);
            }
            for (var constructor : api.getDeclaredConstructors()) {
                if (!Modifier.isPublic(constructor.getModifiers())) continue;
                for (Type argument : constructor.getGenericParameterTypes()) admitted(argument);
                for (Type failure : constructor.getGenericExceptionTypes()) admitted(failure);
            }
            for (var field : api.getDeclaredFields()) {
                if (Modifier.isPublic(field.getModifiers())) admitted(field.getGenericType());
            }
        }
    }

    private static void admitted(Type type) {
        if (type == null) return;
        if (type instanceof Class<?> concrete) {
            if (concrete.isArray()) { admitted(concrete.getComponentType()); return; }
            assertThat(concrete.isPrimitive() || concrete.getName().startsWith("java.")
                    || concrete.getPackageName().equals("io.zooglass.embedded"))
                    .as("Public signature type %s", concrete.getTypeName()).isTrue();
        } else if (type instanceof ParameterizedType parameterized) {
            admitted(parameterized.getRawType());
            admitted(parameterized.getOwnerType());
            for (Type argument : parameterized.getActualTypeArguments()) admitted(argument);
        } else if (type instanceof GenericArrayType array) {
            admitted(array.getGenericComponentType());
        } else if (type instanceof WildcardType wildcard) {
            for (Type bound : wildcard.getLowerBounds()) admitted(bound);
            for (Type bound : wildcard.getUpperBounds()) admitted(bound);
        } else if (type instanceof TypeVariable<?> variable) {
            for (Type bound : variable.getBounds()) admitted(bound);
        } else {
            throw new AssertionError("Uninspected public signature " + type);
        }
    }
}
