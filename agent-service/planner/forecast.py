"""Cohort-component population forecast: age everyone a year, then apply births, deaths and moves."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .ageing import AGES, SENIORS, age_one_year
from .dataset import END_YEAR, LAST_YEAR, Dataset, school_age

RATE_YEARS = 10


@dataclass(frozen=True)
class Assumptions:
    extra_moves_per_year: float = 0
    birth_rate_change: float = 0  # 0.1 means 10% more births
    new_homes: int = 0
    homes_by_year: int = END_YEAR


@dataclass(frozen=True)
class Rates:
    births_per_woman: np.ndarray
    death_share: np.ndarray
    net_moves: np.ndarray
    female_share: np.ndarray


def recent_rates(ds: Dataset) -> Rates:
    """Average rates over the last ten years, so a single odd year has little effect."""
    years = range(LAST_YEAR - RATE_YEARS + 1, LAST_YEAR + 1)
    ve, people = ds["vital_events"], ds["population"]
    women = people[people.sex == "F"].pivot_table(index="year", columns="age_group", values="count")[AGES]
    sums = ve[ve.year.isin(years)].groupby(["event", "age_group"])["count"].sum()
    births = sums["birth"].reindex(AGES, fill_value=0).to_numpy(float)
    deaths = sums["death"].reindex(AGES, fill_value=0).to_numpy(float)
    mig = ds["migration"]
    moves = mig[mig.year.isin(years)].groupby("age_group").net_moves.mean().reindex(AGES).to_numpy(float)
    prior = [y - 1 for y in years]
    return Rates(births / women.loc[list(years)].sum().to_numpy(float), deaths / ds.pop.loc[prior].sum().to_numpy(float), moves,
                 (women.loc[LAST_YEAR] / ds.pop.loc[LAST_YEAR]).to_numpy(float))


def project(ds: Dataset, a: Assumptions = Assumptions()) -> pd.DataFrame:
    rates, counts, rows = recent_rates(ds), ds.pop.loc[LAST_YEAR].to_numpy(float), {}
    people_from_homes = a.new_homes * ds.standards["people_per_home"]
    build_years = max(1, min(a.homes_by_year, END_YEAR) - LAST_YEAR)
    for year in range(LAST_YEAR + 1, END_YEAR + 1):
        share = counts / counts.sum()
        births = float((counts * rates.female_share * rates.births_per_woman).sum()) * (1 + a.birth_rate_change)
        arrivals = a.extra_moves_per_year + (people_from_homes / build_years if year <= LAST_YEAR + build_years else 0)
        counts = np.maximum(age_one_year(counts, counts * rates.death_share, births) + rates.net_moves + arrivals * share, 0)
        rows[year] = counts
    return pd.DataFrame.from_dict(rows, orient="index", columns=AGES)


def scenarios(ds: Dataset) -> dict[str, pd.DataFrame]:
    m = ds.standards["scenario_moves"]
    return {"low": project(ds, Assumptions(-m, -.1)), "middle": project(ds), "high": project(ds, Assumptions(m, .1))}


def summary(frame: pd.DataFrame, year: int = END_YEAR) -> dict[str, int]:
    row = frame.loc[year].to_numpy(float)
    return {"population": round(row.sum()), "seniors": round(row[SENIORS].sum()), "school_age": round(school_age(row))}


def chart_series(ds: Dataset, runs: dict[str, pd.DataFrame]) -> dict:
    def total(df):
        return [round(v) for v in df.sum(axis=1)]

    history = ds.pop.loc[:LAST_YEAR]
    return {"history_years": [int(y) for y in history.index], "history": total(history), "history_seniors": [ds.seniors(y) for y in history.index],
            "forecast_years": [int(y) for y in runs["middle"].index], **{k: total(v) for k, v in runs.items()},
            "middle_seniors": [round(v) for v in runs["middle"].iloc[:, SENIORS].sum(axis=1)]}
