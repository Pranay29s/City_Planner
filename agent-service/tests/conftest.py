from pathlib import Path

import pytest

from planner import dataset, forecast, needs, ranking

DATA = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture(scope="session")
def ds():
    return dataset.from_csv(DATA, "chester-township-pa")


@pytest.fixture(scope="session")
def runs(ds):
    return forecast.scenarios(ds)


@pytest.fixture(scope="session")
def analyses(ds, runs):
    return {s: needs.analyse(s, ds, runs) for s in needs.SECTORS}


@pytest.fixture(scope="session")
def plan(ds, analyses):
    return ranking.plan([p for a in analyses.values() for p in a.projects], ds)
