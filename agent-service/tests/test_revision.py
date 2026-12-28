import json

import pytest

from planner import graph, revision
from planner.revision import ChangeError, Request
from planner.writer import TemplateWriter

AMBULANCES = "Replace ambulances as they wear out"


@pytest.fixture(scope="module")
def report(ds):
    return graph.build(lambda _: ds, TemplateWriter()).invoke({"place": {"place_id": "chester-township-pa", "name": "Chester Township"}})["report"]


@pytest.fixture(scope="module")
def projects(report):
    return revision.original_projects(report)


@pytest.fixture(scope="module")
def revise(ds):
    return graph.reviser(lambda _: ds, TemplateWriter())


def test_removed_project_leaves_every_part_of_the_report(report, projects, revise):
    changes = revision.add([], Request(kind="remove", projects=[AMBULANCES], reason="The county pays"), projects)
    new = revise(report, changes)
    before, after = report["plan"]["totals"], new["plan"]["totals"]
    assert after["township_cost"] == before["township_cost"] - 520_000 and after["funded"] + after["gap"] == pytest.approx(after["township_cost"])
    assert "$13.8 million" in new["overview"] and len(new["priorities"]) == 5
    assert AMBULANCES not in json.dumps({k: v for k, v in new.items() if k != "changes"})
    assert not any("ambulance" in a for s in new["sectors"] for a in s["actions"])
    assert new["changes"][0]["reason"] == "The county pays" and new["original_totals"] == before


def test_other_scores_stay_the_same(report, projects, revise):
    new = revise(report, revision.add([], Request(kind="remove", projects=[AMBULANCES]), projects))
    scores = {p["key"]: p["score"] for p in report["plan"]["projects"]}
    assert all(p["score"] == scores[p["key"]] for p in new["plan"]["projects"])


def test_undoing_every_change_gives_the_original_back(report, projects, revise):
    changes = revision.add([], Request(kind="remove", projects=[AMBULANCES]), projects)
    assert revise(report, revision.add(changes, Request(kind="restore", projects=[AMBULANCES]), projects)) == report


def test_edit_and_budget(ds, projects):
    changes = revision.add([], Request(kind="edit", projects=["Replace the fire engine"], total_cost=390_000, earliest_year=2030), projects)
    changes = revision.add(changes, Request(kind="budget", yearly_budget=2_000_000), projects)
    changes = revision.add(changes, Request(kind="budget", yearly_budget=1_000_000), projects)
    _, plan = revision.apply(changes, projects, ds)
    engine = next(p for p in plan["projects"] if p["key"] == "fire-engine")
    assert engine["cost"] == 390_000 and engine["township_share"] == 390_000 and engine["start"] >= 2030
    assert plan["totals"]["budget"] == 10_000_000 and len(changes) == 2


def test_plan_without_projects(report, projects, revise):
    new = revise(report, revision.add([], Request(kind="remove", projects=[p["title"] for p in projects]), projects))
    assert new["priorities"] == [] and new["plan"]["totals"]["township_cost"] == 0


@pytest.mark.parametrize("request_", [
    Request(kind="remove", projects=["Ambulances"]), Request(kind="remove"), Request(kind="restore", projects=[AMBULANCES]), Request(kind="edit", projects=[AMBULANCES]),
    Request(kind="edit", projects=[AMBULANCES], township_share=900_000_000), Request(kind="edit", projects=[AMBULANCES], earliest_year=2050), Request(kind="budget"), Request(kind="budget", yearly_budget=-1)])
def test_bad_changes_are_refused(projects, request_):
    with pytest.raises(ChangeError):
        revision.add([], request_, projects)


def test_failed_check_after_a_change_is_rewritten(ds, report, projects):
    class Wrong(TemplateWriter):
        calls = 0

        def summary(self, data, feedback):
            self.calls += 1
            text = super().summary(data, feedback)
            return {**text, "overview": text["overview"] + " Costs fall by 77%."} if self.calls == 1 else text
    writer = Wrong()
    new = graph.reviser(lambda _: ds, writer)(report, revision.add([], Request(kind="remove", projects=[AMBULANCES]), projects))
    assert writer.calls == 2 and "77%" not in new["overview"]
