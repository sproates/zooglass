package io.zooglass.delivery;

import io.zooglass.runtime.RuntimeConfiguration.OutputExecution;
import tools.jackson.databind.JsonNode;

import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.math.BigDecimal;
import java.math.BigInteger;
import java.util.ArrayDeque;
import java.util.Collections;
import java.util.Iterator;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Bounds owned wire DTOs only. Session, grants and worker references never enter this walk. */
final class OutputCapture {
    static final class Limit extends RuntimeException {}

    private static final ClassValue<List<Method>> components = new ClassValue<>() {
        protected List<Method> computeValue(Class<?> type) {
            if (!type.isRecord() || !type.getPackageName().startsWith("io.zooglass.")) throw new Limit();
            return java.util.Arrays.stream(type.getRecordComponents()).map(component -> {
                Method accessor = component.getAccessor();
                if (!accessor.trySetAccessible()) throw new Limit();
                return accessor;
            }).toList();
        }
    };

    private final Set<Object> seen = Collections.newSetFromMap(new IdentityHashMap<>());
    private int remainingNodes;
    private int remainingText;
    private int remainingBits = 16_384;

    private OutputCapture(OutputExecution settings) {
        remainingNodes = settings.maxSnapshotNodes();
        remainingText = settings.maxSnapshotUtf16Units();
    }

    static void check(Object value, OutputExecution settings) {
        new OutputCapture(settings).walk(value);
    }

    /** Iterate children lazily. A wide object cannot allocate a second list of all its fields,
     * and a deep but admissible graph does not consume one Java call frame per node. */
    private void walk(Object root) {
        var levels = new ArrayDeque<Iterator<?>>();
        inspect(root, levels);
        while (!levels.isEmpty()) {
            Iterator<?> children = levels.getFirst();
            if (children.hasNext()) {
                if (--remainingNodes < 0) throw new Limit();
                inspect(children.next(), levels);
            } else {
                levels.removeFirst();
            }
        }
    }

    private void inspect(Object value, ArrayDeque<Iterator<?>> levels) {
        if (value == null || !seen.add(value)) return;
        if (--remainingNodes < 0) throw new Limit();
        switch (value) {
            case JsonNode node -> {
                if (node.isObject()) levels.push(fields(node.properties().iterator()));
                else if (node.isArray()) levels.push(node.iterator());
                else if (node.isTextual()) levels.push(Collections.singleton(node.stringValue()).iterator());
                else if (node.isNumber()) number(node.numberValue());
                else if (!node.isNull() && !node.isBoolean()) throw new Limit();
            }
            case String string -> {
                remainingText -= string.length();
                if (remainingText < 0) throw new Limit();
            }
            case Map<?, ?> map -> levels.push(fields(map.entrySet().iterator()));
            case List<?> list -> levels.push(list.iterator());
            case Boolean ignored -> {}
            case Number number -> number(number);
            default -> levels.push(components.get(value.getClass()).stream().map(component -> {
                try {
                    return component.invoke(value);
                } catch (IllegalAccessException | InvocationTargetException failure) {
                    throw new IllegalStateException("Cannot inspect output representation", failure);
                }
            }).iterator());
        }
    }

    /** A map entry retains both a key and a value; charge both edges even when either is shared. */
    private static Iterator<Object> fields(Iterator<? extends Map.Entry<?, ?>> entries) {
        return new Iterator<>() {
            private Map.Entry<?, ?> current;
            public boolean hasNext() { return current != null || entries.hasNext(); }
            public Object next() {
                if (current == null) {
                    current = entries.next();
                    return current.getKey();
                }
                Object value = current.getValue();
                current = null;
                return value;
            }
        };
    }

    private void number(Number value) {
        int bits;
        if (value instanceof BigDecimal decimal) {
            if (Math.abs((long) decimal.scale()) > 1024 || decimal.unscaledValue().bitLength() > 3402
                    || decimal.precision() > 1024) throw new Limit();
            bits = decimal.unscaledValue().bitLength() + 1;
        } else if (value instanceof BigInteger integer) {
            if (integer.bitLength() > 4096) throw new Limit();
            bits = integer.abs().bitLength();
            if (bits > 4096) throw new Limit();
        } else if (value instanceof Float || value instanceof Double) {
            if (!Double.isFinite(value.doubleValue())) throw new Limit();
            bits = value instanceof Float ? 32 : 64;
        } else {
            long number = value.longValue();
            bits = 64 - Long.numberOfLeadingZeros(Math.abs(number));
        }
        remainingBits -= bits;
        if (remainingBits < 0) throw new Limit();
    }
}
