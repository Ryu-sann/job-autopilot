"""応募キュー・日次上限・結果記録・集計。

重要:
  * このシステムは外部サイトへ自動送信しません。QUEUED は「人間が応募する順番待ち」です。
  * SUBMITTED は人間が mark-submitted で『証拠』を添えたときだけ記録されます。
  * 結果不明は no_auto_resubmit=1 にして再キュー・再応募を禁止します。
"""
from __future__ import annotations

from typing import Dict, List

from .config import today
from .db import add_event, get_job, jloads, update_job
from .dedupe import applied_conflict


def queued_today(conn, cfg) -> int:
    r = conn.execute("SELECT COUNT(*) c FROM events WHERE event_type='queued' AND event_date=?",
                     (today(cfg).isoformat(),)).fetchone()
    return r["c"]


def remaining_today(conn, cfg) -> int:
    return max(0, int(cfg["daily_application_limit"]) - queued_today(conn, cfg))


def queue_ready(conn, cfg, log, max_n: int = None, ids: List[int] = None) -> Dict:
    """READY をスコア順に、1日の上限までキューへ。上限・重複・書類未生成は除外。"""
    remaining = remaining_today(conn, cfg)
    if max_n is not None:
        remaining = min(remaining, max_n)
    q = "SELECT * FROM jobs WHERE status='READY' AND no_auto_resubmit=0"
    args: list = []
    if ids:
        q += " AND id IN (%s)" % ",".join("?" * len(ids))
        args += ids
    q += " ORDER BY score DESC, date_found ASC, id ASC"
    ready = conn.execute(q, args).fetchall()
    out = {"queued": [], "blocked": [], "left_ready": 0, "limit_hit": False}
    for job in ready:
        if remaining <= 0:
            out["limit_hit"] = True
            out["left_ready"] += 1
            continue
        reason = None
        if not (job["url"] or "").strip():
            reason = "求人URLがない（本人が応募ページを開けない）"
        elif job["docs_check"] != "PASS":
            reason = "応募書類が未生成または検査未通過（docs を実行）"
        else:
            conflict = applied_conflict(conn, job)
            if conflict:
                reason = "応募済み/応募中の求人 #%d と重複（%s）" % (conflict["row"]["id"], conflict["kind"])
        if reason:
            out["blocked"].append((job["id"], reason))
            log.warning("#%d キュー追加せず: %s", job["id"], reason)
            if reason.startswith("応募済み"):
                update_job(conn, cfg, job["id"], status="NEEDS_REVIEW",
                           review_flags='["possible_duplicate"]',
                           notes=((job["notes"] + " || ") if job["notes"] else "") + "Blocked at queue time: " + reason)
            continue
        update_job(conn, cfg, job["id"], status="QUEUED", date_queued=today(cfg).isoformat())
        add_event(conn, cfg, job["id"], "queued", "score=%s" % job["score"])
        out["queued"].append(job["id"])
        remaining -= 1
        log.info("#%d QUEUED: %s / %s", job["id"], job["company"], job["title"])
    return out


def mark_submitted(conn, cfg, log, row_id: int, evidence: str):
    job = get_job(conn, row_id)
    evidence = (evidence or "").strip()
    if job is None:
        raise ValueError("ID %s が見つかりません" % row_id)
    if not evidence:
        raise ValueError("証拠（送信完了画面の説明・確認メールの件名/日時・スクリーンショットのファイル名など）が必須です")
    allowed = job["status"] == "QUEUED" or (job["status"] == "NEEDS_REVIEW" and job["no_auto_resubmit"])
    if not allowed:
        raise ValueError("#%d は QUEUED ではありません（現在: %s）" % (row_id, job["status"]))
    update_job(conn, cfg, row_id, status="SUBMITTED", date_applied=today(cfg).isoformat(),
               submission_evidence=evidence, no_auto_resubmit=0)
    add_event(conn, cfg, row_id, "submitted", evidence)
    log.info("#%d SUBMITTED（証拠: %s）", row_id, evidence[:80])


def mark_failed(conn, cfg, log, row_id: int, reason: str):
    job = get_job(conn, row_id)
    if job is None or job["status"] not in ("QUEUED", "READY"):
        raise ValueError("#%s は QUEUED/READY ではありません" % row_id)
    update_job(conn, cfg, row_id, status="FAILED",
               notes=((job["notes"] + " || ") if job["notes"] else "") + "Failed: " + (reason or "unspecified"))
    add_event(conn, cfg, row_id, "failed", reason or "")
    log.info("#%d FAILED: %s", row_id, reason)


def mark_unknown(conn, cfg, log, row_id: int, note: str):
    """送信したか不明。自動再送・再キューを禁止し、人間の確認へ回す。"""
    job = get_job(conn, row_id)
    if job is None or job["status"] != "QUEUED":
        raise ValueError("#%s は QUEUED ではありません" % row_id)
    update_job(conn, cfg, row_id, status="NEEDS_REVIEW", no_auto_resubmit=1,
               review_flags='["result_unknown"]',
               notes=((job["notes"] + " || ") if job["notes"] else "")
               + "Result UNKNOWN — do not resend. Check confirmation email/site. " + (note or ""))
    add_event(conn, cfg, row_id, "unknown", note or "")
    log.warning("#%d 送信結果不明 → 再送禁止で NEEDS_REVIEW", row_id)


def advance(conn, cfg, log, row_id: int, new_status: str):
    job = get_job(conn, row_id)
    if new_status not in ("INTERVIEW", "OFFER"):
        raise ValueError("INTERVIEW か OFFER のみ指定できます")
    if job is None or job["status"] not in ("SUBMITTED", "INTERVIEW"):
        raise ValueError("#%s は SUBMITTED/INTERVIEW ではありません" % row_id)
    update_job(conn, cfg, row_id, status=new_status)
    add_event(conn, cfg, row_id, "status", new_status)


def daily_stats(conn, cfg, date_str: str = None) -> Dict:
    d = date_str or today(cfg).isoformat()
    counts = {t: 0 for t in ("candidate", "queued", "submitted", "failed", "unknown")}
    for r in conn.execute("SELECT event_type, COUNT(*) c FROM events WHERE event_date=? GROUP BY event_type", (d,)):
        if r["event_type"] in counts:
            counts[r["event_type"]] = r["c"]
    by_status = {r["status"]: r["c"] for r in conn.execute("SELECT status, COUNT(*) c FROM jobs GROUP BY status")}
    limit = int(cfg["daily_application_limit"])
    return {
        "date": d,
        "test_mode": bool(cfg.get("test_mode", True)),
        "candidates": counts["candidate"],        # 応募候補数（その日 READY になった件数）
        "queued": counts["queued"],               # 応募キュー追加数
        "submitted": counts["submitted"],         # 実際の応募成功数（証拠あり）
        "failed": counts["failed"],               # 応募失敗数
        "unknown": counts["unknown"],             # 結果不明（再送禁止）
        "daily_limit": limit,
        "remaining_slots": max(0, limit - counts["queued"]) if d == today(cfg).isoformat() else None,
        "by_status": by_status,
    }


def format_stats(s: Dict) -> str:
    lines = [
        "=== %s の集計 %s===" % (s["date"], "【テストモード】" if s["test_mode"] else ""),
        "応募候補数      : %d" % s["candidates"],
        "キュー追加数    : %d / 上限 %d" % (s["queued"], s["daily_limit"]),
        "応募成功数      : %d  （証拠が記録されたもののみ）" % s["submitted"],
        "応募失敗数      : %d" % s["failed"],
        "結果不明        : %d  （再送禁止・要確認）" % s["unknown"],
    ]
    if s["remaining_slots"] is not None:
        lines.append("本日の残り枠    : %d" % s["remaining_slots"])
    lines.append("状態別 件数     : " + (", ".join("%s=%d" % kv for kv in sorted(s["by_status"].items())) or "なし"))
    return "\n".join(lines)
