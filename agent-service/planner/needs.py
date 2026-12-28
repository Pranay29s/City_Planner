"""Compares future demand with what exists today. All figures in a report start here, never in the language model."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import pandas as pd

from .dataset import END_YEAR, LAST_YEAR, Dataset, school_age
from .forecast import summary

SECTORS = {"schools": "Schools", "water": "Water and sewer", "roads": "Roads", "safety": "Safety and health", "housing": "Housing and land"}
LOCAL_SHARE = {"Chester Township": "local_share_township", "Water utility": "local_share_water", "Sewer authority": "local_share_sewer",
               "Chester Upland School District": "local_share_schools"}
THIRD_AMBULANCE = "Do not add a third ambulance. Replacing the current ones on time covers expected calls."
SHARED_SCHEDULE = "Agree a shared replacement schedule with the water utility and sewer authority before setting dates."
ROAD_SURVEY = "Carry out a new road condition survey before setting the resurfacing order."
# Advice that only makes sense while the plan has a project whose key starts this way.
ACTION_PROJECTS = {THIRD_AMBULANCE: ("ambulances",), SHARED_SCHEDULE: ("water-mains", "sewers"), ROAD_SURVEY: ("roads-",)}
PUBLIC_WORKS = "Dump truck|Snow plow|Street sweeper|Pickup"


def show(value: float, unit: str) -> str:
    if unit == "dollars":
        return f"${value / 1e6:.1f} million" if value >= 1e6 else f"${value:,.0f}"
    if unit == "share":
        return f"{value:.0%}"
    number = f"{value:,.1f}" if value != round(value) else f"{value:,.0f}"
    return f"{number} {unit}".strip()


@dataclass
class Fact:
    label: str
    value: float
    unit: str
    source: str
    text: str = ""

    def __post_init__(self):
        self.value = float(self.value)
        self.text = self.text or show(self.value, self.unit)


@dataclass
class Project:
    key: str
    title: str
    sector: str
    cost: float
    township_share: float
    body: str
    safety: float  # 0 to 1
    condition: float  # 0 to 1, where 1 is worst
    people: int
    assets: list[str] = field(default_factory=list)
    earliest: int = LAST_YEAR + 1
    depends_on: str | None = None


@dataclass
class SectorNeeds:
    sector: str
    title: str
    facts: list[Fact]
    projects: list[Project]
    actions: list[str]
    issues: list[str]
    confidence: str

    def as_dict(self) -> dict:
        return asdict(self)


def quality_issues(ds: Dataset) -> dict[str, list[str]]:
    issues: dict[str, list[str]] = {s: [] for s in SECTORS}
    limit = ds.standards["outlier_limit"]
    for metric, sector, label in [("ambulance_calls", "safety", "Ambulance calls"), ("police_calls", "safety", "Police calls"), ("water_demand", "water", "Water demand")]:
        yearly = ds.usage_by_year(metric)
        for year in yearly.index[1:-1]:
            beside = (yearly[year - 1] + yearly[year + 1]) / 2
            if abs(yearly[year] / beside - 1) > limit:
                issues[sector].append(f"{label} in {year} ({yearly[year]:,.0f}) were far from the years beside it, so {year} is left out of the trend.")
    for kind, sector, label in [("road", "roads", "Road"), ("water_main", "water", "Water main"), ("sewer_main", "water", "Sewer main"), ("storm_drain", "water", "Storm drain")]:
        assets = ds["assets"]
        checked = int(assets[assets.asset_type == kind].condition_year.max())
        if LAST_YEAR - checked >= 3:
            issues[sector].append(f"{label} condition was last measured in {checked}, so current condition may be worse.")
    return issues


def poor(ds: Dataset, kind: str) -> pd.DataFrame:
    a = ds["assets"]
    return a[(a.asset_type == kind) & (a.condition <= ds.standards["poor_condition"])]


def bundle(ds: Dataset, rows: pd.DataFrame, key: str, title: str, sector: str, safety: float, **extra) -> Project:
    """Turn one group of assets into one project."""
    body = rows.responsible_body.iloc[0]
    cost = float(rows.replacement_cost.sum())
    population = int(ds.pop.loc[LAST_YEAR].sum())
    return Project(key, title, sector, cost, round(cost * ds.standards[LOCAL_SHARE[body]], -3), body, safety, (5 - float(rows.condition.mean())) / 4,
                   min(population, int(rows.people_served.sum())), list(rows.asset_id), **extra)


def by_zone(ds: Dataset, kind: str, key: str, title: str, sector: str, safety) -> list[Project]:
    return [bundle(ds, rows, f"{key}-{zone.lower()}", f"{title}, {zone} zone", sector, safety(zone)) for zone, rows in poor(ds, kind).groupby("zone")]


def vehicles(ds: Dataset, pattern: str, key: str, title: str, sector: str, safety: float) -> list[Project]:
    a = ds["assets"]
    rows = a[(a.asset_type == "vehicle") & a.name.str.contains(pattern)]
    due = rows[rows.install_year + rows.expected_life <= END_YEAR]
    if due.empty:
        return []
    first = int((due.install_year + due.expected_life).min())
    return [bundle(ds, due, key, title, sector, safety, earliest=max(LAST_YEAR + 1, first))]


def schools(ds, runs, issues) -> SectorNeeds:
    enrollment = ds["school_enrollment"].groupby("year").students.sum()
    school = ds["assets"].query("asset_type == 'school'").iloc[0]
    now, capacity = int(enrollment[LAST_YEAR]), int(school.capacity)
    ratio = now / school_age(ds.pop.loc[LAST_YEAR])
    future = {k: round(ratio * summary(v)["school_age"]) for k, v in runs.items()}
    facts = [Fact("Students in 2005", enrollment.iloc[0], "students", "school_enrollment"), Fact("Students in 2025", now, "students", "school_enrollment"),
             Fact("Students expected in 2035", future["middle"], "students", "forecast"), Fact("Students expected in 2035, high scenario", future["high"], "students", "forecast"),
             Fact("School seats", capacity, "seats", "assets"), Fact("Seats in use in 2025", now / capacity, "share", "school_enrollment and assets"),
             Fact("Seats in use in 2035", future["middle"] / capacity, "share", "forecast and assets")]
    projects, actions = [], []
    target = ds.standards["school_seat_target_use"]
    if future["high"] > capacity * target:
        short = round(future["high"] / target - capacity)
        projects.append(Project("school-seats", f"Add {short} school seats", "schools", short * 35_000, 0, school.responsible_body, .4, .5, future["high"]))
    else:
        actions += ["Do not plan a new school. Existing seats cover every scenario.", "Share this forecast with the school district and discuss other uses for spare rooms."]
    return SectorNeeds("schools", SECTORS["schools"], facts, projects, actions, issues, "medium" if issues else "high")


def water(ds, runs, issues) -> SectorNeeds:
    breaks = ds.usage_by_year("breaks_1965_1975_mains")
    before, after = breaks.loc[2016:2018].mean(), breaks.loc[2023:2025].mean()
    floods = ds["hazard_events"].query("kind == 'flood'")
    worst = floods.zone.value_counts().index[0]
    old = poor(ds, "water_main")
    demand = summary(runs["middle"])["population"] * ds.standards["water_gallons_per_person_day"] * 365 / 1e6
    facts = [Fact("Yearly breaks in mains from 1965 to 1975, average of 2016 to 2018", round(before, 1), "breaks", "service_usage"),
             Fact("Yearly breaks in mains from 1965 to 1975, average of 2023 to 2025", round(after, 1), "breaks", "service_usage"),
             Fact("Water mains in poor condition", len(old), "mains", "assets"), Fact("Length of water mains in poor condition", round(old.quantity.sum(), 1), "miles", "assets"),
             Fact("Sewer mains in poor condition", len(poor(ds, "sewer_main")), "mains", "assets"),
             Fact("Floods since 2005", len(floods), "floods", "hazard_events"), Fact(f"Floods in the {worst} zone since 2005", int((floods.zone == worst).sum()), "floods", "hazard_events"),
             Fact(f"Flood damage in the {worst} zone since 2005", floods[floods.zone == worst].damage_cost.sum(), "dollars", "hazard_events"),
             Fact("Water use in 2025", round(ds.usage_by_year("water_demand")[LAST_YEAR]), "million gallons", "service_usage"), Fact("Water use expected in 2035", round(demand), "million gallons", "forecast")]
    projects = by_zone(ds, "water_main", "water-mains", "Replace failing water mains", "water", lambda z: .85) + by_zone(ds, "sewer_main", "sewers", "Repair worn sewer mains", "water", lambda z: .55) \
        + by_zone(ds, "storm_drain", "drains", "Rebuild storm drains", "water", lambda z: 1 if z == worst else .6)
    actions = [SHARED_SCHEDULE]
    return SectorNeeds("water", SECTORS["water"], facts, projects, actions, issues, "medium" if issues else "high")


def roads(ds, runs, issues) -> SectorNeeds:
    all_roads, bad = ds["assets"].query("asset_type == 'road'"), poor(ds, "road")
    lights = ds["assets"].query("asset_type == 'street_light'")
    facts = [Fact("Roads the township maintains", round(all_roads.quantity.sum(), 2), "miles", "assets", f"{all_roads.quantity.sum():.2f} miles"),
             Fact("Roads in poor condition", round(bad.quantity.sum(), 1), "miles", "assets"), Fact("Share of road length in poor condition", bad.quantity.sum() / all_roads.quantity.sum(), "share", "assets"),
             Fact("Year road condition was last measured", all_roads.condition_year.max(), "", "assets", str(int(all_roads.condition_year.max()))),
             Fact("Cost to rebuild roads in poor condition", bad.replacement_cost.sum(), "dollars", "assets"), Fact("Street lights", lights.quantity.sum(), "lights", "assets")]
    projects = by_zone(ds, "road", "roads", "Resurface poor roads", "roads", lambda z: .5)
    weak_drains = {f"roads-{z.lower()}": f"drains-{z.lower()}" for z in poor(ds, "storm_drain").zone.unique()}
    for p in projects:  # Fix the drains first, or new road surface is dug up again.
        p.depends_on = weak_drains.get(p.key)
    due = lights[lights.install_year + lights.expected_life <= END_YEAR]
    if len(due):
        projects.append(bundle(ds, due, "street-lights", "Replace street lights at the end of their life", "roads", .35, earliest=int((due.install_year + due.expected_life).min())))
    projects += vehicles(ds, PUBLIC_WORKS, "works-vehicles", "Replace public works vehicles as they wear out", "roads", .3)
    return SectorNeeds("roads", SECTORS["roads"], facts, projects, [ROAD_SURVEY], issues, "low" if issues else "high")


def safety(ds, runs, issues) -> SectorNeeds:
    std, calls, end = ds.standards, ds.usage_by_year("ambulance_calls"), summary(runs["middle"])
    ambulances = int(ds["assets"].name.str.startswith("Ambulance").sum())
    expected = end["seniors"] * std["ambulance_calls_per_senior"] + (end["population"] - end["seniors"]) * std["ambulance_calls_per_other"]
    capacity = ambulances * std["calls_per_ambulance"]
    center = ds["assets"].query("name == 'Community center'").iloc[0]
    needed = round(end["seniors"] * std["senior_places_per_100"] / 100)
    short = max(0, needed - int(center.capacity))
    facts = [Fact("Residents aged 65 and over in 2025", ds.seniors(), "residents", "population"), Fact("Residents aged 65 and over in 2035", end["seniors"], "residents", "forecast"),
             Fact("Ambulance calls in 2025", calls[LAST_YEAR], "calls", "service_usage"), Fact("Ambulance calls expected in 2035", round(expected), "calls", "forecast"),
             Fact("Calls two ambulances can handle in a year" if ambulances == 2 else "Calls the ambulances can handle in a year", capacity, "calls", "planning_standards"),
             Fact("Senior program places today", center.capacity, "places", "assets"), Fact("Senior program places needed in 2035", needed, "places", "forecast and planning_standards")]
    projects = vehicles(ds, "Ambulance", "ambulances", "Replace ambulances as they wear out", "safety", .95) + vehicles(ds, "Fire engine", "fire-engine", "Replace the fire engine", "safety", .9) \
        + vehicles(ds, "Police car", "police-cars", "Replace police cars as they wear out", "safety", .6)
    if short:
        cost = short * std["senior_place_cost"]
        projects.append(Project("senior-places", f"Add {short} senior program places", "safety", cost, cost, "Chester Township", .55, .5, end["seniors"]))
    actions = [] if expected > capacity else [THIRD_AMBULANCE]
    return SectorNeeds("safety", SECTORS["safety"], facts, projects, actions, issues, "medium" if issues else "high")


def housing(ds, runs, issues) -> SectorNeeds:
    std, end = ds.standards, summary(runs["middle"])
    homes, vacancy, acres = ds.metric("housing_units"), ds.metric("vacancy_rate"), ds.metric("park_acres")
    population = int(ds.pop.loc[LAST_YEAR].sum())
    homes_needed = round(end["population"] / std["people_per_home"] / (1 - std["healthy_vacancy_rate"]))
    park_short = max(0., round(end["population"] / 1000 * std["park_acres_per_1000"] - acres, 1))
    repairs = round(end["seniors"] * std["home_repair_share"])
    facts = [Fact("Residents in 2025", population, "residents", "population"), Fact("Residents expected in 2035", end["population"], "residents", "forecast"),
             Fact("Residents in 2035, low scenario", summary(runs["low"])["population"], "residents", "forecast"), Fact("Residents in 2035, high scenario", summary(runs["high"])["population"], "residents", "forecast"),
             Fact("Homes in 2025", homes, "homes", "community_metrics"), Fact("Homes needed in 2035", homes_needed, "homes", "forecast and planning_standards"),
             Fact("Empty homes", vacancy, "share", "community_metrics"), Fact("Renters paying over 30% of income in rent", ds.metric("rent_burdened_share"), "share", "community_metrics"),
             Fact("Park land today", acres, "acres", "community_metrics"), Fact("Extra park land needed in 2035", park_short, "acres", "forecast and planning_standards")]
    cost = repairs * std["home_repair_cost"]
    projects = [Project("home-repairs", f"Repair {repairs} homes so older residents can stay safely", "housing", cost, cost, "Chester Township", .5, .5, repairs * 2)]
    if park_short:
        cost = round(park_short * std["park_acre_cost"], -3)
        projects.append(Project("new-park", f"Add {park_short} acres of park land", "housing", cost, cost, "Chester Township", .15, .3, population))
    for _, b in poor(ds, "building").iterrows():
        projects.append(bundle(ds, pd.DataFrame([b]), f"building-{b['name'].split()[-1].lower()}", f"Renew the {b['name'].lower()}", "housing", .35))
    actions = [] if homes_needed > homes else ["Focus on repairing and filling existing homes. The forecast does not call for large new developments."]
    return SectorNeeds("housing", SECTORS["housing"], facts, projects, actions, issues, "medium" if issues else "high")


ANALYSES = {"schools": schools, "water": water, "roads": roads, "safety": safety, "housing": housing}


def analyse(sector: str, ds: Dataset, runs: dict) -> SectorNeeds:
    return ANALYSES[sector](ds, runs, quality_issues(ds)[sector])
