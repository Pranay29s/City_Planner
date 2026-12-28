package com.cityplanner.web;

import java.util.UUID;

/** Report ids go into the service's URLs, so only real UUIDs are accepted. */
final class Ids {
    private Ids() {}

    static String check(String id) {
        try {
            if (UUID.fromString(id).toString().equals(id)) {
                return id;
            }
        } catch (IllegalArgumentException e) {
            // Falls through to the same answer as an unknown id.
        }
        throw new AgentClient.NotFound();
    }
}
