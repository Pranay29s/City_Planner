import pytest

from planner.places import resolve
from planner.seed import HEADERS, PLACES

ROWS = [dict(zip(HEADERS["places"].split(), p)) for p in PLACES]
BOTH, TOWNSHIP, CITY = {"Chester Township", "City of Chester"}, {"Chester Township"}, {"City of Chester"}


@pytest.mark.parametrize("query,expected", [
    ("Chester", BOTH), ("19013", BOTH), ("chester pa", BOTH), ("Chester, Pennsylvania", BOTH), ("12 Main St, Chester, PA 19013", BOTH), ("12 Main St Chester PA", BOTH),
    ("Chester Township", TOWNSHIP), ("chester twp, PA", TOWNSHIP), ("City of Chester", CITY),
    ("West Chester, PA", set()), ("Chester County", set()), ("Chester, NJ", set()), ("Philadelphia", set()), ("99999", set()), ("!!", set())])
def test_resolve(query, expected):
    assert {p["name"] for p in resolve(query, ROWS)} == expected
