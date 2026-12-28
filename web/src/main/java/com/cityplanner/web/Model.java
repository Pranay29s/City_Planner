package com.cityplanner.web;

import java.util.List;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.annotation.JsonNaming;

/** The JSON returned by the Python service. The website shows these values and never calculates its own. */
final class Model {
    private Model() {}

    @JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
    public record Place(String placeId, String name, String kind, String county, String state, boolean hasData) {}

    public record Matches(List<Place> matches) {}

    @JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
    public record Created(String reportId) {}

    @JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
    public record Report(String reportId, String placeId, String status, Body body, String error) {}

    @JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
    public record Body(Place place, String overview, List<Project> priorities, Outlook outlook, Plan plan, List<Sector> sectors,
                       List<String> issues, int removedClaims, List<String> templateSections, boolean demo, List<Change> changes, Totals originalTotals) {}

    /** Something the person changed in the plan through the chat. */
    public record Change(String id, String text, String reason) {}

    @JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
    public record Project(int rank, String title, String sector, double score, double cost, double townshipShare, String body,
                          boolean funded, Integer start, Integer finish, String note, String reason) {}

    @JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
    public record People(int population, int seniors, Integer schoolAge) {}

    public record Outlook(People now, People low, People middle, People high, Chart chart) {}

    @JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
    public record Chart(List<Integer> historyYears, List<Integer> history, List<Integer> historySeniors, List<Integer> forecastYears,
                        List<Integer> low, List<Integer> middle, List<Integer> high, List<Integer> middleSeniors) {}

    public record Plan(List<Project> projects, List<BudgetYear> budget, Totals totals) {}

    public record BudgetYear(int year, double available, double used) {}

    @JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
    public record Totals(double projectCost, double townshipCost, double funded, double gap, double budget) {}

    public record Sector(String sector, String title, String headline, String explanation, List<Fact> facts, List<String> actions,
                         List<String> issues, String confidence) {}

    public record Fact(String label, String text, String source) {}

    public record Message(String role, String text) {}

    public record History(List<Message> messages) {}
}
