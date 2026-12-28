package com.cityplanner.web;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.stream.IntStream;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import tools.jackson.databind.json.JsonMapper;

/** Search, progress and results pages. */
@Controller
class PageController {
    static final Map<String, String> STEPS = new LinkedHashMap<>();

    static {
        STEPS.put("load", "Load and check the data");
        STEPS.put("forecast", "Forecast the population");
        STEPS.put("schools", "Review schools");
        STEPS.put("water", "Review water and sewer");
        STEPS.put("roads", "Review roads");
        STEPS.put("safety", "Review safety and health");
        STEPS.put("housing", "Review housing and land");
        STEPS.put("rank", "Rank projects against the budget");
        STEPS.put("write", "Write the report");
        STEPS.put("check", "Check every figure");
        STEPS.put("save", "Save the report");
    }

    private final AgentClient agent;
    private final JsonMapper json;

    PageController(AgentClient agent, JsonMapper json) {
        this.agent = agent;
        this.json = json;
    }

    @GetMapping("/")
    String home() {
        return "home";
    }

    @GetMapping("/search")
    String search(@RequestParam(defaultValue = "") String q, Model page) {
        String query = q.strip();
        page.addAttribute("q", query);
        if (query.isEmpty() || query.length() > 200) {
            page.addAttribute("problem", query.isEmpty() ? "Enter a place to search for." : "That search is too long.");
        } else {
            page.addAttribute("matches", agent.resolve(query).matches());
        }
        return "home";
    }

    @PostMapping("/reports")
    String start(@RequestParam String placeId) {
        return "redirect:/reports/" + agent.createReport(placeId).reportId();
    }

    @GetMapping("/reports/{id}")
    String report(@PathVariable String id, Model page) {
        var report = agent.report(Ids.check(id));
        page.addAttribute("id", id);
        if (!report.status().equals("done")) {
            page.addAttribute("steps", STEPS);
            page.addAttribute("error", report.error());
            page.addAttribute("placeId", report.placeId());
            return "progress";
        }
        var projects = report.body().plan().projects();
        page.addAttribute("r", report.body());
        page.addAttribute("funded", projects.stream().filter(p -> p.funded()).toList());
        page.addAttribute("unfunded", projects.stream().filter(p -> !p.funded()).toList());
        page.addAttribute("years", IntStream.rangeClosed(2026, 2035).boxed().toList());
        page.addAttribute("chart", json.writeValueAsString(report.body().outlook().chart()));
        page.addAttribute("messages", agent.chatHistory(id).messages());
        page.addAttribute("suggestions", List.of("What should we do first?", "What if 200 homes are built by 2030?", "Do we need a new school?"));
        return "report";
    }

    /** Undoes one change and returns the new results page, from which the browser takes the parts that changed. */
    @PostMapping("/reports/{id}/changes/{change}/undo")
    String undo(@PathVariable String id, @PathVariable String change, Model page) {
        if (!change.matches("[0-9a-f]{32}")) {
            throw new AgentClient.NotFound();
        }
        agent.undoChange(Ids.check(id), change);
        return report(id, page);
    }

    @ExceptionHandler(AgentClient.NotFound.class)
    @ResponseStatus(HttpStatus.NOT_FOUND)
    String notFound(Model page) {
        page.addAttribute("title", "Page not found");
        page.addAttribute("message", "This report or place does not exist. Start a new search instead.");
        return "problem";
    }

    @ExceptionHandler(AgentClient.Unavailable.class)
    @ResponseStatus(HttpStatus.SERVICE_UNAVAILABLE)
    String unavailable(Model page) {
        page.addAttribute("title", "The analysis service is not running");
        page.addAttribute("message", "Start the Python service, then reload this page.");
        return "problem";
    }
}
