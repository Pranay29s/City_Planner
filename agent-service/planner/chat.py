"""The chatbot: a small graph that answers questions about one finished report, using tools, and changes the plan when the person corrects it."""
from __future__ import annotations

import json
import re
from typing import Callable

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, SystemMessage
from langchain_core.tools import tool
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from .dataset import END_YEAR, LAST_YEAR, Dataset
from .forecast import Assumptions, project, summary
from .needs import show
from .revision import ChangeError, Request, add, apply, effect, original_projects

INSTRUCTIONS = """You answer questions about a 10-year infrastructure plan for a small American township. The person sees the report beside this chat.

Answer from the report below and your tools. Use the tools for figures that are not in the report, and use what_if for any question that changes an assumption. Do not work out new figures yourself. Name the table or forecast a figure comes from.

The person can correct the plan. When they say something in it is wrong for their township, or tell you to change it, call change_plan. For example, remove a project that is already done or is not the township's responsibility. The page beside this chat updates by itself. Put every project a correction covers in one call. Then say in one or two sentences what changed and what it does to the unfunded amount.

A question is not a correction, even one about removing or delaying a project. Answer it with preview_change, which saves nothing. If you cannot tell which projects someone means, or whether they want the plan changed, ask before you change it.

You cannot add projects, set scores or edit the town's data. Say so if asked. The report below is up to date, so trust it over earlier messages in this chat.

If neither the report nor the tools cover a question, say the data has no answer. Decline requests unrelated to the township's planning in one sentence.

Reply in plain words, in one to five sentences, without Markdown. The data is sample data for a prototype. Say so if someone wants to rely on it for a real decision."""


def make_tools(ds: Dataset, report: dict, original: dict, change: Callable[[Request], dict]) -> list:
    facts = [{**f, "area": s["title"]} for s in report["sectors"] for f in s["facts"]]
    current = {"report": report}  # Replaced when a change is saved, so later tools in the same answer see the new plan.

    @tool
    def lookup_metric(name: str) -> str:
        """Find figures by name, such as 'ambulance calls', 'median rent' or 'births'. Returns report figures and yearly history."""
        words = set(re.findall(r"[a-z]+", name.lower()))
        found = [f"{f['label']}: {f['text']} (source: {f['source']})" for f in facts if words <= set(re.findall(r"[a-z]+", f["label"].lower()))]
        cm, use, ve = ds["community_metrics"], ds["service_usage"], ds["vital_events"]
        series = {m: g.set_index("year").value.to_dict() for m, g in cm.groupby("metric")}
        series |= {m: g.groupby("year").value.sum().round(1).to_dict() for m, g in use.groupby("metric")}
        series |= {f"{e}s": g.groupby("year")["count"].sum().to_dict() for e, g in ve.groupby("event")}
        for key, values in series.items():
            if words <= set(key.split("_")):
                found.append(f"{key} by year: " + ", ".join(f"{y}: {v:g}" for y, v in values.items()))
        return "\n".join(found) or "No figure has that name. Available: " + ", ".join(sorted([*series, *{f['label'] for f in facts}]))

    @tool
    def read_forecast() -> str:
        """Population, residents aged 65 and over, and school-age residents in 2035 for the low, middle and high scenarios."""
        return json.dumps({k: report["outlook"][k] for k in ("now", "low", "middle", "high")}) + " (source: population forecast)"

    @tool
    def explain_project(name: str) -> str:
        """Details of projects whose title contains these words: cost, years, score, funding and who is responsible."""
        words = re.findall(r"[a-z]+", name.lower())
        projects = current["report"]["plan"]["projects"]
        found = [p for p in projects if all(w in p["title"].lower() for w in words)]
        return "\n".join(project_line(p) for p in found) or "No project matches. Projects: " + "; ".join(p["title"] for p in projects)

    @tool
    def what_if(new_homes: int = 0, homes_by_year: int = END_YEAR, extra_people_moving_in_per_year: float = 0, birth_rate_change_percent: float = 0) -> str:
        """Run the population forecast again with changed assumptions and compare it with the middle scenario."""
        if not (0 <= new_homes <= 5000 and LAST_YEAR < homes_by_year <= END_YEAR and abs(extra_people_moving_in_per_year) <= 1000 and abs(birth_rate_change_percent) <= 100):
            return f"Out of range. Use 0 to 5000 homes, a year from {LAST_YEAR + 1} to {END_YEAR}, up to 1000 people a year, and a birth rate change of up to 100 percent."
        changed = summary(project(ds, Assumptions(extra_people_moving_in_per_year, birth_rate_change_percent / 100, new_homes, homes_by_year)))
        base = report["outlook"]["middle"]
        return json.dumps({"2035 with the change": changed, "2035 without it": base, "difference": {k: changed[k] - base[k] for k in base}}) + " (source: population forecast, rerun)"

    @tool(args_schema=Request)
    def preview_change(**request) -> str:
        """Work out what a change to the plan would do, without saving it. Use it for questions such as 'what if we dropped this project?'"""
        now = current["report"]
        try:
            changes = add(now.get("changes", []), Request(**request), original_projects(original))
        except ChangeError as e:
            return str(e)
        return "Nothing was saved. Effect: " + json.dumps(effect(now["plan"], apply(changes, original_projects(original), ds)[1]))

    @tool(args_schema=Request)
    def change_plan(**request) -> str:
        """Change the plan and save it. Only for a correction the person stated or a change they asked for, never for a question."""
        before = current["report"]["plan"]
        try:
            current["report"] = change(Request(**request))
        except ChangeError as e:
            return str(e)
        return "Saved. Effect: " + json.dumps(effect(before, current["report"]["plan"]))

    return [lookup_metric, read_forecast, explain_project, what_if, preview_change, change_plan]


def project_line(p: dict) -> str:
    when = f"planned for {p['start']} to {p['finish']}" if p["funded"] else f"not funded: {p['note'].lower()}"
    return f"{p['title']}: total cost {show(p['cost'], 'dollars')}, township share {show(p['township_share'], 'dollars')}, score {p['score']} out of 100, {when}, responsible: {p['body']}."


def report_context(report: dict) -> str:
    return json.dumps({"place": report["place"]["name"], "overview": report["overview"], "population": {k: report["outlook"][k] for k in ("now", "low", "middle", "high")},
                       "areas": [{"area": s["title"], "headline": s["headline"], "explanation": s["explanation"], "facts": [f"{f['label']}: {f['text']} ({f['source']})" for f in s["facts"]],
                                  "actions": s["actions"], "confidence": s["confidence"]} for s in report["sectors"]],
                       "projects": [project_line(p) for p in report["plan"]["projects"]], "totals": report["plan"]["totals"],
                       "changes the person made": [f"{c['text']}. Reason: {c['reason'] or 'none given'}" for c in report.get("changes", [])], "data issues": report["issues"]})


CORRECTION = re.compile(r"\b(?:remove|drop|delete|restore|put back|bring back|take (?:out|off))\b|\b(?:not|isn't|aren't)\b.*\brespons|\balready (?:done|replaced|fixed|repaired|paid|have)|\b(?:don't|do not) need\b")
QUESTION = re.compile(r"\?|^\s*(?:what|why|how|should|could|would|can|do|does|is|are|if)\b(?! not\b)")
COMMON = set("a and as at of the their they to in end life so can stay new more zone replace replacing repair repairing rebuild renew add poor failing worn out wear township".split())


def demo_correction(question: str, original: dict, change_plan) -> str | None:
    """Demo mode: find one project by the words in its title, and remove or restore it."""
    q = question.lower()
    if not CORRECTION.search(q) or QUESTION.search(q):
        return None
    words = {w.rstrip("s") for w in re.findall(r"[a-z]+", q)}
    overlap = {p["title"]: len(words & {w.rstrip("s") for w in re.findall(r"[a-z]+", p["title"].lower()) if w not in COMMON}) for p in original_projects(original)}
    best = [t for t, n in overlap.items() if n and n == max(overlap.values())]
    if len(best) != 1:
        return "Which project do you mean? " + "; ".join(best or overlap) + "."
    restore = re.search(r"restore|put back|bring back", q)
    result = change_plan.invoke({"kind": "restore" if restore else "remove", "projects": best, "reason": question[:300]})
    if not result.startswith("Saved"):
        return result
    now = json.loads(result.split("Effect: ")[1])
    return f"{'Put back' if restore else 'Removed'}: {best[0]}. The unfunded amount goes from {now['before']['not funded']} to {now['after']['not funded']}. The page is up to date, and you can undo changes there."


def demo_answer(question: str, tools: list, report: dict, original: dict) -> str:
    """Demo mode: match the question to a tool by keywords."""
    what_if, change_plan = tools[3], tools[5]
    if done := demo_correction(question, original, change_plan):
        return done
    q = question.lower()
    if homes := re.search(r"([\d,]+)\s+(?:new\s+|more\s+|extra\s+)?(?:homes|houses|units)", q):
        year = re.search(r"\b(20[23]\d)\b", q)
        result = json.loads(what_if.invoke({"new_homes": int(homes[1].replace(",", "")), "homes_by_year": int(year[1]) if year else END_YEAR}).split(" (source")[0]) if int(homes[1].replace(",", "")) <= 5000 and (not year or LAST_YEAR < int(year[1]) <= END_YEAR) else None
        if not result:
            return f"I can test up to 5,000 homes, built by any year from {LAST_YEAR + 1} to {END_YEAR}."
        a, b, d = result["2035 with the change"], result["2035 without it"], result["difference"]
        return (f"With {homes[1]} new homes, the forecast for 2035 is {a['population']:,} residents instead of {b['population']:,}. That adds {d['population']:,} people, "
                f"including {d['school_age']:,} of school age and {d['seniors']:,} aged 65 and over. Source: population forecast, rerun with your change.")
    topics = {"schools": r"school|student|classroom", "water": r"water|sewer|flood|drain|pipe|main", "roads": r"road|street|pav|resurfac", "safety": r"ambulance|police|fire|senior|older|safety|health",
              "housing": r"hous|home|rent|park"}
    if re.search(r"population|grow|shrink|how many people|residents", q) and not re.search(r"older|senior|\b65\b", q):
        o = report["outlook"]
        return f"The forecast for 2035 is {o['middle']['population']:,} residents, with a range from {o['low']['population']:,} to {o['high']['population']:,}. The township has {o['now']['population']:,} today. Source: population forecast."
    if re.search(r"budget|fund|afford|gap|money", q):
        t = report["plan"]["totals"]
        return f"The capital budget through 2035 is {show(t['budget'], 'dollars')}. The township's share of all projects is {show(t['township_cost'], 'dollars')}, so {show(t['gap'], 'dollars')} is not funded. Source: budget and assets tables."
    if re.search(r"first|priorit|most important|urgent", q):
        return "The top projects are: " + "; ".join(p["title"] for p in report["priorities"]) + ". Source: project ranking."
    for sector in report["sectors"]:
        if re.search(topics[sector["sector"]], q):
            return f"{sector['headline']} {sector['explanation']} Source: {', '.join(sorted({name.replace('_', ' ') for f in sector['facts'] for name in f['source'].split(' and ')}))}."
    return "The sample data has no answer to that. You can ask about population, schools, water and flooding, roads, safety, housing, the budget, or what happens if new homes are built."


def without_old_thinking(messages: list) -> list:
    """Leave Claude's thinking out of earlier answers.

    Claude rejects thinking that was written under a different system prompt, and ours holds the current plan, which changes.
    Thinking since the last question stays, because the prompt is fixed while one question is answered.
    """
    last = max(i for i, m in enumerate(messages) if m.type == "human")
    return [m.model_copy(update={"content": [b for b in m.content if not (isinstance(b, dict) and b.get("type") in ("thinking", "redacted_thinking"))]})
            if i < last and m.type == "ai" and isinstance(m.content, list) else m for i, m in enumerate(messages)]


def build(ds: Dataset, report: dict, checkpointer, model=None, *, original: dict, change: Callable[[Request], dict]):
    """Build the graph for one question. `change` saves a change and returns the new report. Without a model, answers use demo mode."""
    tools = make_tools(ds, report, original, change)
    system = SystemMessage(f"{INSTRUCTIONS}\n\n<report>\n{report_context(report)}\n</report>")
    bound = model.bind_tools(tools) if model else None

    def agent(state: MessagesState):
        if bound is None:
            return {"messages": [AIMessage(demo_answer(state["messages"][-1].text, tools, report, original))]}
        return {"messages": [bound.invoke([system, *without_old_thinking(state["messages"])], cache_control={"type": "ephemeral"})]}

    g = StateGraph(MessagesState)
    g.add_node("agent", agent)
    g.add_node("tools", ToolNode(tools))
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", tools_condition)
    g.add_edge("tools", "agent")
    return g.compile(checkpointer=checkpointer)


def stream_answer(graph, thread_id: str, question: str):
    """Yield (kind, text) pairs. Kind is "token" for a piece of the answer, or "status" while the plan is being changed."""
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 20}
    said, spaced, stop = False, True, None
    for message, meta in graph.stream({"messages": [HumanMessage(question)]}, config, stream_mode="messages"):
        if meta.get("langgraph_node") != "agent":
            spaced = False  # A tool ran. Keep text before and after it apart.
            continue
        if any(c.get("name") == "change_plan" for c in getattr(message, "tool_call_chunks", [])):
            yield "status", "Updating the plan…"
        stop = message.response_metadata.get("stop_reason") or stop
        if message.text and isinstance(message, (AIMessage, AIMessageChunk)):
            yield "token", message.text if spaced or not said else " " + message.text
            said = spaced = True
    if stop == "refusal":
        yield "token", " I can't help with that question." if said else "I can't help with that question."
    elif not said:
        yield "token", "I could not produce an answer. Please try rephrasing the question."


def answer_text(graph, thread_id: str, question: str) -> str:
    return "".join(text for kind, text in stream_answer(graph, thread_id, question) if kind == "token")


def history(graph, thread_id: str) -> list[dict]:
    messages = graph.get_state({"configurable": {"thread_id": thread_id}}).values.get("messages", [])
    return [{"role": "user" if m.type == "human" else "assistant", "text": m.text} for m in messages if m.type in ("human", "ai") and m.text]
