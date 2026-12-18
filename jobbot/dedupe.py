"""重複検知。

 exact    : 同じ会社の同じ求人ID、または正規化URLが同じ  → DUPLICATE（自動で止める）
 possible : 会社+職種+勤務地が同じ、または 同社・同勤務地で職種がほぼ同じ → NEEDS_REVIEW（保留）
"""
from __future__ import annotations

from difflib import SequenceMatcher
from typing import Optional

from . import APPLIED_STATES
from .normalize import norm_company, norm_location, norm_title


def _same_posting_id(a, b) -> bool:
    ia, ib = (a["job_id"] or "").strip().lower(), (b["job_id"] or "").strip().lower()
    return bool(ia) and ia == ib and norm_company(a["company"]) == norm_company(b["company"])


def compare(a, b) -> Optional[str]:
    """2つの求人行を比べて 'exact' / 'possible' / None を返す。"""
    if a["normalized_url"] and a["normalized_url"] == b["normalized_url"]:
        return "exact"
    if _same_posting_id(a, b):
        return "exact"
    if a["dedupe_key"] and a["dedupe_key"] == b["dedupe_key"]:
        return "possible"
    if (norm_company(a["company"]) == norm_company(b["company"])
            and norm_location(a["location"]) == norm_location(b["location"])):
        ratio = SequenceMatcher(None, norm_title(a["title"]), norm_title(b["title"])).ratio()
        if ratio >= 0.9:
            return "possible"
    return None


def find_duplicate(conn, job) -> Optional[dict]:
    """job より前に登録された（かつ DUPLICATE ではない）求人と照合する。"""
    rows = conn.execute(
        "SELECT * FROM jobs WHERE id < ? AND status != 'DUPLICATE' ORDER BY id", (job["id"],)
    ).fetchall()
    best = None
    for r in rows:
        kind = compare(job, r)
        if not kind:
            continue
        hit = {"kind": kind, "row": r, "already_applied": r["status"] in APPLIED_STATES}
        if kind == "exact":
            return hit
        best = best or hit
    return best


def applied_conflict(conn, job) -> Optional[dict]:
    """キュー投入直前の最終確認：他に応募済み/応募中の同一・類似求人が無いか。"""
    marks = ",".join("'%s'" % s for s in APPLIED_STATES)
    rows = conn.execute(
        "SELECT * FROM jobs WHERE id != ? AND status IN (%s)" % marks, (job["id"],)
    ).fetchall()
    for r in rows:
        kind = compare(job, r)
        if kind:
            return {"kind": kind, "row": r}
    return None
