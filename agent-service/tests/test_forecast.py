import numpy as np
import pytest

from planner.ageing import age_one_year
from planner.forecast import Assumptions, project, recent_rates, summary


def test_ageing_matches_a_hand_worked_example():
    counts, deaths = np.zeros(18), np.zeros(18)
    counts[0], counts[1], counts[17], deaths[17] = 100, 50, 20, 4
    result = age_one_year(counts, deaths, births=10)
    # 0-4: 80 stay + 10 born. 5-9: 40 stay + 20 arrive. 10-14: 10 arrive. 85+: 20 - 4 deaths.
    assert result[[0, 1, 2, 17]].tolist() == [90, 60, 10, 16]
    assert result.sum() == 170 - 4 + 10


def test_first_year_follows_the_population_equation(ds):
    r, now = recent_rates(ds), ds.pop.loc[2025].to_numpy(float)
    births = (now * r.female_share * r.births_per_woman).sum()
    expected = now.sum() + births - (now * r.death_share).sum() + r.net_moves.sum()
    assert project(ds).loc[2026].sum() == pytest.approx(expected)


def test_scenarios_are_ordered(runs):
    low, middle, high = (summary(runs[k])["population"] for k in ("low", "middle", "high"))
    assert low < middle < high


def test_new_homes_add_people_by_the_chosen_year(ds):
    base, more = project(ds), project(ds, Assumptions(new_homes=200, homes_by_year=2030))
    assert more.loc[2030].sum() - base.loc[2030].sum() == pytest.approx(200 * 2.6, rel=.05)
    assert summary(more)["seniors"] > summary(base)["seniors"]
