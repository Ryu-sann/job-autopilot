"""取り込み → 重複確認 → 適合判定 → 状態更新。"""
from __future__ import annotations

import json
from typing import List

from .config import today
from .db import add_event, get_job, has_event, insert_job, jloads, update_job
from .dedupe import find_duplicate
from .scoring import FLAG_LABELS, FLAG_QUESTIONS, decide_status, evaluate


def import_jobs(conn, cfg, log, records) -> dict:
    res = {"added": 0, "skipped": 0}
    from .normalize import normalize_url
    for rec in records:
        if rec.pop("skip_if_seen", False):  # 公開ボード等: 取得済みの求人は静かに飛ばす
            nu = normalize_url(rec.get("url") or "")
            if conn.execute("SELECT 1 FROM jobs WHERE (normalized_url!='' AND normalized_url=?) OR (company=? AND job_id=? AND job_id!='')",
                            (nu, rec.get("company", ""), rec.get("job_id", ""))).fetchone():
                res["skipped"] += 1
                continue
        try:
            insert_job(conn, cfg, rec)
            res["added"] += 1
        except ValueError as e:
            res["skipped"] += 1
            log.warning("取り込みスキップ（%s）: %s", e, {k: rec.get(k) for k in ("company", "title", "url")})
    log.info("取り込み: %d 件追加 / %d 件スキップ", res["added"], res["skipped"])
    return res


def _questions_text(job, flags: List[str]) -> str:
    qs = [q.strip() for q in (job["application_questions"] or "").replace("\n", "|").split("|") if q.strip()]
    qs += [FLAG_QUESTIONS[f] for f in flags if f in FLAG_QUESTIONS]
    return " | ".join(dict.fromkeys(qs))


def screen_one(conn, cfg, log, row_id: int) -> str:
    """1件を判定して状態を更新。戻り値は新しい status。"""
    job = get_job(conn, row_id)
    update_job(conn, cfg, row_id, status="SCREENING")

    # 1) 重複確認（適合判定より先）
    dup = find_duplicate(conn, job)
    if dup and dup["kind"] == "exact":
        r = dup["row"]
        note = "Exact duplicate of #%d (%s) status=%s%s" % (
            r["id"], r["company"], r["status"], " — ALREADY APPLIED, re-application blocked" if dup["already_applied"] else "")
        update_job(conn, cfg, row_id, status="DUPLICATE", duplicate_of=r["id"], notes=_append(job["notes"], note),
                   review_flags="[]", score=None, match_reason="")
        add_event(conn, cfg, row_id, "status", "DUPLICATE: " + note)
        log.info("#%d → DUPLICATE (%s)", row_id, note)
        return "DUPLICATE"

    # 2) 適合判定
    from datetime import date as _d  # noqa
    result = evaluate({k: (job[k] or "") for k in job.keys()}, cfg, today(cfg))
    cleared = jloads(job["cleared_flags"])
    flags = list(result["flags"])
    if dup and dup["kind"] == "possible" and "possible_duplicate" not in cleared:
        flags.append("possible_duplicate")
    result["flags"] = flags
    status, unresolved = decide_status(result, cfg, cleared)
    if "possible_duplicate" in unresolved and status == "READY":
        status = "NEEDS_REVIEW"

    notes = job["notes"] or ""
    if dup and dup["kind"] == "possible":
        r = dup["row"]
        notes = _append(notes, "Possible duplicate of #%d (%s / %s) status=%s%s" % (
            r["id"], r["company"], r["title"], r["status"], " — ALREADY APPLIED" if dup["already_applied"] else ""))
    if result["hard_fails"]:
        notes = _append(notes, "Hard fail: " + "; ".join(result["hard_fails"]))

    update_job(
        conn, cfg, row_id, status=status, score=result["score"],
        score_breakdown=json.dumps(result["breakdown"]), match_reason=result["match_reason"],
        hard_fail_reasons=json.dumps(result["hard_fails"]), review_flags=json.dumps(unresolved),
        eligibility_questions=_questions_text(job, [f for f in flags if f not in cleared]), notes=notes,
        duplicate_of=(dup["row"]["id"] if dup and dup["kind"] == "possible" else None),
    )
    if status == "READY" and not has_event(conn, row_id, "candidate"):
        add_event(conn, cfg, row_id, "candidate", "score=%d" % result["score"])
    log.info("#%d %s / %s → %s (score %d%s%s)", row_id, job["company"], job["title"], status, result["score"],
             ", hard-fail" if result["hard_fails"] else "",
             ", flags=" + ",".join(unresolved) if unresolved else "")
    return status


def _append(old, new):
    return (old + " || " + new) if old else new


def screen_all_new(conn, cfg, log) -> dict:
    ids = [r["id"] for r in conn.execute("SELECT id FROM jobs WHERE status='NEW' ORDER BY id")]
    counts = {}
    for i in ids:
        s = screen_one(conn, cfg, log, i)
        counts[s] = counts.get(s, 0) + 1
    log.info("判定完了: %s", counts or "新規なし")
    return counts


def resolve(conn, cfg, log, row_id: int, clear: List[str], approve_all: bool = False, note: str = "") -> str:
    """人間が確認した要確認項目を解除して再判定する。ハード不適合・低スコアは解除できない。"""
    job = get_job(conn, row_id)
    if job is None:
        raise ValueError("ID %s が見つかりません" % row_id)
    if job["status"] != "NEEDS_REVIEW":
        raise ValueError("#%d は NEEDS_REVIEW ではありません（現在: %s）" % (row_id, job["status"]))
    if job["no_auto_resubmit"]:
        raise ValueError("#%d は送信結果不明のため解除できません。メール等で確認し mark-submitted か mark-failed を使ってください" % row_id)
    pending = jloads(job["review_flags"])
    to_clear = pending if approve_all else [f for f in clear if f in pending]
    unknown = [f for f in clear if f not in pending]
    if unknown and not approve_all:
        raise ValueError("未解決の項目にありません: %s（現在の項目: %s）" % (",".join(unknown), ",".join(pending)))
    cleared = list(dict.fromkeys(jloads(job["cleared_flags"]) + to_clear))
    notes = _append(job["notes"], "Human cleared: %s%s" % (",".join(to_clear), (" — " + note) if note else ""))
    update_job(conn, cfg, row_id, cleared_flags=json.dumps(cleared), notes=notes, status="NEW")
    add_event(conn, cfg, row_id, "status", "human cleared: " + ",".join(to_clear))
    return screen_one(conn, cfg, log, row_id)
