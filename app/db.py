"""SQLite persistence.

One table: `projects`. Each project has its own row and its own JSON blobs for
each stage's state. This guarantees no state bleed between projects.
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterator

DB_PATH = os.environ.get("MI_DB_PATH", "data/app.db")


SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL UNIQUE,
    created_at      TEXT NOT NULL,
    current_stage   INTEGER NOT NULL DEFAULT 1,
    approved_stages TEXT NOT NULL DEFAULT '[]',    -- JSON list of ints
    transcript      TEXT,
    stage1          TEXT,                          -- JSON: extracted requirements
    stage2          TEXT,                          -- JSON: clarification Q&A
    stage3          TEXT,                          -- JSON: SoW + revision history
    stage4          TEXT,                          -- JSON: tasks + sprints
    stage5          TEXT,                          -- JSON: Jira push results
    jira_config     TEXT                           -- JSON: {domain, email, token, project_key}
);
"""


def _ensure_dir() -> None:
    d = os.path.dirname(DB_PATH)
    if d:
        os.makedirs(d, exist_ok=True)


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    _ensure_dir()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(SCHEMA)


# ---------- Project CRUD ----------

def list_projects() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, name, created_at, current_stage FROM projects ORDER BY created_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def create_project(name: str) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO projects (name, created_at) VALUES (?, ?)",
            (name, datetime.utcnow().isoformat()),
        )
        return cur.lastrowid


def delete_project(project_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))


def get_project(project_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
    if not row:
        return None
    out = dict(row)
    # Deserialize JSON columns
    out["approved_stages"] = json.loads(out.get("approved_stages") or "[]")
    for key in ("stage1", "stage2", "stage3", "stage4", "stage5", "jira_config"):
        if out.get(key):
            try:
                out[key] = json.loads(out[key])
            except (json.JSONDecodeError, TypeError):
                out[key] = None
        else:
            out[key] = None
    return out


# ---------- Stage state ----------

def save_stage(project_id: int, stage: int, data: dict[str, Any]) -> None:
    col = f"stage{stage}"
    with get_conn() as conn:
        conn.execute(
            f"UPDATE projects SET {col} = ? WHERE id = ?",
            (json.dumps(data), project_id),
        )


def save_transcript(project_id: int, transcript: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE projects SET transcript = ? WHERE id = ?",
            (transcript, project_id),
        )


def approve_stage(project_id: int, stage: int) -> None:
    proj = get_project(project_id)
    if not proj:
        return
    approved = set(proj["approved_stages"])
    approved.add(stage)
    next_stage = max(proj["current_stage"], stage + 1)
    with get_conn() as conn:
        conn.execute(
            "UPDATE projects SET approved_stages = ?, current_stage = ? WHERE id = ?",
            (json.dumps(sorted(approved)), next_stage, project_id),
        )


def unapprove_stage(project_id: int, stage: int) -> None:
    """Roll back approval for a stage (and all later stages)."""
    proj = get_project(project_id)
    if not proj:
        return
    approved = sorted(s for s in proj["approved_stages"] if s < stage)
    current = min(proj["current_stage"], stage)
    with get_conn() as conn:
        conn.execute(
            "UPDATE projects SET approved_stages = ?, current_stage = ? WHERE id = ?",
            (json.dumps(approved), current, project_id),
        )


def save_jira_config(project_id: int, config: dict[str, Any]) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE projects SET jira_config = ? WHERE id = ?",
            (json.dumps(config), project_id),
        )
