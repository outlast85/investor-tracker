"""SQLite database layer for Investor Tracker.

Provides schema creation, migration for new columns, and CRUD operations
for investors, messages, action queue, and activity log tables.
"""

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

from core.config import DB_PATH

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS investors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    linkedin_url TEXT UNIQUE NOT NULL,
    full_name TEXT,
    headline TEXT,
    company TEXT,
    location TEXT,
    about TEXT,
    investment_focus TEXT,
    portfolio TEXT,  -- JSON list of portfolio companies
    fit_score REAL DEFAULT 0,
    status TEXT DEFAULT 'not_contacted',
    fund_size TEXT,
    check_size TEXT,
    past_investments_count INTEGER DEFAULT 0,
    conversation_summary TEXT,
    experience TEXT,  -- JSON list of work history entries
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    investor_id INTEGER NOT NULL,
    type TEXT NOT NULL,  -- connection_request / first_message / follow_up_1 / follow_up_2 / close
    content TEXT NOT NULL,
    status TEXT DEFAULT 'draft',  -- draft / approved / sent / failed
    scheduled_at TIMESTAMP,
    sent_at TIMESTAMP,
    FOREIGN KEY (investor_id) REFERENCES investors(id)
);

CREATE TABLE IF NOT EXISTS action_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    investor_id INTEGER NOT NULL,
    action_type TEXT NOT NULL,  -- search / connect / message / follow_up
    payload TEXT,  -- JSON
    status TEXT DEFAULT 'queued',  -- queued / approved / executing / done / failed
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (investor_id) REFERENCES investors(id)
);

CREATE TABLE IF NOT EXISTS activity_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    investor_id INTEGER,
    action TEXT NOT NULL,
    details TEXT,  -- JSON
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (investor_id) REFERENCES investors(id)
);

CREATE TABLE IF NOT EXISTS discovered_investors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    name_hebrew TEXT,
    organization TEXT,
    title TEXT,
    bio TEXT,
    source TEXT NOT NULL,
    source_url TEXT,
    linkedin_url TEXT,
    matched_investor_id INTEGER,
    status TEXT DEFAULT 'pending',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(name, organization)
);

CREATE TABLE IF NOT EXISTS vc_firms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    website TEXT,
    team_page_url TEXT,
    type TEXT DEFAULT 'vc',
    location TEXT,
    focus TEXT,
    source TEXT,
    last_scraped TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

"""

# Columns added after initial schema — migrated via ALTER TABLE
_MIGRATION_COLUMNS = [
    ("investors", "fund_size", "TEXT"),
    ("investors", "check_size", "TEXT"),
    ("investors", "past_investments_count", "INTEGER DEFAULT 0"),
    ("investors", "conversation_summary", "TEXT"),
    ("investors", "experience", "TEXT"),
    ("investors", "enrichment_sources", "TEXT"),
    ("investors", "email", "TEXT"),
    ("investors", "website", "TEXT"),
    ("discovered_investors", "email", "TEXT"),
    ("action_queue", "executed_at", "TIMESTAMP"),
]


def get_connection() -> sqlite3.Connection:
    """Open a connection to the SQLite database with Row factory and FK support."""
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    """Create tables if they don't exist, then run column migrations."""
    conn = get_connection()
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    _run_migrations(conn)
    conn.close()


def _run_migrations(conn: sqlite3.Connection) -> None:
    """Add any missing columns to existing tables (safe for fresh and old DBs)."""
    for table, column, col_type in _MIGRATION_COLUMNS:
        try:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}")
            conn.commit()
        except sqlite3.OperationalError:
            # Column already exists — skip
            pass


# --- Investor CRUD ---

def add_investor(
    linkedin_url: str,
    full_name: str = "",
    headline: str = "",
    company: str = "",
    location: str = "",
    about: str = "",
    investment_focus: str = "",
    portfolio: Optional[list] = None,
) -> int:
    """Insert a new investor or return existing ID if linkedin_url already exists."""
    conn = get_connection()
    try:
        cur = conn.execute(
            """INSERT INTO investors (linkedin_url, full_name, headline, company, location, about, investment_focus, portfolio)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (linkedin_url, full_name, headline, company, location, about, investment_focus,
             json.dumps(portfolio or [])),
        )
        conn.commit()
        return cur.lastrowid
    except sqlite3.IntegrityError:
        row = conn.execute("SELECT id FROM investors WHERE linkedin_url = ?", (linkedin_url,)).fetchone()
        return row["id"]
    finally:
        conn.close()


def update_investor(investor_id: int, **kwargs) -> None:
    """Update investor fields by keyword arguments. Auto-sets updated_at."""
    conn = get_connection()
    try:
        kwargs["updated_at"] = datetime.now().isoformat()
        if "portfolio" in kwargs and isinstance(kwargs["portfolio"], (list, dict)):
            kwargs["portfolio"] = json.dumps(kwargs["portfolio"])
        if "experience" in kwargs and isinstance(kwargs["experience"], (list, dict)):
            kwargs["experience"] = json.dumps(kwargs["experience"])
        sets = ", ".join(f"{k} = ?" for k in kwargs)
        vals = list(kwargs.values()) + [investor_id]
        conn.execute(f"UPDATE investors SET {sets} WHERE id = ?", vals)
        conn.commit()
    finally:
        conn.close()


def delete_investor(investor_id: int) -> None:
    """Delete an investor and their related activity logs."""
    conn = get_connection()
    try:
        conn.execute("DELETE FROM activity_log WHERE investor_id = ?", (investor_id,))
        conn.execute("DELETE FROM investors WHERE id = ?", (investor_id,))
        conn.commit()
    finally:
        conn.close()


def get_investor(investor_id: int) -> Optional[dict]:
    """Fetch a single investor by ID. Returns None if not found."""
    conn = get_connection()
    row = conn.execute("SELECT * FROM investors WHERE id = ?", (investor_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_investor_by_url(linkedin_url: str) -> Optional[dict]:
    """Fetch a single investor by LinkedIn URL. Returns None if not found."""
    conn = get_connection()
    row = conn.execute("SELECT * FROM investors WHERE linkedin_url = ?", (linkedin_url,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_all_investors(order_by: str = "fit_score DESC") -> list[dict]:
    """Fetch all investors, ordered by the given column (default: fit_score DESC)."""
    conn = get_connection()
    rows = conn.execute(f"SELECT * FROM investors ORDER BY {order_by}").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_investors_by_name_like(name: str) -> list[dict]:
    """Search investors table by name words using SQL LIKE.

    Splits name into words and requires all words to match via LIKE %word%.
    Returns lightweight rows: id, full_name, linkedin_url, company.
    """
    words = name.strip().split()
    if not words:
        return []
    conn = get_connection()
    clauses = " AND ".join("full_name LIKE ?" for _ in words)
    params = [f"%{w}%" for w in words]
    rows = conn.execute(
        f"SELECT id, full_name, linkedin_url, company FROM investors WHERE {clauses}",
        params,
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_discovered_by_name_like(name: str) -> list[dict]:
    """Search discovered_investors table by name words using SQL LIKE.

    Splits name into words and requires all words to match via LIKE %word%.
    Returns: id, name, organization, linkedin_url, status.
    """
    words = name.strip().split()
    if not words:
        return []
    conn = get_connection()
    clauses = " AND ".join("name LIKE ?" for _ in words)
    params = [f"%{w}%" for w in words]
    rows = conn.execute(
        f"SELECT id, name, organization, linkedin_url, status FROM discovered_investors WHERE {clauses}",
        params,
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_investors_by_status(status: str) -> list[dict]:
    """Fetch all investors with a given pipeline status, ordered by fit score."""
    conn = get_connection()
    rows = conn.execute("SELECT * FROM investors WHERE status = ? ORDER BY fit_score DESC", (status,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# --- Messages ---

def add_message(
    investor_id: int,
    msg_type: str,
    content: str,
    status: str = "draft",
    scheduled_at: Optional[str] = None,
) -> int:
    """Insert a new message for an investor. Returns the message ID."""
    conn = get_connection()
    cur = conn.execute(
        """INSERT INTO messages (investor_id, type, content, status, scheduled_at)
           VALUES (?, ?, ?, ?, ?)""",
        (investor_id, msg_type, content, status, scheduled_at),
    )
    conn.commit()
    msg_id = cur.lastrowid
    conn.close()
    return msg_id


def update_message(message_id: int, **kwargs) -> None:
    """Update message fields by keyword arguments."""
    conn = get_connection()
    try:
        sets = ", ".join(f"{k} = ?" for k in kwargs)
        vals = list(kwargs.values()) + [message_id]
        conn.execute(f"UPDATE messages SET {sets} WHERE id = ?", vals)
        conn.commit()
    finally:
        conn.close()


def get_messages_for_investor(investor_id: int) -> list[dict]:
    """Fetch all messages for an investor, ordered by ID."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM messages WHERE investor_id = ? ORDER BY id", (investor_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_messages_by_status(status: str) -> list[dict]:
    """Fetch all messages with a given status."""
    conn = get_connection()
    rows = conn.execute("SELECT * FROM messages WHERE status = ?", (status,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# --- Action Queue ---

def queue_action(
    investor_id: int,
    action_type: str,
    payload: Optional[dict] = None,
) -> int:
    """Queue an action (connect/message/follow_up) for later approval and execution."""
    conn = get_connection()
    cur = conn.execute(
        """INSERT INTO action_queue (investor_id, action_type, payload)
           VALUES (?, ?, ?)""",
        (investor_id, action_type, json.dumps(payload or {})),
    )
    conn.commit()
    action_id = cur.lastrowid
    conn.close()
    return action_id


def update_action(action_id: int, **kwargs) -> None:
    """Update action queue entry fields by keyword arguments."""
    conn = get_connection()
    try:
        if "payload" in kwargs and isinstance(kwargs["payload"], dict):
            kwargs["payload"] = json.dumps(kwargs["payload"])
        sets = ", ".join(f"{k} = ?" for k in kwargs)
        vals = list(kwargs.values()) + [action_id]
        conn.execute(f"UPDATE action_queue SET {sets} WHERE id = ?", vals)
        conn.commit()
    finally:
        conn.close()


def get_queued_actions(status: str = "queued") -> list[dict]:
    """Fetch actions with given status, joined with investor name and URL."""
    conn = get_connection()
    rows = conn.execute(
        """SELECT aq.*, i.full_name, i.linkedin_url as investor_url
           FROM action_queue aq
           JOIN investors i ON aq.investor_id = i.id
           WHERE aq.status = ?
           ORDER BY aq.created_at""",
        (status,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_approved_actions() -> list[dict]:
    """Fetch all actions with 'approved' status."""
    return get_queued_actions(status="approved")


def get_today_action_counts() -> dict:
    """Count today's completed connect and message actions for rate limiting.

    Uses executed_at (actual execution time) instead of created_at (queue time)
    to accurately track daily LinkedIn limits.
    """
    conn = get_connection()
    today = datetime.now().strftime("%Y-%m-%d")
    row = conn.execute(
        """SELECT
             SUM(CASE WHEN action_type = 'connect' AND status = 'done' THEN 1 ELSE 0 END) as connects,
             SUM(CASE WHEN action_type IN ('message', 'follow_up') AND status = 'done' THEN 1 ELSE 0 END) as messages
           FROM action_queue
           WHERE DATE(COALESCE(executed_at, created_at)) = ?""",
        (today,),
    ).fetchone()
    conn.close()
    return {"connects": row["connects"] or 0, "messages": row["messages"] or 0}


def recover_stuck_actions() -> int:
    """Reset any actions stuck in 'executing' status back to 'approved'.

    This handles the case where the process crashed mid-execution.
    Returns the number of recovered actions.
    """
    conn = get_connection()
    try:
        cur = conn.execute(
            "UPDATE action_queue SET status = 'approved' WHERE status = 'executing'"
        )
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


# --- Activity Log ---

def log_activity(action: str, investor_id: Optional[int] = None, details: Optional[dict] = None) -> None:
    """Log an activity event to the audit trail."""
    conn = get_connection()
    try:
        conn.execute(
            """INSERT INTO activity_log (investor_id, action, details)
               VALUES (?, ?, ?)""",
            (investor_id, action, json.dumps(details or {})),
        )
        conn.commit()
    finally:
        conn.close()


def get_enriched_investor_ids(actions: tuple[str, ...] = ("enriched_public_scrape", "enriched_via_web_search")) -> set[int]:
    """Return IDs of investors already enriched via specified activity_log actions.

    Used to skip already-enriched investors when resuming batch enrichment.
    """
    conn = get_connection()
    placeholders = ",".join("?" for _ in actions)
    rows = conn.execute(
        f"SELECT DISTINCT investor_id FROM activity_log WHERE action IN ({placeholders}) AND investor_id IS NOT NULL",
        actions,
    ).fetchall()
    conn.close()
    return {row["investor_id"] for row in rows}


def get_enrichment_sources(investor_id: int) -> dict:
    """Get the enrichment source mapping for an investor.

    Returns a dict like {"fund_size": "llm_inference", "portfolio": "web_search"}.
    Fields with no entry are considered original/trusted data.
    """
    conn = get_connection()
    row = conn.execute(
        "SELECT enrichment_sources FROM investors WHERE id = ?", (investor_id,)
    ).fetchone()
    conn.close()
    if not row or not row["enrichment_sources"]:
        return {}
    try:
        return json.loads(row["enrichment_sources"])
    except (json.JSONDecodeError, TypeError):
        return {}


def update_enrichment_sources(investor_id: int, field_sources: dict) -> None:
    """Merge field source tags into an investor's enrichment_sources JSON.

    Example: update_enrichment_sources(42, {"fund_size": "web_search"})
    merges into existing sources, overwriting per-field.
    """
    existing = get_enrichment_sources(investor_id)
    existing.update(field_sources)
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE investors SET enrichment_sources = ?, updated_at = ? WHERE id = ?",
            (json.dumps(existing), datetime.now().isoformat(), investor_id),
        )
        conn.commit()
    finally:
        conn.close()


def get_recent_activity(limit: int = 50) -> list[dict]:
    """Fetch recent activity log entries with investor names."""
    conn = get_connection()
    rows = conn.execute(
        """SELECT al.*, i.full_name
           FROM activity_log al
           LEFT JOIN investors i ON al.investor_id = i.id
           ORDER BY al.timestamp DESC LIMIT ?""",
        (limit,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# --- Pipeline Stats ---

def get_pipeline_stats() -> dict:
    """Return a dict mapping each pipeline status to its investor count."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT status, COUNT(*) as count FROM investors GROUP BY status"
    ).fetchall()
    conn.close()
    return {row["status"]: row["count"] for row in rows}


# --- Discovered Investors ---

def get_discovered_investors(status: str | None = None) -> list[dict]:
    """Fetch discovered investors, optionally filtered by status."""
    conn = get_connection()
    if status:
        rows = conn.execute(
            "SELECT * FROM discovered_investors WHERE status = ? ORDER BY id",
            (status,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM discovered_investors ORDER BY id"
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_discovered_investor_by_name_org(name: str, organization: str) -> dict | None:
    """Find a discovered investor by name + organization combo."""
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM discovered_investors WHERE name = ? AND organization = ?",
        (name, organization or ""),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def update_discovered_investor(disc_id: int, **kwargs) -> None:
    """Update a discovered investor's fields by keyword arguments."""
    conn = get_connection()
    try:
        sets = ", ".join(f"{k} = ?" for k in kwargs)
        vals = list(kwargs.values()) + [disc_id]
        conn.execute(f"UPDATE discovered_investors SET {sets} WHERE id = ?", vals)
        conn.commit()
    finally:
        conn.close()


def get_discovery_stats() -> dict:
    """Return discovery pipeline stats by status."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT status, COUNT(*) as count FROM discovered_investors GROUP BY status"
    ).fetchall()
    total = conn.execute("SELECT COUNT(*) as c FROM discovered_investors").fetchone()
    by_source = conn.execute(
        "SELECT source, COUNT(*) as count FROM discovered_investors GROUP BY source ORDER BY count DESC"
    ).fetchall()
    conn.close()
    return {
        "total": total["c"] if total else 0,
        "by_status": {row["status"]: row["count"] for row in rows},
        "by_source": {row["source"]: row["count"] for row in by_source},
    }


# --- VC Firms ---

def add_vc_firm(
    name: str,
    website: str = "",
    team_page_url: str = "",
    firm_type: str = "vc",
    location: str = "",
    focus: str = "",
    source: str = "",
) -> int:
    """Insert a new VC firm or return existing ID if name already exists."""
    conn = get_connection()
    try:
        cur = conn.execute(
            """INSERT INTO vc_firms (name, website, team_page_url, type, location, focus, source)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (name, website, team_page_url, firm_type, location, focus, source),
        )
        conn.commit()
        return cur.lastrowid
    except sqlite3.IntegrityError:
        row = conn.execute("SELECT id FROM vc_firms WHERE name = ?", (name,)).fetchone()
        return row["id"]
    finally:
        conn.close()


def get_all_vc_firms(firm_type: str | None = None) -> list[dict]:
    """Fetch all VC firms, optionally filtered by type."""
    conn = get_connection()
    if firm_type:
        rows = conn.execute(
            "SELECT * FROM vc_firms WHERE type = ? ORDER BY name", (firm_type,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM vc_firms ORDER BY name").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_vc_firm(firm_id: int, **kwargs) -> None:
    """Update a VC firm's fields by keyword arguments."""
    conn = get_connection()
    try:
        sets = ", ".join(f"{k} = ?" for k in kwargs)
        vals = list(kwargs.values()) + [firm_id]
        conn.execute(f"UPDATE vc_firms SET {sets} WHERE id = ?", vals)
        conn.commit()
    finally:
        conn.close()


def get_vc_firm_by_name(name: str) -> dict | None:
    """Find a VC firm by name."""
    conn = get_connection()
    row = conn.execute("SELECT * FROM vc_firms WHERE name = ?", (name,)).fetchone()
    conn.close()
    return dict(row) if row else None
