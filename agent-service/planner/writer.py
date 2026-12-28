"""Writes the words in a report. Claude does this when a key is set; otherwise templates do."""
from __future__ import annotations

import json

from langchain_anthropic import ChatAnthropic
from pydantic import BaseModel, Field

from . import config

RULES = """You write for the staff and residents of a small American township. They are not engineers or statisticians.

Use plain words, short sentences and an even tone. Do not use headings, bullet marks or Markdown.

Every figure must come from the data you are given, written the way it appears there. Do not calculate, round, combine or estimate new figures. If the data does not say something, leave it out.

Say which body is responsible when it is not the township. Treat the figures as a planning guide, not an engineering study. The data is sample data for a prototype, so do not present it as a real assessment of the township.

The data may list corrections from the township. Treat them as settled: write about the plan as it now stands, and do not recommend work they removed."""


class SectorText(BaseModel):
    headline: str = Field(description="One sentence with the main conclusion")
    explanation: str = Field(description="Two to four sentences on what is changing, why it matters and what to do")


class SummaryText(BaseModel):
    overview: str = Field(description="Three to five sentences: how the population is changing, the main needs, and how far the budget goes")
    reasons: list[str] = Field(description="One sentence for each priority project, in the order given, saying why it comes first")


class WriterError(Exception):
    pass


def chat_model() -> ChatAnthropic:
    return ChatAnthropic(model=config.MODEL, max_tokens=16000, reasoning_effort=config.EFFORT, thinking={"type": "adaptive"}, timeout=300)


class ClaudeWriter:
    def __init__(self, model=None):
        self.model = model or chat_model()

    def _ask(self, schema, task: str, data: dict, feedback: list[str]):
        prompt = f"{task}\n\n<data>\n{json.dumps(data, indent=1)}\n</data>"
        if feedback:
            prompt += f"\n\nAn earlier draft used figures that are not in the data: {', '.join(feedback)}. Leave those out."
        result = self.model.with_structured_output(schema, method="json_schema", include_raw=True).invoke([("system", RULES), ("human", prompt)])
        if result["parsed"] is None:
            raise WriterError(f"no usable answer ({result['raw'].response_metadata.get('stop_reason')})")
        return result["parsed"].model_dump()

    def sector(self, needs: dict, feedback: list[str]) -> dict:
        return self._ask(SectorText, f"Explain the outlook for this area over the next 10 years: {needs['title']}. Mention any data issue that affects the conclusion.", needs, feedback)

    def summary(self, data: dict, feedback: list[str]) -> dict:
        text = self._ask(SummaryText, "Write the overview of this 10-year plan, and one reason for each project in `priorities`.", data, feedback)
        if len(text["reasons"]) != len(data["priorities"]):
            raise WriterError("the number of reasons did not match the priorities")
        return text


class TemplateWriter:
    """Fixed wording around the same calculated figures."""

    def sector(self, needs: dict, feedback: list[str]) -> dict:
        f = {x["label"]: x["text"] for x in needs["facts"]}
        get = lambda start: next(text for label, text in f.items() if label.startswith(start))
        headline, text = {
            "schools": lambda: ("Existing school seats are enough for the next 10 years.",
                                f"The township had {get('Students in 2005')} in 2005 and {get('Students in 2025')} in 2025. The forecast expects {get('Students expected in 2035')} in 2035, against {get('School seats')}."),
            "water": lambda: ("Old water mains and repeated flooding are the most urgent problems.",
                              f"Mains laid from 1965 to 1975 now average {get('Yearly breaks in mains from 1965 to 1975, average of 2023')} a year, up from {get('Yearly breaks in mains from 1965 to 1975, average of 2016')}. "
                              f"The Central zone had {get('Floods in the').split()[0]} of the {get('Floods since')} since 2005, with damage of {get('Flood damage')}. Overall water use is expected to stay close to today's level."),
            "roads": lambda: ("Many roads need resurfacing, but drains should be fixed first where they fail.",
                              f"About {get('Roads in poor condition')} of the {get('Roads the township maintains')} the township maintains are in poor condition. Rebuilding them would cost {get('Cost to rebuild')}. "
                              "New surface laid over failing drains would have to be dug up again."),
            "safety": lambda: ("An older population will need more support, but not a larger ambulance fleet.",
                               f"The number of residents aged 65 and over is expected to go from {get('Residents aged 65 and over in 2025').split()[0]} to {get('Residents aged 65 and over in 2035')} by 2035. "
                               f"Ambulance calls are expected to reach {get('Ambulance calls expected')}, while the current vehicles can handle {get('Calls ')}."),
            "housing": lambda: ("The population stays nearly level, so repair matters more than new building.",
                                f"The forecast goes from {get('Residents in 2025')} in 2025 to {get('Residents expected')} in 2035. About {get('Empty homes')} of homes are empty, "
                                f"and {get('Renters')} of renters pay over 30% of their income in rent."),
        }[needs["sector"]]()
        return {"headline": headline, "explanation": " ".join([text, *needs["issues"]])}

    def summary(self, data: dict, feedback: list[str]) -> dict:
        p, t = data["population"], data["totals"]
        overview = (f"Chester Township is expected to have {p['2035 middle']} residents in 2035, compared with {p['2025']} today. The number aged 65 and over is expected to go from {p['65 and over 2025']} to {p['65 and over 2035']}. "
                    f"The projects found in this review would cost the township {t['township cost']}. The capital budget through 2035 is {t['budget']}, which leaves {t['gap']} without funding.")
        return {"overview": overview, "reasons": [f"It scores {x['score']} out of 100 for safety, condition, people served and value." for x in data["priorities"]]}
