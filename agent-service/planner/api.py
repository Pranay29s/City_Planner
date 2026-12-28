"""HTTP API used by the website. It returns JSON and event streams, never HTML."""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from . import chat, config, dataset, db, graph, places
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
        app.state.graph = graph.build(lambda place_id: load(pool, place_id), ClaudeWriter() if config.has_claude() else TemplateWriter(), saver)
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
    return find(request, report_id)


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


def chat_graph(request: Request, report: dict):
    if report["status"] != "done":
        raise HTTPException(409, "The report is not finished yet.")
    state = request.app.state
    return chat.build(load(state.pool, report["place_id"]), report["body"], state.saver, chat_model() if config.has_claude() else None)


@app.get("/reports/{report_id}/chat")
def chat_history(report_id: uuid.UUID, request: Request):
    return {"messages": chat.history(chat_graph(request, find(request, report_id)), f"chat-{report_id}")}


@app.post("/reports/{report_id}/chat")
def ask(report_id: uuid.UUID, body: Question, request: Request):
    g = chat_graph(request, find(request, report_id))

    def answer():
        try:
            for piece in chat.stream_answer(g, f"chat-{report_id}", body.question):
                yield event("token", {"text": piece})
            yield event("end", {})
        except Exception:
            log.exception("Chat failed for report %s", report_id)
            yield event("error", {"text": "The chatbot is not available right now. Please try again."})
    return stream(answer())
