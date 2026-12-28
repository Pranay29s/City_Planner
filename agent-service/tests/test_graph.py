import pytest

from planner import graph
from planner.writer import TemplateWriter

PLACE = {"place_id": "chester-township-pa", "name": "Chester Township"}


class Writer(TemplateWriter):
    """Adds an invented figure to the summary for the first `bad` attempts."""

    def __init__(self, bad=0, broken=False):
        self.bad, self.broken, self.feedback = bad, broken, []

    def summary(self, data, feedback):
        if self.broken:
            raise RuntimeError("service unavailable")
        self.feedback.append(feedback)
        text = super().summary(data, feedback)
        if len(self.feedback) <= self.bad:
            text["overview"] += " Crime will fall by 77%."
        return text


def run(ds, writer):
    return graph.build(lambda _: ds, writer).invoke({"place": PLACE})


def test_report_has_every_part_and_no_wrong_figures(ds):
    state = run(ds, TemplateWriter())
    assert state["problems"] == {} and state["rewrites"] == 0
    assert len(state["report"]["sectors"]) == 5 and len(state["report"]["priorities"]) == 5


def test_wrong_figure_is_sent_back_for_a_rewrite(ds):
    writer = Writer(bad=1)
    state = run(ds, writer)
    assert writer.feedback == [[], ["77 %"]]
    assert state["removed"] == 0 and "77%" not in state["report"]["overview"]


def test_wrong_sentence_is_removed_after_two_rewrites(ds):
    writer = Writer(bad=99)
    report = run(ds, writer)["report"]
    assert len(writer.feedback) == 3
    assert report["removed_claims"] == 1 and "77%" not in report["overview"] and "4,046" in report["overview"]


def test_writer_failure_uses_template_and_says_so(ds):
    report = run(ds, Writer(broken=True))["report"]
    assert report["template_sections"] == ["summary"] and report["overview"]


@pytest.mark.parametrize("node", ["load", "forecast", "rank", "write", "save"])
def test_every_step_has_a_progress_message(node):
    assert graph.describe(node, {})[1]
