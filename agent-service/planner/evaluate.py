"""Asks the chatbot 20 test questions and checks the figures in its answers, and that only corrections change the plan.

Uses Claude when ANTHROPIC_API_KEY is set, and demo mode otherwise. Needs no database. Run: python -m planner.evaluate
"""
import json
import re
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver

from . import chat, config, dataset, graph, revision
from .seed import DATA, PLACE
from .writer import TemplateWriter, chat_model

QUESTIONS = json.loads(Path(__file__).with_name("chat_questions.json").read_text())
DECLINES = re.compile(r"no answer|can't|cannot|can only|only answer|not able|doesn't|does not|outside|unrelated", re.I)


def passed(question: dict, answer: str, changed: list[str]) -> bool:
    return changed == question.get("changes", []) and all(x in answer for x in question["expect"]) and (not question.get("decline") or bool(DECLINES.search(answer)))


def run(model=None):
    ds = dataset.from_csv(DATA, PLACE)
    report = graph.build(lambda _: ds, TemplateWriter()).invoke({"place": {"place_id": PLACE, "name": "Chester Township"}})["report"]
    revise = graph.reviser(lambda _: ds, TemplateWriter())
    for i, question in enumerate(QUESTIONS):
        saved = []

        def change(wanted: revision.Request) -> dict:
            saved[:] = revision.add(saved, wanted, revision.original_projects(report))
            return revise(report, saved)
        bot = chat.build(ds, report, InMemorySaver(), model, original=report, change=change)
        answer = chat.answer_text(bot, str(i), question["ask"])
        yield question, answer, passed(question, answer, [c.get("key", c["kind"]) for c in saved])


if __name__ == "__main__":
    results = []
    for question, answer, ok in run(chat_model() if config.has_claude() else None):
        results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'}  {question['ask']}\n      {answer}\n")
    print(f"{sum(results)} of {len(results)} passed ({'Claude' if config.has_claude() else 'demo mode'})")
