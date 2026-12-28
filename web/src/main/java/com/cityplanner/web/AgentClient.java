package com.cityplanner.web;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.Iterator;
import java.util.Map;
import java.util.function.BiPredicate;
import java.util.stream.Stream;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Calls the Python service. This is the only class that knows where it is. */
@Component
class AgentClient {
    private final HttpClient http = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).connectTimeout(Duration.ofSeconds(5)).build();
    private final JsonMapper json;
    private final String baseUrl;

    AgentClient(JsonMapper json, @Value("${planner.agent-url}") String baseUrl) {
        this.json = json;
        this.baseUrl = baseUrl;
    }

    Model.Matches resolve(String query) {
        return call(post("/places/resolve", Map.of("query", query)), Model.Matches.class);
    }

    Model.Created createReport(String placeId) {
        return call(post("/reports", Map.of("place_id", placeId)), Model.Created.class);
    }

    Model.Report report(String id) {
        return call(request("/reports/" + id), Model.Report.class);
    }

    Model.History chatHistory(String id) {
        return call(request("/reports/" + id + "/chat"), Model.History.class);
    }

    void undoChange(String id, String changeId) {
        // Claude may rewrite parts of the report, so this can take much longer than other calls.
        check(send(request("/reports/" + id + "/changes/" + changeId).DELETE().timeout(Duration.ofMinutes(5)), HttpResponse.BodyHandlers.discarding()).statusCode());
    }

    void followReport(String id, BiPredicate<String, JsonNode> onEvent) {
        stream(request("/reports/" + id + "/events"), onEvent);
    }

    void ask(String id, String question, BiPredicate<String, JsonNode> onEvent) {
        stream(post("/reports/" + id + "/chat", Map.of("question", question)), onEvent);
    }

    private HttpRequest.Builder request(String path) {
        return HttpRequest.newBuilder(URI.create(baseUrl + path));
    }

    private HttpRequest.Builder post(String path, Object body) {
        return request(path).header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofString(json.writeValueAsString(body)));
    }

    private <T> T call(HttpRequest.Builder request, Class<T> type) {
        HttpResponse<String> response = send(request.timeout(Duration.ofSeconds(30)), HttpResponse.BodyHandlers.ofString());
        check(response.statusCode());
        return json.readValue(response.body(), type);
    }

    /** Reads events until the stream ends or the handler returns false. Closing the stream tells the service to stop. */
    private void stream(HttpRequest.Builder request, BiPredicate<String, JsonNode> onEvent) {
        HttpResponse<Stream<String>> response = send(request, HttpResponse.BodyHandlers.ofLines());
        try (Stream<String> lines = response.body()) {
            check(response.statusCode());
            String event = "";
            for (Iterator<String> it = lines.iterator(); it.hasNext(); ) {
                String line = it.next();
                if (line.startsWith("event: ")) {
                    event = line.substring(7);
                } else if (line.startsWith("data: ") && !onEvent.test(event, json.readTree(line.substring(6)))) {
                    return;
                }
            }
        }
    }

    private <T> HttpResponse<T> send(HttpRequest.Builder request, HttpResponse.BodyHandler<T> handler) {
        try {
            return http.send(request.build(), handler);
        } catch (IOException e) {
            throw new Unavailable(e);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new Unavailable(e);
        }
    }

    private static void check(int status) {
        if (status == 404 || status == 422) {
            throw new NotFound();
        }
        if (status >= 400) {
            throw new Unavailable(new IOException("The agent service answered " + status));
        }
    }

    static class NotFound extends RuntimeException {}

    static class Unavailable extends RuntimeException {
        Unavailable(Throwable cause) {
            super(cause);
        }
    }
}
