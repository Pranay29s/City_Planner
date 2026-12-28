"""Loads one place's data, from PostgreSQL or from the CSV files, as pandas tables."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .ageing import AGES, SENIORS

TABLES = ["population", "vital_events", "migration", "community_metrics", "school_enrollment", "assets", "service_usage", "hazard_events", "budget"]
LAST_YEAR = 2025
END_YEAR = 2035


@dataclass
class Dataset:
    place_id: str
    tables: dict[str, pd.DataFrame]
    standards: dict[str, float]
    pop: pd.DataFrame = field(init=False)  # year x age group

    def __post_init__(self):
        t = self.tables
        t["service_usage"]["year"] = pd.to_datetime(t["service_usage"]["month"]).dt.year
        t["hazard_events"]["year"] = pd.to_datetime(t["hazard_events"]["event_date"]).dt.year
        self.pop = t["population"].pivot_table(index="year", columns="age_group", values="count", aggfunc="sum")[AGES]

    def __getitem__(self, name: str) -> pd.DataFrame:
        return self.tables[name]

    def metric(self, name: str, year: int = LAST_YEAR) -> float:
        rows = self["community_metrics"]
        return float(rows[(rows.metric == name) & (rows.year == year)].value.iloc[0])

    def usage_by_year(self, name: str) -> pd.Series:
        rows = self["service_usage"]
        return rows[rows.metric == name].groupby("year").value.sum()

    def seniors(self, year: int = LAST_YEAR) -> int:
        return int(self.pop.loc[year].iloc[SENIORS].sum())


def school_age(counts) -> float:
    """Residents aged about 5 to 17."""
    c = np.asarray(counts, float)
    return c[1] + c[2] + .6 * c[3]


def from_csv(folder: Path, place_id: str) -> Dataset:
    tables = {name: pd.read_csv(folder / f"{name}.csv") for name in TABLES}
    tables = {name: df[df.place_id == place_id].reset_index(drop=True) for name, df in tables.items()}
    std = pd.read_csv(folder / "planning_standards.csv")
    return Dataset(place_id, tables, dict(zip(std.standard, std.value.astype(float))))


def from_db(conn, place_id: str) -> Dataset:
    def frame(query, args=()):
        cur = conn.execute(query, args)
        df = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
        for col, desc in zip(df.columns, cur.description):
            if desc.type_code == 1700:  # numeric
                df[col] = df[col].astype(float)
        return df

    tables = {name: frame(f"SELECT * FROM {name} WHERE place_id = %s", (place_id,)) for name in TABLES}
    std = frame("SELECT standard, value FROM planning_standards")
    return Dataset(place_id, tables, dict(zip(std.standard, std.value)))
