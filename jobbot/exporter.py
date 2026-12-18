from __future__ import annotations

import csv
from datetime import datetime

from .config import p

TRACKER_COLUMNS = [
    ("Row ID", "id"), ("Job ID", "job_id"), ("Company", "company"), ("Job Title", "title"), ("URL", "url"),
    ("Location", "location"), ("Start Date", "start_date"), ("Score", "score"), ("Match Reason", "match_reason"),
    ("Eligibility Questions", "eligibility_questions"), ("Status", "status"), ("Date Found", "date_found"),
    ("Date Queued", "date_queued"), ("Date Applied", "date_applied"),
    ("Submission Evidence", "submission_evidence"), ("Notes", "notes"),
]


def export_csv(conn, cfg, log) -> dict:
    """jobs_tracker.csv（管理表）と jobs_full.csv（全列）を出力。Excelで開ける UTF-8(BOM)。"""
    out_dir = p(cfg, "exports_dir")
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = conn.execute("SELECT * FROM jobs ORDER BY id").fetchall()
    tracker = out_dir / "jobs_tracker.csv"
    with open(tracker, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow([c for c, _ in TRACKER_COLUMNS])
        for r in rows:
            w.writerow([("" if r[k] is None else r[k]) for _, k in TRACKER_COLUMNS])
    full = out_dir / "jobs_full.csv"
    with open(full, "w", newline="", encoding="utf-8-sig") as f:
        if rows:
            w = csv.writer(f)
            w.writerow(rows[0].keys())
            for r in rows:
                w.writerow(["" if v is None else v for v in tuple(r)])
    events = out_dir / "events.csv"
    with open(events, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["event_id", "job_row_id", "event_type", "event_date", "detail", "is_test", "created_at"])
        for r in conn.execute("SELECT * FROM events ORDER BY id"):
            w.writerow(tuple(r))
    log.info("CSV出力: %s（%d件）", tracker, len(rows))
    return {"tracker": str(tracker), "full": str(full), "events": str(events), "rows": len(rows)}
