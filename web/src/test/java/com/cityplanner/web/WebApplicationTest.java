package com.cityplanner.web;

import static org.assertj.core.api.Assertions.assertThat;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

/** Runs the website against a small stand-in for the Python service. report.json is a real answer from that service. */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class WebApplicationTest {
    private static final String DONE = "11111111-1111-1111-1111-111111111111";
    private static final String RUNNING = "22222222-2222-2222-2222-222222222222";
    private static final String FAILED = "33333333-3333-3333-3333-333333333333";
    private static final String BROKEN = "44444444-4444-4444-4444-444444444444";
    private static final HttpServer service = startService();
    private static final List<String> questions = new CopyOnWriteArrayList<>();
    private static final List<String> undone = new CopyOnWriteArrayList<>();

    @LocalServerPort
    int port;

    private final HttpClient browser = HttpClient.newHttpClient();

    @DynamicPropertySource
    static void address(DynamicPropertyRegistry registry) {
        registry.add("planner.agent-url", () -> "http://localhost:" + service.getAddress().getPort());
    }

    private static HttpServer startService() {
        try {
            HttpServer server = HttpServer.create(new InetSocketAddress("localhost", 0), 0);
            server.createContext("/", WebApplicationTest::answer);
            server.start();
            return server;
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
    }

    private static void answer(HttpExchange call) throws IOException {
        String path = call.getRequestURI().getPath();
        String body = new String(call.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
        int status = 200;
        String reply;
        if (path.equals("/places/resolve")) {
            reply = body.contains("Nowhere") ? "{\"matches\":[]}" : """
                    {"matches":[{"place_id":"chester-township-pa","name":"Chester Township","kind":"township","county":"Delaware County","state":"PA","zip_codes":["19013"],"has_data":true},
                    {"place_id":"chester-city-pa","name":"City of Chester","kind":"city","county":"Delaware County","state":"PA","zip_codes":["19013"],"has_data":false}]}""";
        } else if (path.equals("/reports")) {
            status = 201;
            reply = "{\"report_id\":\"" + RUNNING + "\"}";
        } else if (path.endsWith("/events")) {
            reply = "event: step\ndata: {\"step\":\"load\",\"detail\":\"Data loaded & checked\"}\n\nevent: end\ndata: {\"status\":\"done\"}\n\n";
        } else if (path.endsWith("/chat") && call.getRequestMethod().equals("POST")) {
            questions.add(body);
            reply = "event: status\ndata: {\"text\":\"Updating\"}\n\nevent: changed\ndata: {}\n\nevent: token\ndata: {\"text\":\"Not <b>yet</b>.\\n Ask later.\"}\n\nevent: end\ndata: {}\n\n";
        } else if (path.endsWith("/chat")) {
            reply = "{\"messages\":[{\"role\":\"user\",\"text\":\"An <i>old</i> question\"},{\"role\":\"assistant\",\"text\":\"An old answer\"}]}";
        } else if (call.getRequestMethod().equals("DELETE")) {
            undone.add(path);
            call.sendResponseHeaders(204, -1);
            call.close();
            return;
        } else if (path.endsWith(DONE)) {
            reply = new String(WebApplicationTest.class.getResourceAsStream("/report.json").readAllBytes(), StandardCharsets.UTF_8);
        } else if (path.endsWith(RUNNING)) {
            reply = "{\"report_id\":\"x\",\"place_id\":\"chester-township-pa\",\"status\":\"running\",\"body\":null,\"error\":null}";
        } else if (path.endsWith(FAILED)) {
            reply = "{\"report_id\":\"x\",\"place_id\":\"chester-township-pa\",\"status\":\"failed\",\"body\":null,\"error\":\"The data could not be read.\"}";
        } else {
            status = path.endsWith(BROKEN) ? 500 : 404;
            reply = "{}";
        }
        byte[] bytes = reply.getBytes(StandardCharsets.UTF_8);
        call.sendResponseHeaders(status, bytes.length);
        call.getResponseBody().write(bytes);
        call.close();
    }

    @AfterAll
    static void stop() {
        service.stop(0);
    }

    @BeforeEach
    void clear() {
        questions.clear();
    }

    private HttpResponse<String> get(String path) throws Exception {
        return browser.send(HttpRequest.newBuilder(URI.create("http://localhost:" + port + path)).build(), HttpResponse.BodyHandlers.ofString());
    }

    private HttpResponse<String> post(String path, String form) throws Exception {
        return browser.send(HttpRequest.newBuilder(URI.create("http://localhost:" + port + path)).header("Content-Type", "application/x-www-form-urlencoded")
                .POST(HttpRequest.BodyPublishers.ofString(form)).build(), HttpResponse.BodyHandlers.ofString());
    }

    @Test
    void searchListsPlacesAndOnlyOffersThoseWithData() throws Exception {
        String page = get("/search?q=chester").body();
        assertThat(page).contains("Chester Township", "City of Chester", "No data yet", "Sample data.");
        assertThat(page.split("Analyze", -1)).hasSize(2);
    }

    @Test
    void searchExplainsEmptyResultsAndEmptyInput() throws Exception {
        assertThat(get("/search?q=Nowhere").body()).contains("No match found");
        assertThat(get("/search?q=%20").body()).contains("Enter a place to search for.");
    }

    @Test
    void startingAReportOpensItsPage() throws Exception {
        var response = post("/reports", "placeId=chester-township-pa");
        assertThat(response.statusCode()).isEqualTo(302);
        assertThat(response.headers().firstValue("Location").orElseThrow()).endsWith("/reports/" + RUNNING);
        assertThat(get("/reports/" + RUNNING).body()).contains("sse-connect=\"/reports/" + RUNNING + "/progress\"", "Check every figure");
    }

    @Test
    void progressStreamCarriesStepsAndTheEnd() throws Exception {
        assertThat(get("/reports/" + RUNNING + "/progress").body()).contains("event:step-load", "Data loaded &amp; checked", "event:end");
    }

    @Test
    void failedReportOffersARestart() throws Exception {
        assertThat(get("/reports/" + FAILED).body()).contains("The data could not be read.", "Start again");
    }

    @Test
    void resultsPageShowsTheServiceFiguresAndOldMessages() throws Exception {
        var response = get("/reports/" + DONE);
        assertThat(response.statusCode()).isEqualTo(200);
        assertThat(response.body()).contains("Chester Township, 2026 to 2035", "4,046", "Demo mode", "Rebuild storm drains, Central zone",
                "An &lt;i&gt;old&lt;/i&gt; question", "An old answer");
        assertThat(response.headers().firstValue("Content-Security-Policy")).isPresent();
    }

    @Test
    void chatAsksOnceAndEscapesTheAnswer() throws Exception {
        String turn = post("/reports/" + DONE + "/chat", "question=Do+we+need+%3Cb%3Ea+school%3F").body();
        assertThat(turn).contains("Do we need &lt;b&gt;a school?");
        Matcher stream = Pattern.compile("sse-connect=\"([^\"]+)\"").matcher(turn);
        assertThat(stream.find()).isTrue();
        assertThat(get(stream.group(1)).body()).contains("event:status", "event:changed", "Not &lt;b&gt;yet&lt;/b&gt;.", "event:end");
        assertThat(get(stream.group(1)).body()).doesNotContain("event:token").contains("event:end");
        assertThat(questions).hasSize(1);
    }

    @Test
    void chatRejectsEmptyAndLongQuestions() throws Exception {
        assertThat(post("/reports/" + DONE + "/chat", "question=+").body()).contains("Type a question first.");
        assertThat(post("/reports/" + DONE + "/chat", "question=" + "a".repeat(2001)).body()).contains("under 2,000 characters");
        assertThat(questions).isEmpty();
    }

    @Test
    void changesAreListedAndCanBeUndone() throws Exception {
        assertThat(get("/reports/" + DONE).body()).contains("1 change to this plan", "Removed: Replace ambulances as they wear out", "Reason: The county pays", "$13.8 million");
        String change = "0123456789abcdef0123456789abcdef";
        assertThat(post("/reports/" + DONE + "/changes/" + change + "/undo", "").body()).contains("Top priorities");
        assertThat(undone).containsExactly("/reports/" + DONE + "/changes/" + change);
        assertThat(post("/reports/" + DONE + "/changes/other/undo", "").statusCode()).isEqualTo(404);
    }

    @Test
    void unknownReportsAndServiceErrorsHaveTheirOwnPages() throws Exception {
        assertThat(get("/reports/not-an-id").statusCode()).isEqualTo(404);
        assertThat(get("/reports/55555555-5555-5555-5555-555555555555").body()).contains("Page not found");
        var broken = get("/reports/" + BROKEN);
        assertThat(broken.statusCode()).isEqualTo(503);
        assertThat(broken.body()).contains("The analysis service is not running");
    }
}
