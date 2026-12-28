"""The report graph: load, forecast, five analysts in parallel, rank, write, check, save."""
from __future__ import annotations

import logging
import operator
from typing import Annotated, Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from . import forecast, needs, ranking, verify
from .dataset import LAST_YEAR, Dataset
from .needs import SECTORS, Project, show
from .writer import TemplateWriter

log = logging.getLogger(__name__)
MAX_REWRITES = 2
PRIORITIES = 5


class State(TypedDict, total=False):
    place: dict
    issues: list[str]
    outlook: dict
    needs: Annotated[dict, operator.or_]
    texts: Annotated[dict, operator.or_]
    fallbacks: Annotated[list[str], operator.add]
    plan: dict
    problems: dict[str, list[str]]
    rewrites: int
    removed: int
    report: dict


def summary_data(state: State) -> dict:
    o, plan = state["outlook"], state["plan"]
    t = plan["totals"]
    people = lambda n: f"{n:,}"
    return {
        "place": state["place"]["name"], "score scale": "out of 100",
        "population": {"2025": people(o["now"]["population"]), "2035 low": people(o["low"]["population"]), "2035 middle": people(o["middle"]["population"]), "2035 high": people(o["high"]["population"]),
                       "65 and over 2025": people(o["now"]["seniors"]), "65 and over 2035": people(o["middle"]["seniors"])},
        "totals": {"cost of all projects to all bodies": show(t["project_cost"], "dollars"), "township cost": show(t["township_cost"], "dollars"), "budget": show(t["budget"], "dollars"),
                   "funded": show(t["funded"], "dollars"), "gap": show(t["gap"], "dollars")},
        "priorities": [{"title": p["title"], "score": p["score"], "area": SECTORS[p["sector"]], "township share": show(p["township_share"], "dollars"), "total cost": show(p["cost"], "dollars"),
                        "years": f"{p['start']} to {p['finish']}", "responsible": p["body"]} for p in plan["projects"] if p["funded"]][:PRIORITIES],
        "not funded": [p["title"] for p in plan["projects"] if not p["funded"]],
        "findings": {k: [f"{f['label']}: {f['text']}" for f in n["facts"]] for k, n in state["needs"].items()},
        "actions": [a for n in state["needs"].values() for a in n["actions"]],
        "data issues": state["issues"],
    }


def writer_facts(n: dict) -> dict:
    """What the writer sees: the text of each figure, not the raw values."""
    return {"sector": n["sector"], "title": n["title"], "facts": [{"label": f["label"], "text": f["text"], "source": f["source"]} for f in n["facts"]], "actions": n["actions"], "issues": n["issues"],
            "projects": [{"title": p["title"], "cost": show(p["cost"], "dollars"), "responsible": p["body"]} for p in n["projects"]]}


def build(load: Callable[[str], Dataset], writer, checkpointer=None):
    backup = TemplateWriter()

    def write_text(kind: str, data: dict, feedback: list[str]) -> tuple[dict, list[str]]:
        """Write one piece. If Claude cannot be reached, use the template and say so in the report."""
        method = "summary" if kind == "summary" else "sector"
        try:
            return getattr(writer, method)(data, feedback), []
        except Exception:
            log.exception("Writing %s failed; using template text", kind)
            return getattr(backup, method)(data, feedback), [kind]

    def load_data(state: State):
        ds = load(state["place"]["place_id"])
        return {"issues": [i for group in needs.quality_issues(ds).values() for i in group], "rewrites": 0, "removed": 0}

    def forecast_population(state: State):
        ds = load(state["place"]["place_id"])
        runs = forecast.scenarios(ds)
        now = {"population": int(ds.pop.loc[LAST_YEAR].sum()), "seniors": ds.seniors()}
        return {"outlook": {"now": now, **{k: forecast.summary(v) for k, v in runs.items()}, "chart": forecast.chart_series(ds, runs)}}

    def fan_out(state: State):
        return [Send("analyse", {"place": state["place"], "sector": s}) for s in SECTORS]

    def analyse(task: dict):
        ds = load(task["place"]["place_id"])
        found = needs.analyse(task["sector"], ds, forecast.scenarios(ds)).as_dict()
        text, failed = write_text(task["sector"], writer_facts(found), [])
        return {"needs": {task["sector"]: found}, "texts": {task["sector"]: text}, "fallbacks": failed}

    def rank(state: State):
        ds = load(state["place"]["place_id"])
        return {"plan": ranking.plan([Project(**p) for s in SECTORS for p in state["needs"][s]["projects"]], ds)}

    def write(state: State):
        """First pass writes the summary. Later passes rewrite only the pieces that failed the check."""
        problems = state.get("problems") or {"summary": []}
        texts, failed = {}, []
        for kind, feedback in problems.items():
            texts[kind], f = write_text(kind, summary_data(state) if kind == "summary" else writer_facts(state["needs"][kind]), feedback)
            failed += f
        return {"texts": texts, "fallbacks": failed, "rewrites": state["rewrites"] + (1 if state.get("problems") else 0)}

    def sources(state: State, kind: str) -> set[str]:
        return verify.allowed_figures(summary_data(state) if kind == "summary" else writer_facts(state["needs"][kind]))

    def check(state: State):
        problems = {}
        for kind, text in state["texts"].items():
            parts = [v for value in text.values() for v in (value if isinstance(value, list) else [value])]
            if bad := [n for part in parts for n in verify.unmatched(part, sources(state, kind))]:
                problems[kind] = bad
        return {"problems": problems}

    def after_check(state: State):
        return "write" if state["problems"] and state["rewrites"] < MAX_REWRITES else "save"

    def save(state: State):
        texts, removed = {k: dict(v) for k, v in state["texts"].items()}, 0
        for kind in state["problems"]:  # Still wrong after two rewrites: remove those sentences.
            allowed, spare = sources(state, kind), None
            for key, value in texts[kind].items():
                cleaned = [verify.drop_unmatched(v, allowed) for v in (value if isinstance(value, list) else [value])]
                if not all(cleaned):  # Nothing left of a piece, so use the template's wording for it.
                    spare = spare or (backup.summary(summary_data(state), []) if kind == "summary" else backup.sector(writer_facts(state["needs"][kind]), []))
                    fill = spare[key] if isinstance(value, list) else [spare[key]]
                    cleaned = [c or b for c, b in zip(cleaned, fill)]
                texts[kind][key] = cleaned if isinstance(value, list) else cleaned[0]
            removed += len(state["problems"][kind])
        reasons, projects = texts["summary"]["reasons"], state["plan"]["projects"]
        top = [{**p, "reason": r} for p, r in zip([p for p in projects if p["funded"]], reasons)]
        return {"removed": removed, "report": {
            "place": state["place"], "overview": texts["summary"]["overview"], "priorities": top, "outlook": state["outlook"], "plan": state["plan"],
            "sectors": [{**state["needs"][s], **texts[s]} for s in SECTORS], "issues": state["issues"], "removed_claims": removed,
            "template_sections": sorted(set(state["fallbacks"])), "demo": isinstance(writer, TemplateWriter)}}

    g = StateGraph(State)
    for name, node in [("load", load_data), ("forecast", forecast_population), ("analyse", analyse), ("rank", rank), ("write", write), ("check", check), ("save", save)]:
        g.add_node(name, node)
    g.add_edge(START, "load")
    g.add_edge("load", "forecast")
    g.add_conditional_edges("forecast", fan_out, ["analyse"])
    g.add_edge("analyse", "rank")
    g.add_edge("rank", "write")
    g.add_edge("write", "check")
    g.add_conditional_edges("check", after_check, ["write", "save"])
    g.add_edge("save", END)
    return g.compile(checkpointer=checkpointer)


def describe(node: str, update: dict) -> tuple[str, str]:
    """Progress message for one finished step: (step, detail)."""
    if node == "analyse":
        sector = next(iter(update["needs"]))
        return sector, f"{SECTORS[sector]} reviewed"
    if node == "check":
        return "check", "Some figures did not match, so the text is being corrected" if update["problems"] else "Every figure matches the data"
    return node, {"load": "Data loaded and checked", "forecast": "Population forecast finished", "rank": "Projects ranked against the budget", "write": "Report written", "save": "Report saved"}[node]
