# Deskline — Datastraw Support CRM

A small full-stack ticketing system: FastAPI + SQLite backend, a single-page
vanilla-JS/Tailwind frontend, served from one process.

## Stack

- **Backend:** Python, FastAPI
- **Database:** SQLite (2 tables — `tickets`, `notes`)
- **Frontend:** Static HTML + Tailwind (CDN) + vanilla JS — no build step
- **Deploy target:** Railway.app

## Features

1. Create tickets (customer name/email, subject, description) — auto ID (`TKT-001`, `TKT-002`, ...) and timestamp
2. List view — ID, name, subject, status, last updated
3. Live search (debounced, as-you-type) across name / email / ID / subject / description
4. Filter by status (Open / In Progress / Closed)
5. Detail view — full description, notes thread, update status, add notes

### Stand-out feature: automatic priority tagging + live stats

New tickets are scanned for urgency keywords (`urgent`, `down`, `broken`,
`asap`, `outage`, `critical`, ...) and tagged **High / Medium / Low**
priority at creation time, no agent action needed. The list view shows a
colored strip per priority, and `GET /api/stats` powers a small dashboard
strip (total tickets, counts by status, count of High-priority tickets).

**Why this one:** a real support team triaging hundreds of tickets a day
needs to know what to look at first — that's more valuable day-to-day than
a shallower feature like file attachments or dark mode.

**Tradeoff:** it's keyword matching, not a real classifier — it can
misfire (e.g. "the outage is now resolved" still contains "outage"). Agents
can always override by changing status/notes; a future version would add a
manual priority override in the UI, or swap in a small ML classifier.

## Project structure

```
datastraw-crm/
├── main.py            # FastAPI app: routes, DB access, priority logic
├── static/
│   └── index.html      # Frontend (HTML + Tailwind CDN + vanilla JS)
├── requirements.txt
├── Procfile             # Railway/Heroku-style start command
├── .env.example
└── .gitignore
```

## Database schema

```sql
CREATE TABLE tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id TEXT UNIQUE NOT NULL,      -- e.g. TKT-001
    customer_name TEXT NOT NULL,
    customer_email TEXT NOT NULL,
    subject TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Open', -- Open / In Progress / Closed
    priority TEXT NOT NULL DEFAULT 'Medium', -- High / Medium / Low
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id TEXT NOT NULL REFERENCES tickets(ticket_id),
    note_text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
```

## API

| Method | Path                  | Notes                                            |
|--------|-----------------------|---------------------------------------------------|
| POST   | `/api/tickets`         | Body: `{customer_name, customer_email, subject, description}` |
| GET    | `/api/tickets`         | Query: `?status=Open&search=...` (both optional)  |
| GET    | `/api/tickets/{id}`    | Full detail + notes                                |
| PUT    | `/api/tickets/{id}`    | Body: `{status?, notes?}` — update status and/or append a note |
| GET    | `/api/stats`           | Counts by status/priority — powers the dashboard strip |

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # optional, defaults work fine
uvicorn main:app --reload
```

Open **http://localhost:8000**. The SQLite file (`crm.db`) is created
automatically on first run.

## Deploy to Railway

1. Push this repo to GitHub.
2. On [railway.app](https://railway.app), **New Project → Deploy from GitHub repo**.
3. Railway auto-detects Python and reads `requirements.txt`.
4. It uses the `Procfile` (`uvicorn main:app --host 0.0.0.0 --port $PORT`) to start the app — no extra config needed.
5. Once deployed, open the generated `*.up.railway.app` URL.

Note: Railway's filesystem is ephemeral on redeploys, so the SQLite file
resets when you redeploy. That's fine for this assessment; a production
version would use Railway's managed Postgres instead (swap out the
`sqlite3` calls in `main.py` for a Postgres driver — the schema barely
changes).

## What I'd add with more time

- Move to Postgres so data survives redeploys
- Pagination on `/api/tickets` for large ticket volumes
- Basic auth for agents, and an audit trail of who changed what
- Manual priority override in the UI (currently auto-only)
- Multi-channel intake (email-to-ticket) mentioned in the brief's "real team" prompt
