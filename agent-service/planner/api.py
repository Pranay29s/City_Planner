"""HTTP API used by the website. It returns JSON and event streams, never HTML."""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from . import chat, config, dataset, db, graph, places, revision
from .writer import ClaudeWriter, TemplateWriter, chat_model

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    with ConnectionPool(config.DATABASE_URL, min_size=1, max_size=10, open=True) as pool, \
            ConnectionPool(config.DATABASE_URL, min_size=1, max_size=10, open=True, kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}) as saver_pool:
        await asyncio.to_thread(db.setup, pool)
        saver = PostgresSaver(saver_pool)
        await asyncio.to_thread(saver.setup)
        app.state.pool, app.state.saver = pool, saver
        writer = ClaudeWriter() if config.has_claude() else TemplateWriter()
        app.state.graph = graph.build(lambda place_id: load(pool, place_id), writer, saver)
        app.state.revise = graph.reviser(lambda place_id: load(pool, place_id), writer)
        app.state.locks = defaultdict(threading.Lock)  # One per report, so two changes cannot overwrite each other.
        for report_id, place_id in db.unfinished_reports(pool):  # Carry on with reports a restart interrupted.
            start(app, report_id, place_id)
        yield


app = FastAPI(title="City Planner agent service", lifespan=lifespan)


def load(pool, place_id: str) -> dataset.Dataset:
    with pool.connection() as conn:
        return dataset.from_db(conn, place_id)


def start(app: FastAPI, report_id: str, place_id: str) -> None:
    threading.Thread(target=run_report, args=(app, report_id, place_id), daemon=True).start()


def run_report(app: FastAPI, report_id: str, place_id: str) -> None:
    pool, cfg = app.state.pool, {"configurable": {"thread_id": f"report-{report_id}"}}
    try:
        begun = app.state.graph.get_state(cfg).values
        place = next(p for p in db.places(pool) if p["place_id"] == place_id)
        for update in app.state.graph.stream(None if begun else {"place": place}, cfg, stream_mode="updates"):
            for node, values in update.items():
                db.add_event(pool, report_id, *graph.describe(node, values))
        db.finish_report(pool, report_id, app.state.graph.get_state(cfg).values["report"])
    except Exception:
        log.exception("Report %s failed", report_id)
        db.finish_report(pool, report_id, None, "The analysis could not be finished. Please start it again.")


class PlaceQuery(BaseModel):
    query: str = Field(min_length=1, max_length=200)


class NewReport(BaseModel):
    place_id: str


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


def event(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"


def stream(generator) -> StreamingResponse:
    return StreamingResponse(generator, media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.get("/health")
def health(request: Request):
    with request.app.state.pool.connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok", "demo": not config.has_claude()}


@app.post("/places/resolve")
def resolve_place(body: PlaceQuery, request: Request):
    return {"matches": places.resolve(body.query, db.places(request.app.state.pool))}


@app.post("/reports", status_code=201)
def create_report(body: NewReport, request: Request):
    pool = request.app.state.pool
    if not any(p["place_id"] == body.place_id and p["has_data"] for p in db.places(pool)):
        raise HTTPException(404, "There is no data for this place yet.")
    report_id = str(uuid.uuid4())
    db.create_report(pool, report_id, body.place_id)
    start(request.app, report_id, body.place_id)
    return {"report_id": report_id}


def find(request: Request, report_id: uuid.UUID) -> dict:
    report = db.get_report(request.app.state.pool, str(report_id))
    if not report:
        raise HTTPException(404, "Report not found.")
    return report


@app.get("/reports/{report_id}")
def read_report(report_id: uuid.UUID, request: Request):
    report = find(request, report_id)
    del report["original"]
    return report


@app.get("/reports/{report_id}/events")
async def report_events(report_id: uuid.UUID, request: Request):
    pool = request.app.state.pool
    await asyncio.to_thread(find, request, report_id)

    async def follow():
        last = 0
        while not await request.is_disconnected():
            # Read the status first, so no step saved just before the end is missed.
            status = (await asyncio.to_thread(db.get_report, pool, str(report_id)))["status"]
            for last, step, detail in await asyncio.to_thread(db.events_after, pool, str(report_id), last):
                yield event("step", {"step": step, "detail": detail})
            if status != "running":
                yield event("end", {"status": status})
                return
            await asyncio.sleep(.3)
    return stream(follow())


def finished(request: Request, report_id: uuid.UUID) -> dict:
    report = find(request, report_id)
    if report["status"] != "done":
        raise HTTPException(409, "The report is not finished yet.")
    return report


def change_report(app: FastAPI, report_id: str, edit) -> dict:
    """Save the changes that `edit` returns, and return the new report. Nothing is saved if a step fails."""
    with app.state.locks[report_id]:
        report = db.get_report(app.state.pool, report_id)
        changes = edit(report["body"].get("changes", []), revision.original_projects(report["original"]))
        body = app.state.revise(report["original"], changes)
        db.save_revision(app.state.pool, report_id, body if changes else None)
        return body


@app.delete("/reports/{report_id}/changes/{change_id}", status_code=204)
def undo_change(report_id: uuid.UUID, change_id: str, request: Request):
    finished(request, report_id)
    change_report(request.app, str(report_id), lambda changes, _: [c for c in changes if c["id"] != change_id])


def chat_graph(request: Request, report: dict, on_change=lambda: None):
    state = request.app.state

    def change(wanted: revision.Request) -> dict:
        body = change_report(request.app, report["report_id"], lambda changes, projects: revision.add(changes, wanted, projects))
        on_change()
        return body
    return chat.build(load(state.pool, report["place_id"]), report["body"], state.saver, chat_model() if config.has_claude() else None, original=report["original"], change=change)


@app.get("/reports/{report_id}/chat")
def chat_history(report_id: uuid.UUID, request: Request):
    return {"messages": chat.history(chat_graph(request, finished(request, report_id)), f"chat-{report_id}")}


@app.post("/reports/{report_id}/chat")
def ask(report_id: uuid.UUID, body: Question, request: Request):
    changed = threading.Event()
    g = chat_graph(request, finished(request, report_id), changed.set)

    def news():
        """Tell the page once after each saved change."""
        if changed.is_set():
            changed.clear()
            yield event("changed", {})

    def answer():
        try:
            for kind, text in chat.stream_answer(g, f"chat-{report_id}", body.question):
                yield from news()
                yield event(kind, {"text": text})
            yield from news()
            yield event("end", {})
        except Exception:
            log.exception("Chat failed for report %s", report_id)
            yield from news()
            yield event("error", {"text": "The chatbot is not available right now. Please try again."})
    return stream(answer())
