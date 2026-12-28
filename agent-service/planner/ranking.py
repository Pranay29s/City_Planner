"""Scores projects and fits them into the capital budget for 2026 to 2035."""
from __future__ import annotations

from .dataset import END_YEAR, LAST_YEAR, Dataset
from .needs import Project


def yearly_budget(ds: Dataset) -> dict[int, float]:
    b = ds["budget"]
    base = float(b[(b.category == "capital_projects") & (b.year > LAST_YEAR - 3)].amount.mean())
    return {y: round(base * (1 + ds.standards["capital_growth"]) ** (y - LAST_YEAR), -3) for y in range(LAST_YEAR + 1, END_YEAR + 1)}


def score(projects: list[Project], ds: Dataset) -> dict[str, float]:
    w, population = ds.standards, float(ds.pop.loc[LAST_YEAR].sum())
    value = {p.key: p.people / max(p.township_share, 1000) for p in projects}
    order = sorted(value, key=value.get)
    return {p.key: round(100 * (w["weight_safety"] * p.safety + w["weight_condition"] * p.condition + w["weight_people"] * min(1, p.people / population)
                                + w["weight_cost"] * (order.index(p.key) + 1) / len(order)), 1) for p in projects}


def plan(projects: list[Project], ds: Dataset, compared_with: list[Project] | None = None, budget_per_year: float | None = None) -> dict:
    """Fund the highest scores first. A project may be paid for over several years, but only if it can be finished by 2035.

    Scores compare projects with each other. `compared_with` keeps them steady when some projects have been removed.
    """
    scores, left, done, results = score(compared_with or projects, ds), yearly_budget(ds), {}, {}
    if budget_per_year is not None:
        left = dict.fromkeys(left, budget_per_year)
    budget = dict(left)
    keys = {p.key for p in projects}
    waiting = sorted(projects, key=lambda p: (-scores[p.key], p.key))
    while waiting:
        # Take the best project whose prerequisite has already been decided.
        p = next((q for q in waiting if q.depends_on not in keys or q.depends_on in results), waiting[0])
        waiting.remove(p)
        start = p.earliest
        blocked = p.depends_on in results and p.depends_on not in done
        if p.depends_on in done:
            start = max(start, done[p.depends_on] + 1)
        need, spend = p.township_share, {}
        for year in range(start, END_YEAR + 1):
            if need <= 0 or blocked:
                break
            used = min(left[year], need)
            if used > 0:
                spend[year], need = used, need - used
        funded = need <= 0 and not blocked
        if funded:
            for year, used in spend.items():
                left[year] -= used
            done[p.key] = max(spend, default=start)
        results[p.key] = {"key": p.key, "title": p.title, "sector": p.sector, "score": scores[p.key], "cost": p.cost, "township_share": p.township_share, "body": p.body,
                          "funded": funded, "start": min(spend, default=start) if funded else None, "finish": done.get(p.key),
                          "note": "" if funded else "Waits for a project that is not funded" if blocked else "Does not fit the budget by 2035", "depends_on": p.depends_on, "assets": p.assets}
    ranked = sorted(results.values(), key=lambda r: (not r["funded"], -r["score"]))
    for i, r in enumerate(ranked, 1):
        r["rank"] = i
    total, funded = sum(r["township_share"] for r in ranked), sum(r["township_share"] for r in ranked if r["funded"])
    return {"projects": ranked, "budget": [{"year": y, "available": budget[y], "used": budget[y] - left[y]} for y in budget],
            "totals": {"project_cost": sum(r["cost"] for r in ranked), "township_cost": total, "funded": funded, "gap": total - funded, "budget": sum(budget.values())}}
