"""Creates the sample dataset for Chester Township as CSV files.

Real public figures set the scale: census totals for 2000, 2010 and 2020, and the 2020 age and sex splits.
Everything else is invented. The fixed seed gives the same files every time. Run: python -m planner.seed
"""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

from .ageing import AGES, SENIORS, age_one_year

SEED = 19013
PLACE = "chester-township-pa"
DATA = Path(__file__).resolve().parent.parent / "data"
YEARS = range(2005, 2026)
BIRTH_AGES = AGES[3:10]
ZONES = ["Northwest", "Northeast", "Central", "South"]
TOWNSHIP, WATER, SEWER = "Chester Township", "Water utility", "Sewer authority"
SCHOOLS = "Chester Upland School District"
SAMPLE = "Invented sample data"

# Age profile for 2020. With 60% of ages 15-19 counted as under 18, it matches the census split
# of 1,165 under 18, 2,325 aged 18 to 64 and 590 aged 65 and over.
PROFILE_2020 = np.array([310, 330, 345, 300, 255, 270, 265, 250, 230, 225, 235, 245, 230, 205, 150, 105, 70, 60], float)
# Share dying in a year, by age group.
MORTALITY = np.array([.0015, .0002, .0002, .0007, .0013, .0017, .002, .0024, .003, .004, .006, .009,
                      .013, .019, .028, .044, .072, .145])
FEMALE_2020 = 2273 / 4080


def whole(values: np.ndarray, total: int) -> np.ndarray:
    """Round to whole people while keeping the exact total."""
    values = values * total / values.sum()
    out = np.floor(values).astype(int)
    out[np.argsort(out - values)[: total - out.sum()]] += 1
    return out


def population_by_year() -> dict[int, np.ndarray]:
    result = {}
    for year in range(2004, 2026):
        total = round(np.interp(year, [2000, 2010, 2020, 2025], [4604, 3940, 4080, 4075]))
        seniors = round(total * np.interp(year, [2004, 2010, 2020, 2025], [.093, .11, 590 / 4080, .168]))
        children = round(total * np.interp(year, [2004, 2010, 2020, 2025], [.272, .258, 985 / 4080, .226]))
        result[year] = np.concatenate([whole(PROFILE_2020[:3], children), whole(PROFILE_2020[3:13], total - children - seniors),
                                       whole(PROFILE_2020[SENIORS], seniors)])
    return result


def split_sex(counts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    female_share = np.linspace(.50, .64, 18)
    female_share *= FEMALE_2020 / ((female_share * PROFILE_2020).sum() / PROFILE_2020.sum())
    women = whole(counts * female_share, round(counts.sum() * FEMALE_2020))
    return counts - women, women


def make_people(rng, counts) -> dict[str, list]:
    people, events, moves = [], [], []
    birth_mix = np.array([.06, .22, .29, .25, .13, .045, .005])
    for year in YEARS:
        source = "Fitted to census totals" if year in (2010, 2020) else SAMPLE
        for age, m, f in zip(AGES, *split_sex(counts[year])):
            people += [[PLACE, year, "M", age, m, source, True], [PLACE, year, "F", age, f, source, True]]
        births = whole(birth_mix, round(np.interp(year, [2005, 2025], [64, 50]) + rng.normal(0, 2)))
        events += [[PLACE, year, "birth", "F", a, n, SAMPLE, True] for a, n in zip(BIRTH_AGES, births)]
        men, women = split_sex(counts[year - 1])
        deaths_m, deaths_f = rng.poisson(men * MORTALITY * 1.12), rng.poisson(women * MORTALITY * .92)
        for age, m, f in zip(AGES, deaths_m, deaths_f):
            events += [[PLACE, year, "death", "M", age, m, SAMPLE, True], [PLACE, year, "death", "F", age, f, SAMPLE, True]]
        # Moves are what is left after births, deaths and ageing, so the population accounts always balance.
        expected = age_one_year(counts[year - 1], deaths_m + deaths_f, births.sum())
        moves += [[PLACE, year, a, round(float(v), 2), SAMPLE, True] for a, v in zip(AGES, counts[year] - expected)]
    return {"population": people, "vital_events": events, "migration": moves}


def make_community(rng, counts) -> dict[str, list]:
    trends = {"housing_units": (1690, 1735, "homes", 0, 0), "vacancy_rate": (.082, .095, "share", .003, 3),
              "owner_occupied_share": (.56, .49, "share", .004, 3), "new_home_permits": (6, 3, "permits", 1.2, 0),
              "median_household_income": (36500, 52800, "dollars", 700, -2), "unemployment_rate": (.094, .071, "share", .006, 3),
              "jobs_in_township": (1480, 1390, "jobs", 25, 0), "poverty_rate": (.211, .187, "share", .006, 3),
              "median_rent": (760, 1240, "dollars per month", 14, 0), "rent_burdened_share": (.47, .55, "share", .008, 3),
              "median_home_value": (88000, 151000, "dollars", 2500, -2), "park_acres": (17.5, 17.5, "acres", 0, 1)}
    metrics = [[PLACE, year, name, round(max(0., float(np.interp(year, [2005, 2025], [a, b]) + rng.normal(0, noise))), digits), unit, SAMPLE, True]
               for name, (a, b, unit, noise, digits) in trends.items() for year in YEARS]
    enrollment = []
    for year in YEARS:
        school_age = counts[year][1] + counts[year][2] + .6 * counts[year][3]
        grades = whole(np.linspace(1.08, .90, 13) + rng.normal(0, .025, 13), round(school_age * np.interp(year, [2005, 2025], [.75, .69])))
        enrollment += [[PLACE, year, g, n, SAMPLE, True] for g, n in enumerate(grades)]
    return {"community_metrics": metrics, "school_enrollment": enrollment}


def make_assets(rng) -> list:
    rows, seen = [], {}

    def add(kind, name, zone, installed, life, condition, checked, qty, unit, cost, served, body, capacity=None):
        seen[kind] = seen.get(kind, 0) + 1
        rows.append([PLACE, f"{kind}-{seen[kind]:02d}", kind, name, zone, installed, life, round(float(condition), 1), checked,
                     round(qty, 2), unit, capacity, round(cost, -3), served, body, SAMPLE, True])

    for i in range(28):  # Half the mains date from 1965 to 1975 and are failing.
        old = i < 14
        miles = float(rng.uniform(.22, .42))
        add("water_main", f"Water main {i + 1}", ZONES[i % 4], int(rng.integers(1965, 1976) if old else rng.integers(1984, 2016)), 60 if old else 90,
            rng.uniform(1.3, 2.3) if old else rng.uniform(3.1, 4.7), 2024, miles, "miles", miles * 1_250_000, int(rng.integers(90, 210)), WATER)
    for i in range(20):
        miles = float(rng.uniform(.25, .5))
        add("sewer_main", f"Sewer main {i + 1}", ZONES[i % 4], int(rng.integers(1962, 2008)), 80, rng.uniform(2.4, 4.4), 2023, miles, "miles",
            miles * 1_050_000, int(rng.integers(100, 260)), SEWER)
    for i in range(16):  # The Central zone has the oldest, smallest drains, and it floods.
        weak = ZONES[i % 4] == "Central"
        add("storm_drain", f"Storm drain group {i + 1}", ZONES[i % 4], int(rng.integers(1958, 1968) if weak else rng.integers(1978, 2012)), 70,
            rng.uniform(1.2, 1.9) if weak else rng.uniform(2.9, 4.3), 2024, float(rng.uniform(.15, .3)), "miles", float(rng.uniform(420_000, 560_000)),
            int(rng.integers(140, 260)), TOWNSHIP)
    lengths = whole(rng.uniform(.2, .46, 30), 985) / 100  # The township maintains 9.85 miles.
    for i, miles in enumerate(lengths):  # Last measured in 2022: a deliberate gap in the data.
        add("road", f"Road section {i + 1}", ZONES[i % 4], int(rng.integers(1996, 2019)), 20, rng.uniform(1.6, 4.3), 2022, float(miles), "miles",
            float(miles) * 390_000, int(rng.integers(80, 420)), TOWNSHIP)
    for name, zone, built, life, cond, size, cost, served, cap in [
            ("Township office", "Central", 1968, 60, 2.4, 9200, 2_300_000, 4075, None), ("Public works garage", "South", 1974, 55, 2.1, 7600, 1_450_000, 4075, None),
            ("Emergency services station", "Northeast", 1981, 60, 3.0, 8100, 2_600_000, 4075, None), ("Community center", "Central", 1977, 55, 2.6, 6400, 1_700_000, 1900, 70)]:
        add("building", name, zone, built, life, cond, 2023, size, "square feet", cost, served, TOWNSHIP, cap)
    add("school", "Neighborhood school seats", "Central", 1971, 70, 3.1, 2023, 88_000, "square feet", 24_000_000, 640, SCHOOLS, 700)
    for i, (zone, acres) in enumerate(zip(["Northwest", "Northeast", "Central", "South", "South"], [4.5, 3, 2.5, 6, 1.5])):
        add("park", f"Park {i + 1}", zone, 1975 + 6 * i, 40, rng.uniform(2.3, 3.9), 2024, acres, "acres", acres * 95_000, int(rng.integers(300, 1100)), TOWNSHIP)
    for i, (name, cost, life) in enumerate([("Ambulance", 260_000, 10)] * 2 + [("Fire engine", 780_000, 20)] + [("Dump truck", 165_000, 15)] * 2 + [("Snow plow", 140_000, 15),
                                           ("Street sweeper", 240_000, 12)] + [("Police car", 62_000, 7)] * 3 + [("Pickup truck", 48_000, 12)] * 2):
        installed = 2025 - int(rng.integers(1, life + 2))
        add("vehicle", f"{name} {i + 1}", "All", installed, life, np.clip(5 - 3.5 * (2025 - installed) / life, 1, 5), 2025, 1, "vehicles", cost, 4075, TOWNSHIP)
    for i, zone in enumerate(ZONES):
        add("street_light", f"Street lights, {zone}", zone, 1998 + 2 * i, 30, 2.8 + .2 * i, 2024, 85, "lights", 85 * 1400, 1000, TOWNSHIP)
    return rows


def make_usage(rng, counts) -> list:
    rows = []
    for year in range(2016, 2026):
        people, seniors = int(counts[year].sum()), int(counts[year][SENIORS].sum())
        breaks = 7 * 1.105 ** (year - 2016)
        calls = (people - seniors) * .0068 + seniors * .031
        if year == 2021:  # One unusual year. The agent should flag it, not extend it.
            calls *= 1.48
        for month in range(1, 13):
            summer, winter = 1 + .10 * np.cos((month - 7) / 6 * np.pi), 1 + .55 * np.cos((month - 1) / 6 * np.pi)
            values = {"water_demand": (people * 78 * 30.4 / 1e6 * summer * rng.normal(1, .02), "million gallons", 2),
                      "sewer_flow": (people * 96 * 30.4 / 1e6 * rng.normal(1, .05), "million gallons", 2),
                      "breaks_1965_1975_mains": (rng.poisson(breaks / 12 * winter), "breaks", 0),
                      "breaks_other_mains": (rng.poisson(2.2 / 12 * winter), "breaks", 0),
                      "ambulance_calls": (rng.normal(calls, 2.2), "calls", 0), "police_calls": (rng.normal(212, 11), "calls", 0)}
            rows += [[PLACE, f"{year}-{month:02d}-01", k, round(float(v), d), unit, SAMPLE, True] for k, (v, unit, d) in values.items()]
    return rows


def make_hazards(rng) -> list:
    rows = []
    for i in range(40):
        flood = i < 28
        year = int(np.clip(round(2025 - rng.exponential(5.5)), 2005, 2025))
        zone = "All" if not flood else "Central" if rng.random() < .75 else str(rng.choice(["Northwest", "Northeast", "South"]))
        month, day = int(rng.integers(3, 11) if flood else rng.integers(6, 9)), int(rng.integers(1, 28))
        cost = float(rng.uniform(18_000, 85_000)) * (1.5 if zone == "Central" else .6) if flood else float(rng.uniform(1000, 6000))
        rows.append([PLACE, f"hazard-{i + 1:02d}", f"{year}-{month:02d}-{day:02d}", "flood" if flood else "extreme_heat", zone, round(cost, -3),
                     int(rng.integers(6, 34)) if flood else 0, SAMPLE, True])
    return rows


def make_budget(rng) -> list:
    lines = {"property_tax": ("income", 2_050_000, 2_780_000), "earned_income_tax": ("income", 520_000, 760_000), "fees_and_permits": ("income", 310_000, 430_000),
             "state_and_federal_grants": ("income", 260_000, 390_000), "sanitation_fees": ("income", 280_000, 395_000), "public_safety": ("spending", 1_560_000, 2_240_000),
             "public_works": ("spending", 640_000, 890_000), "administration": ("spending", 430_000, 590_000), "sanitation": ("spending", 270_000, 385_000),
             "parks_and_recreation": ("spending", 95_000, 125_000), "debt_service": ("spending", 120_000, 95_000), "capital_projects": ("spending", 290_000, 430_000)}
    return [[PLACE, year, name, flow, round(float(np.interp(year, [2005, 2025], [a, b]) * rng.normal(1, .012)), -3), SAMPLE, True]
            for name, (flow, a, b) in lines.items() for year in YEARS]


STANDARDS = [
    ("local_share_township", 1, "share", "Share of cost the township pays for assets it owns"),
    ("local_share_water", .25, "share", "Assumed township contribution to water main projects"),
    ("local_share_sewer", .3, "share", "Assumed township contribution to sewer projects"),
    ("local_share_schools", 0, "share", "School costs are not paid from the township budget"),
    ("capital_growth", .02, "share per year", "Assumed yearly growth of the capital budget"),
    ("poor_condition", 2.5, "score out of 5", "Assets at or below this score need work"),
    ("calls_per_ambulance", 420, "calls per year", "Yearly calls one ambulance can handle"),
    ("ambulance_calls_per_senior", .37, "calls per year", "Yearly ambulance calls per resident aged 65 and over"),
    ("ambulance_calls_per_other", .082, "calls per year", "Yearly ambulance calls per younger resident"),
    ("park_acres_per_1000", 6, "acres", "Park land per 1,000 residents"),
    ("park_acre_cost", 95_000, "dollars", "Cost of one new park acre"),
    ("water_gallons_per_person_day", 78, "gallons", "Average water use"),
    ("people_per_home", 2.6, "people", "Average household size"),
    ("senior_places_per_100", 12, "places", "Program places per 100 residents aged 65 and over"),
    ("senior_place_cost", 14_000, "dollars", "Cost to add one program place"),
    ("school_seat_target_use", .9, "share", "Seats in use at a well-sized school"),
    ("healthy_vacancy_rate", .06, "share", "Vacancy that lets people move without leaving homes empty"),
    ("home_repair_cost", 24_000, "dollars", "Average cost to make one older resident's home safe"),
    ("home_repair_share", .1, "share", "Share of older residents who need that repair within 10 years"),
    ("weight_safety", .35, "share", "Ranking weight: safety"),
    ("weight_condition", .3, "share", "Ranking weight: condition"),
    ("weight_people", .2, "share", "Ranking weight: people served"),
    ("weight_cost", .15, "share", "Ranking weight: people served per dollar"),
    ("scenario_moves", 12, "people per year", "Net moves added in the high scenario and removed in the low one"),
    ("outlier_limit", .25, "share", "Flag a year this far from the years beside it"),
]
PLACES = [[PLACE, "Chester Township", "township", "Delaware County", "PA", "19013", True, "Public reference", False],
          ["chester-city-pa", "City of Chester", "city", "Delaware County", "PA", "19013", False, "Public reference", False]]
HEADERS = {
    "places": "place_id name kind county state zip_codes has_data", "population": "place_id year sex age_group count",
    "vital_events": "place_id year event sex age_group count", "migration": "place_id year age_group net_moves",
    "community_metrics": "place_id year metric value unit", "school_enrollment": "place_id year grade students",
    "assets": "place_id asset_id asset_type name zone install_year expected_life condition condition_year quantity unit capacity replacement_cost people_served responsible_body",
    "service_usage": "place_id month metric value unit", "hazard_events": "place_id event_id event_date kind zone damage_cost homes_affected",
    "budget": "place_id year category flow amount", "planning_standards": "standard value unit note",
}


def build() -> dict[str, list]:
    rng, counts = np.random.default_rng(SEED), population_by_year()
    return {"places": PLACES, **make_people(rng, counts), **make_community(rng, counts), "assets": make_assets(rng), "service_usage": make_usage(rng, counts),
            "hazard_events": make_hazards(rng), "budget": make_budget(rng), "planning_standards": [[*s, SAMPLE, True] for s in STANDARDS]}


def write_csv(folder: Path = DATA) -> None:
    folder.mkdir(exist_ok=True)
    for table, rows in build().items():
        with open(folder / f"{table}.csv", "w", newline="") as f:
            out = csv.writer(f, lineterminator="\n")
            out.writerow(HEADERS[table].split() + ["source", "is_synthetic"])
            out.writerows(rows)


if __name__ == "__main__":
    write_csv()
    print(f"Wrote sample data to {DATA}")
