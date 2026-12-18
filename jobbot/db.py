from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from . import STATUSES
from .config import now_str, today
from .normalize import auto_job_id, dedupe_key, normalize_url

_STATUS_CHECK = ",".join("'%s'" % s for s in STATUSES)

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,          -- 管理番号（コマンドで使うID）
    job_id TEXT,                                   -- 求人サイト上の求人ID
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT,
    normalized_url TEXT,
    location TEXT,
    description TEXT,
    requirements TEXT,
    start_date TEXT,
    deadline TEXT,
    date_found TEXT,
    work_authorization TEXT,                       -- 求人側の就労資格/スポンサー記載（手入力可）
    application_questions TEXT,                    -- 求人が聞いてくる質問（| 区切り）
    source TEXT,
    status TEXT NOT NULL DEFAULT 'NEW' CHECK (status IN (%s)),
    score INTEGER,
    score_breakdown TEXT,                          -- JSON
    match_reason TEXT,
    eligibility_questions TEXT,
    hard_fail_reasons TEXT,                        -- JSON list
    review_flags TEXT,                             -- JSON list（未解決の要確認項目）
    cleared_flags TEXT,                            -- JSON list（人間が確認済みにした項目）
    date_queued TEXT,
    date_applied TEXT,
    submission_evidence TEXT,
    notes TEXT,
    duplicate_of INTEGER,
    dedupe_key TEXT,
    no_auto_resubmit INTEGER NOT NULL DEFAULT 0,   -- 結果不明のとき1。再応募・自動キュー禁止
    docs_path TEXT,
    docs_check TEXT,                               -- PASS / FAIL
    created_at TEXT,
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_url ON jobs(normalized_url);
CREATE INDEX IF NOT EXISTS idx_jobs_key ON jobs(dedupe_key);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_row_id INTEGER NOT NULL,
    event_type TEXT NOT NULL,      -- candidate / queued / submitted / failed / unknown / status
    event_date TEXT NOT NULL,
    detail TEXT,
    is_test INTEGER NOT NULL DEFAULT 0,
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_date ON events(event_date, event_type);
""" % _STATUS_CHECK


def connect(path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def jloads(s, default=None):
    if not s:
        return [] if default is None else default
    try:
        return json.loads(s)
    except Exception:
        return [] if default is None else default


def insert_job(conn, cfg, rec: dict) -> int:
    """canonical dict から NEW 状態で登録。会社名・職種が無い場合は ValueError。"""
    company = (rec.get("company") or "").strip()
    title = (rec.get("title") or "").strip()
    if not company or not title:
        raise ValueError("company と title は必須です")
    url = (rec.get("url") or "").strip()
    location = (rec.get("location") or "").strip()
    job_id = (rec.get("job_id") or "").strip() or auto_job_id(url, company, title, location)
    now = now_str(cfg)
    cur = conn.execute(
        """INSERT INTO jobs (job_id, company, title, url, normalized_url, location, description,
           requirements, start_date, deadline, date_found, work_authorization, application_questions,
           source, status, dedupe_key, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (job_id, company, title, url, normalize_url(url), location,
         rec.get("description", ""), rec.get("requirements", ""),
         (rec.get("start_date") or "").strip(), (rec.get("deadline") or "").strip(),
         (rec.get("date_found") or "").strip() or today(cfg).isoformat(),
         rec.get("work_authorization", ""), rec.get("application_questions", ""),
         rec.get("source", "manual"), "NEW", dedupe_key(company, title, location), now, now),
    )
    conn.commit()
    return cur.lastrowid


def get_job(conn, row_id: int):
    return conn.execute("SELECT * FROM jobs WHERE id=?", (row_id,)).fetchone()


def update_job(conn, cfg, row_id: int, **fields):
    fields["updated_at"] = now_str(cfg)
    cols = ", ".join("%s=?" % k for k in fields)
    conn.execute("UPDATE jobs SET %s WHERE id=?" % cols, list(fields.values()) + [row_id])
    conn.commit()


def add_event(conn, cfg, row_id: int, event_type: str, detail: str = ""):
    conn.execute(
        "INSERT INTO events (job_row_id, event_type, event_date, detail, is_test, created_at) VALUES (?,?,?,?,?,?)",
        (row_id, event_type, today(cfg).isoformat(), detail,
         1 if cfg.get("test_mode", True) else 0, now_str(cfg)),
    )
    conn.commit()


def has_event(conn, row_id: int, event_type: str) -> bool:
    r = conn.execute("SELECT 1 FROM events WHERE job_row_id=? AND event_type=? LIMIT 1",
                     (row_id, event_type)).fetchone()
    return r is not None
