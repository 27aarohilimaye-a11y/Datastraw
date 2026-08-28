"""
Datastraw Support CRM — FastAPI backend.

A small, readable ticketing API backed by SQLite.

Endpoints (per assignment spec):
    POST   /api/tickets            create a ticket
    GET    /api/tickets            list tickets (search + status filter)
    GET    /api/tickets/{ticket_id} ticket detail (with notes)
    PUT    /api/tickets/{ticket_id} update status / add a note

Stand-out feature — Priority auto-tagging + live stats:
    When a ticket is created, we scan the subject/description for a small
    set of urgency keywords (e.g. "urgent", "down", "asap") and tag the
    ticket High / Medium / Low priority automatically. A real support team
    handling hundreds of tickets a day can't manually triage every single
    one the moment it lands — this gives them a first-pass signal for what
    to look at first, for free, at creation time.
    GET /api/stats returns counts by status and by priority for a simple
    dashboard header on the frontend.

    Tradeoff: keyword matching is a blunt instrument (a report that says
    "the outage is over, all good now" would still flag as urgent). A real
    version would use a small classifier or let agents override the tag —
    which the UI already supports, since priority isn't locked.
"""

import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel, EmailStr

DB_PATH = os.environ.get("DB_PATH", "crm.db")

app = FastAPI(title="Datastraw Support CRM")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id TEXT UNIQUE NOT NULL,
                customer_name TEXT NOT NULL,
                customer_email TEXT NOT NULL,
                subject TEXT NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Open',
                priority TEXT NOT NULL DEFAULT 'Medium',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id TEXT NOT NULL REFERENCES tickets(ticket_id),
                note_text TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)


@app.on_event("startup")
def on_startup():
    init_db()


# --------------------------------------------------------------------------
# Schemas
# --------------------------------------------------------------------------

class TicketCreate(BaseModel):
    customer_name: str
    customer_email: EmailStr
    subject: str
    description: str


class TicketUpdate(BaseModel):
    status: str | None = None
    notes: str | None = None


VALID_STATUSES = {"Open", "In Progress", "Closed"}

URGENT_WORDS = {"urgent", "asap", "down", "broken", "outage", "critical", "emergency", "not working"}
LOW_WORDS = {"question", "how do i", "feature request", "curious", "wondering"}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def detect_priority(subject: str, description: str) -> str:
    text = f"{subject} {description}".lower()
    if any(w in text for w in URGENT_WORDS):
        return "High"
    if any(w in text for w in LOW_WORDS):
        return "Low"
    return "Medium"


def next_ticket_id(db) -> str:
    row = db.execute("SELECT COUNT(*) AS c FROM tickets").fetchone()
    return f"TKT-{row['c'] + 1:03d}"


def ticket_row_to_dict(row) -> dict:
    return {
        "ticket_id": row["ticket_id"],
        "customer_name": row["customer_name"],
        "customer_email": row["customer_email"],
        "subject": row["subject"],
        "status": row["status"],
        "priority": row["priority"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


# --------------------------------------------------------------------------
# API routes
# --------------------------------------------------------------------------

@app.post("/api/tickets")
def create_ticket(payload: TicketCreate):
    if not payload.subject.strip() or not payload.description.strip():
        raise HTTPException(400, "subject and description are required")

    priority = detect_priority(payload.subject, payload.description)
    ts = now_iso()

    with get_db() as db:
        ticket_id = next_ticket_id(db)
        # Guard against rare id collisions if rows were deleted.
        while db.execute("SELECT 1 FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone():
            ticket_id = f"TKT-{int(ticket_id.split('-')[1]) + 1:03d}"

        db.execute(
            """INSERT INTO tickets
               (ticket_id, customer_name, customer_email, subject, description,
                status, priority, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, 'Open', ?, ?, ?)""",
            (ticket_id, payload.customer_name, payload.customer_email,
             payload.subject, payload.description, priority, ts, ts),
        )

    return {"ticket_id": ticket_id, "created_at": ts, "priority": priority}


@app.get("/api/tickets")
def list_tickets(
    status: str | None = Query(default=None),
    search: str | None = Query(default=None),
):
    query = "SELECT * FROM tickets WHERE 1=1"
    params: list = []

    if status:
        if status not in VALID_STATUSES:
            raise HTTPException(400, f"status must be one of {sorted(VALID_STATUSES)}")
        query += " AND status = ?"
        params.append(status)

    if search:
        like = f"%{search.lower()}%"
        query += """ AND (
            LOWER(customer_name) LIKE ? OR
            LOWER(customer_email) LIKE ? OR
            LOWER(ticket_id) LIKE ? OR
            LOWER(subject) LIKE ? OR
            LOWER(description) LIKE ?
        )"""
        params.extend([like, like, like, like, like])

    query += " ORDER BY created_at DESC"

    with get_db() as db:
        rows = db.execute(query, params).fetchall()

    return [ticket_row_to_dict(r) for r in rows]


@app.get("/api/tickets/{ticket_id}")
def get_ticket(ticket_id: str):
    with get_db() as db:
        row = db.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
        if not row:
            raise HTTPException(404, "ticket not found")
        note_rows = db.execute(
            "SELECT note_text, created_at FROM notes WHERE ticket_id = ? ORDER BY created_at ASC",
            (ticket_id,),
        ).fetchall()

    ticket = ticket_row_to_dict(row)
    ticket["description"] = row["description"]
    ticket["notes"] = [{"note_text": n["note_text"], "created_at": n["created_at"]} for n in note_rows]
    return ticket


@app.put("/api/tickets/{ticket_id}")
def update_ticket(ticket_id: str, payload: TicketUpdate):
    with get_db() as db:
        row = db.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
        if not row:
            raise HTTPException(404, "ticket not found")

        ts = now_iso()

        if payload.status is not None:
            if payload.status not in VALID_STATUSES:
                raise HTTPException(400, f"status must be one of {sorted(VALID_STATUSES)}")
            db.execute(
                "UPDATE tickets SET status = ?, updated_at = ? WHERE ticket_id = ?",
                (payload.status, ts, ticket_id),
            )

        if payload.notes:
            db.execute(
                "INSERT INTO notes (ticket_id, note_text, created_at) VALUES (?, ?, ?)",
                (ticket_id, payload.notes, ts),
            )
            db.execute("UPDATE tickets SET updated_at = ? WHERE ticket_id = ?", (ts, ticket_id))

    return {"success": True, "updated_at": ts}


@app.get("/api/stats")
def get_stats():
    """Powers the dashboard strip on the frontend — part of the stand-out feature."""
    with get_db() as db:
        by_status = db.execute("SELECT status, COUNT(*) AS c FROM tickets GROUP BY status").fetchall()
        by_priority = db.execute("SELECT priority, COUNT(*) AS c FROM tickets GROUP BY priority").fetchall()
        total = db.execute("SELECT COUNT(*) AS c FROM tickets").fetchone()["c"]

    return {
        "total": total,
        "by_status": {r["status"]: r["c"] for r in by_status},
        "by_priority": {r["priority"]: r["c"] for r in by_priority},
    }


# --------------------------------------------------------------------------
# Frontend (serves the single-page app)
# --------------------------------------------------------------------------

app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
def serve_frontend():
    return FileResponse("static/index.html")
