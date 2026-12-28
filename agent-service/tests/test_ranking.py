import pytest

from planner.needs import Project
from planner.ranking import plan as make_plan


def project(key, cost, safety, **kw):
    return Project(key, key, "roads", cost, cost, "Chester Township", safety, .5, 1000, **kw)


def test_budget_is_never_overspent(plan):
    assert all(0 <= y["used"] <= y["available"] for y in plan["budget"])
    t = plan["totals"]
    assert sum(y["used"] for y in plan["budget"]) == pytest.approx(t["funded"])
    assert t["funded"] + t["gap"] == pytest.approx(t["township_cost"])


def test_safer_project_goes_first(ds):
    rows = {r["key"]: r for r in make_plan([project("a", 400_000, .2), project("b", 400_000, .9)], ds)["projects"]}
    assert rows["b"]["rank"] == 1 and rows["b"]["start"] == 2026 and rows["b"]["finish"] <= rows["a"]["start"] + 0


def test_dependent_project_waits_even_with_a_higher_score(ds):
    rows = {r["key"]: r for r in make_plan([project("road", 100_000, 1, depends_on="drain"), project("drain", 600_000, .1)], ds)["projects"]}
    assert rows["road"]["start"] > rows["drain"]["finish"]


def test_dependent_project_is_not_funded_alone(ds):
    rows = {r["key"]: r for r in make_plan([project("road", 100_000, 1, depends_on="drain"), project("drain", 60_000_000, .1)], ds)["projects"]}
    assert not rows["road"]["funded"] and "Waits" in rows["road"]["note"]


def test_agent_conclusions_match_the_planted_patterns(analyses, plan):
    rows = {p["key"]: p for p in plan["projects"]}
    assert not analyses["schools"].projects and "Do not plan a new school" in analyses["schools"].actions[0]
    assert "2021" in analyses["safety"].issues[0]
    assert analyses["roads"].confidence == "low" and "2022" in analyses["roads"].issues[0]
    assert rows["drains-central"]["funded"] and rows["roads-central"]["depends_on"] == "drains-central"
    assert any(k.startswith("water-mains") and r["funded"] for k, r in rows.items())
    assert "senior-places" in rows and "home-repairs" in rows
