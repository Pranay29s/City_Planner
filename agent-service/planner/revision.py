"""Changes that a person makes to a finished plan through the chat.

The original report is never edited. The changes are kept as a list and applied to the original each time, so any one of them can be undone.
"""
from __future__ import annotations

import uuid
from dataclasses import replace
from typing import Literal

from pydantic import BaseModel, Field

from . import ranking
from .dataset import END_YEAR, LAST_YEAR, Dataset
from .needs import ACTION_PROJECTS, Project, show

MOST = 1_000_000_000


class ChangeError(ValueError):
    """The change makes no sense for this plan. The message says why."""


class Request(BaseModel):
    kind: Literal["remove", "restore", "edit", "budget"] = Field(description="remove: take projects out of the plan. restore: put removed projects back. edit: correct the cost, township share or earliest year of projects. budget: correct the yearly capital budget.")
    projects: list[str] = Field(default=[], description="Exact titles from the report. List every project the change applies to. Leave empty for budget.")
    reason: str = Field(default="", max_length=300, description="Why, in the person's own words, kept short")
    total_cost: float | None = Field(default=None, description="edit only: the full cost of the project in dollars")
    township_share: float | None = Field(default=None, description="edit only: the part of the cost the township pays, in dollars")
    earliest_year: int | None = Field(default=None, description=f"edit only: the first year work can start, {LAST_YEAR + 1} to {END_YEAR}")
    yearly_budget: float | None = Field(default=None, description="budget only: capital budget in dollars for each year of the plan")


def original_projects(report: dict) -> list[dict]:
    return [p for s in report["sectors"] for p in s["projects"]]


def add(changes: list[dict], request: Request, projects: list[dict]) -> list[dict]:
    """Return the list of changes with this request added, or raise ChangeError."""
    if request.kind == "budget":
        amount = request.yearly_budget
        if amount is None or not 0 <= amount <= MOST:
            raise ChangeError("Give the yearly budget in dollars, from 0 to 1 billion.")
        text = f"Set the capital budget to {show(amount, 'dollars')} a year"
        return [c for c in changes if c["kind"] != "budget"] + [record("budget", text, request.reason, yearly_budget=amount)]

    by_title = {p["title"].lower(): p for p in projects}
    unknown = [t for t in request.projects if t.lower() not in by_title]
    if unknown or not request.projects:
        raise ChangeError(f"No project has the title {'; '.join(unknown) or '(none given)'}. Nothing was changed. Titles: " + "; ".join(p["title"] for p in projects))
    chosen = list({p["key"]: p for p in (by_title[t.lower()] for t in request.projects)}.values())
    removed = {c["key"] for c in changes if c["kind"] == "remove"}

    if request.kind == "restore":
        if missing := [p["title"] for p in chosen if p["key"] not in removed]:
            raise ChangeError(f"Not removed, so there is nothing to restore: {'; '.join(missing)}. Nothing was changed.")
        keys = {p["key"] for p in chosen}
        return [c for c in changes if not (c["kind"] == "remove" and c["key"] in keys)]
    if gone := [p["title"] for p in chosen if p["key"] in removed]:
        raise ChangeError(f"Already removed from the plan: {'; '.join(gone)}. Nothing was changed.")
    if request.kind == "remove":
        return changes + [record("remove", f"Removed: {p['title']}", request.reason, key=p["key"], sector=p["sector"]) for p in chosen]

    cost, share, year = request.total_cost, request.township_share, request.earliest_year
    if cost is None and share is None and year is None:
        raise ChangeError("Give a new cost, township share or earliest year.")
    if any(v is not None and not 0 <= v <= MOST for v in (cost, share)) or (year is not None and not LAST_YEAR < year <= END_YEAR):
        raise ChangeError(f"Costs must be from 0 to 1 billion dollars, and years from {LAST_YEAR + 1} to {END_YEAR}.")
    current = {p.key: p for p in edited(changes, projects)}
    if share is not None and any(share > (current[p["key"]].cost if cost is None else cost) for p in chosen):
        raise ChangeError("The township share cannot be more than the full cost.")
    parts = [f"{name} {show(v, 'dollars')}" for name, v in [("full cost", cost), ("township share", share)] if v is not None]
    if year is not None:
        parts.append(f"starts in {year} or later")
    return changes + [record("edit", f"Changed: {p['title']} ({', '.join(parts)})", request.reason, key=p["key"], sector=p["sector"], cost=cost, township_share=share, earliest=year) for p in chosen]


def record(kind: str, text: str, reason: str, **values) -> dict:
    return {"id": uuid.uuid4().hex, "kind": kind, "text": text, "reason": reason.strip(), **values}


def edited(changes: list[dict], projects: list[dict]) -> list[Project]:
    """Every project, including removed ones, with the corrected costs and years."""
    found = {p["key"]: Project(**p) for p in projects}
    for c in changes:
        if c["kind"] != "edit":
            continue
        p = found[c["key"]]
        cost = p.cost if c["cost"] is None else c["cost"]
        # A new full cost keeps the township's part of it the same, unless the share was given too.
        share = c["township_share"] if c["township_share"] is not None else round(cost * p.township_share / p.cost, -3) if p.cost else 0.
        found[c["key"]] = replace(p, cost=cost, township_share=share, earliest=c["earliest"] or p.earliest)
    return list(found.values())


def apply(changes: list[dict], projects: list[dict], ds: Dataset) -> tuple[list[Project], dict]:
    """Return the projects that remain, and the plan recalculated for them."""
    everything = edited(changes, projects)
    removed = {c["key"] for c in changes if c["kind"] == "remove"}
    kept = [p for p in everything if p.key not in removed]
    budget = next((c["yearly_budget"] for c in changes if c["kind"] == "budget"), None)
    return kept, ranking.plan(kept, ds, everything, budget)


def remaining_actions(actions: list[str], kept: list[Project]) -> list[str]:
    """Drop advice about projects that are no longer in the plan."""
    return [a for a in actions if a not in ACTION_PROJECTS or any(p.key.startswith(ACTION_PROJECTS[a]) for p in kept)]


def effect(before: dict, after: dict) -> dict:
    """What a change does to the plan, in words and figures for the chatbot."""
    def money(plan):
        t = plan["totals"]
        return {"township cost of all projects": show(t["township_cost"], "dollars"), "budget through 2035": show(t["budget"], "dollars"), "funded": show(t["funded"], "dollars"), "not funded": show(t["gap"], "dollars")}
    funded = lambda plan: [p["title"] for p in plan["projects"] if p["funded"]]
    in_plan = {p["title"] for p in after["projects"]}
    return {"before": money(before), "after": money(after), "top priorities now": funded(after)[:5],
            "newly funded": [t for t in funded(after) if t not in funded(before)], "no longer funded": [t for t in funded(before) if t not in funded(after) and t in in_plan]}
