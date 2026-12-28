"""Checks that every figure in written text matches a calculated value.

It reads digits only, so a number spelled out in words is not checked.
"""
from __future__ import annotations

import re

NUMBER = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)(?:\s*(million|percent|%))?", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+")
ALWAYS_ALLOWED = {"10", "2005", "2025", "2026", "2035"}


def figures(text: str) -> list[tuple[str, str]]:
    """Return (as written, normalized) for each number, so $1.3 million and $1,300,000 compare equal."""
    found = []
    for digits, unit in NUMBER.findall(text):
        value, unit = float(digits.replace(",", "")), unit.lower()
        if unit == "million":
            value *= 1_000_000
        found.append((f"{digits} {unit}".strip(), f"{value:g}%" if unit in ("%", "percent") else f"{round(value, 4):.10g}"))
    return found


def allowed_figures(*sources) -> set[str]:
    """Collect every figure in the calculated data."""
    allowed = set(ALWAYS_ALLOWED)

    def walk(item):
        if isinstance(item, dict):
            for value in item.values():
                walk(value)
        elif isinstance(item, (list, tuple)):
            for value in item:
                walk(value)
        elif isinstance(item, str):
            allowed.update(n for _, n in figures(item))
        elif isinstance(item, (int, float)) and not isinstance(item, bool):
            allowed.add(f"{round(float(item), 4):.10g}")
    walk(sources)
    return allowed


def unmatched(text: str, allowed: set[str]) -> list[str]:
    return [written for written, number in figures(text) if number not in allowed]


def drop_unmatched(text: str, allowed: set[str]) -> str:
    return " ".join(s for s in SENTENCE.split(text) if not unmatched(s, allowed))
