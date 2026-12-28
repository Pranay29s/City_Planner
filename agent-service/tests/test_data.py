"""Phase 1 check: totals match the public anchors and all seven planted patterns are present."""
import filecmp

import pandas as pd
import pytest

from planner import seed
from planner.ageing import SENIORS
from planner.dataset import school_age

from .conftest import DATA


def test_files_match_the_generator(tmp_path):
    seed.write_csv(tmp_path)
    for file in DATA.glob("*.csv"):
        assert filecmp.cmp(file, tmp_path / file.name, shallow=False), file.name


def test_census_anchors(ds):
    assert ds.pop.loc[2010].sum() == 3940
    row = ds.pop.loc[2020]
    assert row.sum() == 4080
    assert row.iloc[SENIORS].sum() == 590
    assert school_age(row) + row.iloc[0] == 1165
    sexes = ds["population"].query("year == 2020").groupby("sex")["count"].sum()
    assert (sexes["M"], sexes["F"]) == (1807, 2273)


def test_population_accounts_balance(ds):
    events = ds["vital_events"].groupby(["year", "event"])["count"].sum().unstack()
    moves = ds["migration"].groupby("year").net_moves.sum()
    for year in range(2006, 2026):
        change = ds.pop.loc[year].sum() - ds.pop.loc[year - 1].sum()
        assert events.birth[year] - events.death[year] + moves[year] == pytest.approx(change, abs=.1)


def test_every_row_is_labeled_as_sample_data():
    for file in DATA.glob("*.csv"):
        df = pd.read_csv(file)
        assert df.source.notna().all()
        assert file.stem == "places" or df.is_synthetic.all()


def test_planted_patterns(ds, plan):
    total, seniors = ds.pop.sum(axis=1), ds.pop.iloc[:, SENIORS].sum(axis=1)
    assert seniors[2025] > 1.3 * seniors[2015] and abs(total[2025] / total[2015] - 1) < .03
    breaks = ds.usage_by_year("breaks_1965_1975_mains")
    assert breaks.loc[2023:2025].mean() > 2 * breaks.loc[2016:2018].mean()
    floods = ds["hazard_events"].query("kind == 'flood'").zone.value_counts()
    assert floods["Central"] > floods.sum() / 2
    students = ds["school_enrollment"].groupby("year").students.sum()
    assert students[2025] < students[2015] < students[2005]
    calls = ds.usage_by_year("ambulance_calls")
    assert calls[2021] > 1.4 * calls[2020] and calls[2022] < 1.1 * calls[2020]
    assert ds["assets"].query("asset_type == 'road'").condition_year.max() == 2022
    assert plan["totals"]["township_cost"] > plan["totals"]["budget"]
