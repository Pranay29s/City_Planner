"""Turns what the user typed into matching places."""
from __future__ import annotations

import re

KINDS = {"township": "township", "twp": "township", "city": "city"}
STATES = {"pa", "pennsylvania"}
OTHER_STATES = set("al ak az ar ca co ct de fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm ny nc nd oh ok or ri sc sd tn tx ut vt va wa wv wi wy".split()) \
    | {"england", "uk", "jersey", "york", "connecticut", "virginia", "maryland", "delaware", "illinois"}


def resolve(query: str, places: list[dict]) -> list[dict]:
    parts = [re.findall(r"[a-z]+|\d+", part) for part in query.lower().split(",")]
    words = {w for part in parts for w in part}
    letters = [w for part in parts for w in part if w.isalpha()]
    if letters and letters[-1] in OTHER_STATES:
        return []
    kind = next((KINDS[w] for w in KINDS if w in words), None)
    zips = {w for w in words if re.fullmatch(r"\d{5}", w)}
    matches = []
    for place in places:
        core = [w for w in re.findall("[a-z]+", place["name"].lower()) if w not in KINDS and w != "of"]
        if kind and place["kind"] != kind:
            continue
        if zips & set(place["zip_codes"].split()) or any(names(part, core) for part in parts):
            matches.append(place)
    return matches


def names(part: list[str], core: list[str]) -> bool:
    """True when this part of the text is the place's name, or a street address that ends with it."""
    rest = [w for w in part if w not in STATES and w not in KINDS and w != "of" and not re.fullmatch(r"\d{5}", w)]
    return rest == core or (bool(rest) and rest[0].isdigit() and rest[-len(core):] == core)
