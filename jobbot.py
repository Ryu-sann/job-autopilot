#!/usr/bin/env python3
"""job_autopilot — 求人管理・適合判定・応募書類生成（MVP / テストモード）

使い方は README.md を参照。迷ったら:  python3 jobbot.py --help
"""
from __future__ import annotations

import argparse
import sys

from jobbot import applications, config as C, db, documents, exporter, pipeline
from jobbot.logger import get_logger
from jobbot.scoring import FLAG_LABELS
from jobbot.sources import enabled_sources


def _ctx(args):
    C.load_env()
    cfg = C.load_config(args.config)
    log = get_logger(cfg)
    conn = db.connect(C.db_path(cfg))
    return cfg, log, conn


def _banner(cfg, log):
    if cfg.get("test_mode", True):
        log.info("【テストモード】外部サイトへは何も送信しません（DB: %s）", C.db_path(cfg).name)
    else:
        log.info("【本番モード】DB: %s — それでも応募の送信は人間が行います", C.db_path(cfg).name)


def cmd_init(a):
    cfg, log, conn = _ctx(a)
    _banner(cfg, log)
    inp = C.p(cfg, "jobs_input_csv")
    if not inp.exists():
        inp.parent.mkdir(parents=True, exist_ok=True)
        tmpl = inp.parent / "jobs_template.csv"
        inp.write_text(tmpl.read_text(encoding="utf-8-sig") if tmpl.exists() else "", encoding="utf-8")
        log.info("入力用CSVを作成: %s", inp)
    log.info("初期化OK。DB=%s / プロフィール=%s", C.db_path(cfg), C.p(cfg, "profile"))



def _import_configured_sources(conn, cfg, log) -> int:
    """設定済みソースを取り込み、取り込んだCSVは input/archive/ へ退避して空のテンプレートに戻す
    （同じ行を毎日再取り込みして DUPLICATE が増えるのを防ぐ）。"""
    import shutil
    from datetime import datetime
    from pathlib import Path
    total = 0
    for s in enabled_sources(cfg):
        rows = list(s.fetch())
        total += pipeline.import_jobs(conn, cfg, log, rows)["added"]
        path = getattr(s, "path", None)
        if rows and path and Path(path).exists():
            arch = Path(path).parent / "archive"
            arch.mkdir(exist_ok=True)
            dest = arch / ("jobs_%s.csv" % datetime.now().strftime("%Y%m%d_%H%M%S"))
            shutil.move(str(path), str(dest))
            tmpl = Path(path).parent / "jobs_template.csv"
            Path(path).write_text(tmpl.read_text(encoding="utf-8-sig") if tmpl.exists() else "", encoding="utf-8-sig")
            log.info("取り込み済みCSVを退避: %s", dest.name)
    return total


def cmd_import(a):
    cfg, log, conn = _ctx(a)
    _banner(cfg, log)
    if a.path:
        from jobbot.sources.manual_csv import ManualCsvSource
        total = pipeline.import_jobs(conn, cfg, log, list(ManualCsvSource(a.path).fetch()))["added"]
    else:
        total = _import_configured_sources(conn, cfg, log)
    log.info("取り込み合計: %d 件", total)


def cmd_screen(a):
    cfg, log, conn = _ctx(a)
    _banner(cfg, log)
    pipeline.screen_all_new(conn, cfg, log)


def _row_line(r):
    return "#%-3d %-12s %-4s %-28.28s %-34.34s %s" % (
        r["id"], r["status"], ("-" if r["score"] is None else r["score"]), r["company"], r["title"],
        r["location"] or "")


def cmd_list(a):
    cfg, log, conn = _ctx(a)
    q, args = "SELECT * FROM jobs", []
    if a.status:
        q += " WHERE status=?"
        args.append(a.status.upper())
    for r in conn.execute(q + " ORDER BY id", args):
        print(_row_line(r))


def cmd_show(a):
    cfg, log, conn = _ctx(a)
    r = db.get_job(conn, a.id)
    if not r:
        sys.exit("ID %d が見つかりません" % a.id)
    for k in r.keys():
        if k in ("description", "requirements") and r[k]:
            print("%-22s %s" % (k, r[k][:300].replace("\n", " ") + ("…" if len(r[k]) > 300 else "")))
        else:
            print("%-22s %s" % (k, r[k]))


def cmd_review(a):
    cfg, log, conn = _ctx(a)
    rows = conn.execute("SELECT * FROM jobs WHERE status='NEEDS_REVIEW' ORDER BY score DESC, id").fetchall()
    if not rows:
        print("要確認の求人はありません。")
        return
    for r in rows:
        print(_row_line(r))
        for f in db.jloads(r["review_flags"]):
            print("      ・[%s] %s" % (f, FLAG_LABELS.get(f, f)))
        print("      URL: %s" % r["url"])
    print("\n確認が済んだら:  python3 jobbot.py resolve ID --clear 項目名[,項目名]   （全部OKなら --all）")


def cmd_resolve(a):
    cfg, log, conn = _ctx(a)
    clear = [x for x in (a.clear or "").split(",") if x]
    if not clear and not a.all:
        sys.exit("--clear 項目名 か --all を指定してください（項目名は review で表示）")
    try:
        s = pipeline.resolve(conn, cfg, log, a.id, clear, a.all, a.note or "")
    except ValueError as e:
        sys.exit(str(e))
    print("#%d → %s" % (a.id, s))


def cmd_docs(a):
    cfg, log, conn = _ctx(a)
    _banner(cfg, log)
    try:
        if a.id:
            documents.generate_for_job(conn, cfg, log, a.id, force=a.force)
        else:
            n = documents.generate_all_ready(conn, cfg, log)
            log.info("書類生成: %d 件", n)
    except ValueError as e:
        sys.exit(str(e))


def cmd_queue(a):
    cfg, log, conn = _ctx(a)
    _banner(cfg, log)
    r = applications.queue_ready(conn, cfg, log, a.max)
    log.info("キュー追加: %d 件 / 除外: %d 件 / 上限で見送り: %d 件", len(r["queued"]), len(r["blocked"]), r["left_ready"])
    if r["limit_hit"]:
        log.info("本日の上限（%d件）に達しました。残りは明日以降です。", cfg["daily_application_limit"])


def _wrap(fn):
    def inner(a):
        cfg, log, conn = _ctx(a)
        try:
            fn(a, conn, cfg, log)
        except ValueError as e:
            sys.exit(str(e))
    return inner


cmd_mark_submitted = _wrap(lambda a, conn, cfg, log: applications.mark_submitted(conn, cfg, log, a.id, a.evidence))
cmd_mark_failed = _wrap(lambda a, conn, cfg, log: applications.mark_failed(conn, cfg, log, a.id, a.reason))
cmd_mark_unknown = _wrap(lambda a, conn, cfg, log: applications.mark_unknown(conn, cfg, log, a.id, a.note))
cmd_advance = _wrap(lambda a, conn, cfg, log: applications.advance(conn, cfg, log, a.id, a.status.upper()))


def cmd_stats(a):
    cfg, log, conn = _ctx(a)
    print(applications.format_stats(applications.daily_stats(conn, cfg, a.date)))


def cmd_export(a):
    cfg, log, conn = _ctx(a)
    exporter.export_csv(conn, cfg, log)


def cmd_daily(a):
    """毎日の一括実行: 取り込み → 判定 → 書類 → キュー → 集計 → CSV"""
    cfg, log, conn = _ctx(a)
    _banner(cfg, log)
    _import_configured_sources(conn, cfg, log)
    pipeline.screen_all_new(conn, cfg, log)
    documents.generate_all_ready(conn, cfg, log)
    r = applications.queue_ready(conn, cfg, log)
    log.info("キュー追加: %d 件", len(r["queued"]))
    print()
    print(applications.format_stats(applications.daily_stats(conn, cfg)))
    exporter.export_csv(conn, cfg, log)
    n_review = conn.execute("SELECT COUNT(*) c FROM jobs WHERE status='NEEDS_REVIEW'").fetchone()["c"]
    n_q = conn.execute("SELECT COUNT(*) c FROM jobs WHERE status='QUEUED'").fetchone()["c"]
    print("\nあなたの作業: 要確認 %d 件（review）／ 応募待ち %d 件（data/applications の書類で手動応募 → mark-submitted）" % (n_review, n_q))


def cmd_demo(a):
    """同梱の架空サンプル求人3件でテストモードの動作を確認する。"""
    from pathlib import Path
    cfg, log, conn = _ctx(a)
    if not cfg.get("test_mode", True):
        sys.exit("demo は test_mode=true のときだけ実行できます（本番DBを汚さないため）")
    _banner(cfg, log)
    from jobbot.sources.manual_csv import ManualCsvSource
    sample = Path(cfg["_root"]) / "input" / "sample_jobs.csv"
    pipeline.import_jobs(conn, cfg, log, list(ManualCsvSource(sample).fetch()))
    pipeline.screen_all_new(conn, cfg, log)
    documents.generate_all_ready(conn, cfg, log)
    print()
    for r in conn.execute("SELECT * FROM jobs ORDER BY id"):
        print(_row_line(r))
    print()
    print(applications.format_stats(applications.daily_stats(conn, cfg)))
    exporter.export_csv(conn, cfg, log)


def build_parser():
    ap = argparse.ArgumentParser(description="求人管理・適合判定・応募書類生成（MVP）")
    ap.add_argument("--config", default=None, help="config.json のパス（通常は不要）")
    sp = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        s = sp.add_parser(name, help=help_)
        s.set_defaults(func=fn)
        return s

    add("init", cmd_init, "初期化（DBと入力CSVを作る）")
    s = add("import", cmd_import, "求人CSVを取り込む（既定: input/jobs.csv）")
    s.add_argument("path", nargs="?")
    add("screen", cmd_screen, "NEWの求人を重複確認→適合判定")
    s = add("list", cmd_list, "求人一覧")
    s.add_argument("--status")
    s = add("show", cmd_show, "1件の詳細")
    s.add_argument("id", type=int)
    add("review", cmd_review, "要確認(NEEDS_REVIEW)の一覧と確認項目")
    s = add("resolve", cmd_resolve, "確認済みの項目を解除して再判定")
    s.add_argument("id", type=int)
    s.add_argument("--clear")
    s.add_argument("--all", action="store_true")
    s.add_argument("--note")
    s = add("docs", cmd_docs, "応募書類を作る（READYのみ。IDなしで全READY）")
    s.add_argument("id", type=int, nargs="?")
    s.add_argument("--force", action="store_true", help="READY以外でも確認用に作る")
    s = add("queue", cmd_queue, "READYを1日の上限までキューへ")
    s.add_argument("--max", type=int)
    s = add("mark-submitted", cmd_mark_submitted, "手動応募が完了した求人を記録（証拠必須）")
    s.add_argument("id", type=int)
    s.add_argument("--evidence", required=True, help="送信完了画面/確認メールの内容（例: 'Confirmation email 12/17 10:32'）")
    s = add("mark-failed", cmd_mark_failed, "応募に失敗した求人を記録")
    s.add_argument("id", type=int)
    s.add_argument("--reason", default="")
    s = add("mark-unknown", cmd_mark_unknown, "送信したか不明（再送禁止にする）")
    s.add_argument("id", type=int)
    s.add_argument("--note", default="")
    s = add("advance", cmd_advance, "SUBMITTED → INTERVIEW / OFFER")
    s.add_argument("id", type=int)
    s.add_argument("status", choices=["INTERVIEW", "OFFER", "interview", "offer"])
    s = add("stats", cmd_stats, "日次集計")
    s.add_argument("--date")
    add("export", cmd_export, "CSVを data/exports/ に出力")
    add("daily", cmd_daily, "毎日の一括実行（取り込み→判定→書類→キュー→集計→CSV）")
    add("demo", cmd_demo, "架空サンプル3件でテストモードを試す")
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    a.func(a)


if __name__ == "__main__":
    main()
