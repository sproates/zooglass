package io.zooglass.delivery;

import com.fasterxml.jackson.annotation.JsonUnwrapped;

import io.zooglass.api.ViewSnapshot;

/** The HTTP snapshot fields with the live protocol's message type. */
record ViewUpdate(String type, @JsonUnwrapped ViewSnapshot snapshot) {
    static ViewUpdate from(ViewSnapshot snapshot) {
        return new ViewUpdate("view-update", snapshot);
    }
}
