package com.cityplanner.web;

import java.io.IOException;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Consumer;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;
import org.springframework.web.util.HtmlUtils;

/** Passes live progress and chat answers from the Python service to the page as small pieces of HTML. */
@Controller
class LiveController {
    private static final Logger log = LoggerFactory.getLogger(LiveController.class);
    private static final int MAX_WAITING = 1000;

    private final AgentClient agent;
    /** Questions that were sent but whose answer stream has not been opened yet. */
    private final Map<String, String> waiting = new ConcurrentHashMap<>();

    LiveController(AgentClient agent) {
        this.agent = agent;
    }

    @GetMapping(path = "/reports/{id}/progress", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    SseEmitter progress(@PathVariable String id) {
        Ids.check(id);
        return stream(emitter -> agent.followReport(id, (event, data) -> event.equals("step")
                ? send(emitter, "step-" + data.path("step").asString(), HtmlUtils.htmlEscape(data.path("detail").asString()))
                : send(emitter, "end", "")));
    }

    /** Shows the question at once, with an empty answer that opens its own stream. */
    @PostMapping("/reports/{id}/chat")
    String ask(@PathVariable String id, @RequestParam String question, Model page) {
        Ids.check(id);
        String text = question.strip();
        if (text.isEmpty() || text.length() > 2000) {
            page.addAttribute("reply", text.isEmpty() ? "Type a question first." : "Please keep questions under 2,000 characters.");
            return "chat :: notice";
        }
        if (waiting.size() >= MAX_WAITING) {
            waiting.clear();
        }
        String turn = UUID.randomUUID().toString();
        waiting.put(turn, text);
        page.addAttribute("id", id);
        page.addAttribute("turn", turn);
        page.addAttribute("question", text);
        return "chat :: turn";
    }

    @GetMapping(path = "/reports/{id}/chat/{turn}", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    SseEmitter answer(@PathVariable String id, @PathVariable String turn) {
        Ids.check(id);
        String question = waiting.remove(turn);
        return stream(emitter -> {
            if (question == null) { // The browser reconnected. Never ask the same question twice.
                send(emitter, "end", "");
                return;
            }
            try {
                agent.ask(id, question, (event, data) -> switch (event) {
                    case "end" -> true;
                    case "status" -> send(emitter, "status", HtmlUtils.htmlEscape(data.path("text").asString()));
                    case "changed" -> send(emitter, "status", "") && send(emitter, "changed", "");
                    default -> send(emitter, "token", piece(data.path("text").asString()));
                });
            } catch (AgentClient.Unavailable | AgentClient.NotFound e) {
                send(emitter, "token", piece("The chatbot is not available right now. Please try again."));
            }
            send(emitter, "status", "");
            send(emitter, "end", "");
        });
    }

    private static String piece(String text) {
        return "<span>" + HtmlUtils.htmlEscape(text) + "</span>";
    }

    private static SseEmitter stream(Consumer<SseEmitter> work) {
        SseEmitter emitter = new SseEmitter();
        Thread.startVirtualThread(() -> {
            try {
                work.accept(emitter);
                emitter.complete();
            } catch (RuntimeException e) {
                log.warn("Live stream stopped: {}", e.toString());
                emitter.complete();
            }
        });
        return emitter;
    }

    /** Returns false once the browser has gone away. */
    private static boolean send(SseEmitter emitter, String event, String html) {
        try {
            emitter.send(SseEmitter.event().name(event).data(html, MediaType.TEXT_HTML));
            return true;
        } catch (IOException | IllegalStateException e) {
            return false;
        }
    }

    @ExceptionHandler(AgentClient.NotFound.class)
    @ResponseStatus(HttpStatus.NOT_FOUND)
    void notFound() {}
}
