"""PostgreSQL access: creates the tables, loads the sample data and stores reports."""
from __future__ import annotations

from pathlib import Path

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from .dataset import TABLES
from .seed import DATA, HEADERS

SCHEMA = Path(__file__).with_name("schema.sql")


def setup(pool: ConnectionPool) -> None:
    """Create missing tables, and load the CSV files if the database is empty."""
    with pool.connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(19013)")
        conn.execute(SCHEMA.read_text())
        if conn.execute("SELECT count(*) FROM places").fetchone()[0]:
            return
        for table in ["places", *TABLES, "planning_standards"]:
            columns = ", ".join([*HEADERS[table].split(), "source", "is_synthetic"])
            with conn.cursor().copy(f"COPY {table} ({columns}) FROM STDIN WITH (FORMAT csv, HEADER true)") as copy:
                copy.write((DATA / f"{table}.csv").read_bytes())


def places(pool) -> list[dict]:
    with pool.connection() as conn:
        rows = conn.execute("SELECT place_id, name, kind, county, state, zip_codes, has_data FROM places ORDER BY has_data DESC, name").fetchall()
    return [dict(zip(["place_id", "name", "kind", "county", "state", "zip_codes", "has_data"], r)) for r in rows]


def create_report(pool, report_id: str, place_id: str) -> None:
    with pool.connection() as conn:
        conn.execute("INSERT INTO reports (report_id, place_id, status) VALUES (%s, %s, 'running')", (report_id, place_id))


def add_event(pool, report_id: str, step: str, detail: str) -> None:
    with pool.connection() as conn:
        conn.execute("INSERT INTO report_events (report_id, step, detail) VALUES (%s, %s, %s)", (report_id, step, detail))


def finish_report(pool, report_id: str, body: dict | None, error: str | None = None) -> None:
    with pool.connection() as conn:
        conn.execute("UPDATE reports SET status = %s, finished_at = now(), body = %s, error = %s WHERE report_id = %s",
                     ("failed" if error else "done", Jsonb(body) if body else None, error, report_id))


def get_report(pool, report_id: str) -> dict | None:
    """`body` includes the person's changes. `original` does not."""
    with pool.connection() as conn:
        row = conn.execute("SELECT report_id, place_id, status, coalesce(revised, body), error, body FROM reports WHERE report_id = %s", (report_id,)).fetchone()
    return dict(zip(["report_id", "place_id", "status", "body", "error", "original"], [str(row[0]), *row[1:]])) if row else None


def save_revision(pool, report_id: str, body: dict | None) -> None:
    with pool.connection() as conn:
        conn.execute("UPDATE reports SET revised = %s WHERE report_id = %s", (Jsonb(body) if body else None, report_id))


def events_after(pool, report_id: str, last_id: int) -> list[tuple]:
    with pool.connection() as conn:
        return conn.execute("SELECT id, step, detail FROM report_events WHERE report_id = %s AND id > %s ORDER BY id", (report_id, last_id)).fetchall()


def unfinished_reports(pool) -> list[tuple[str, str]]:
    with pool.connection() as conn:
        return [(str(r[0]), r[1]) for r in conn.execute("SELECT report_id, place_id FROM reports WHERE status = 'running'").fetchall()]
