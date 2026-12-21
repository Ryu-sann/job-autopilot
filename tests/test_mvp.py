"""MVPのテスト。実行:  python3 -m unittest discover -s tests -v

本番データには触れません（一時フォルダに専用のDB・設定を作ります）。
"""
import copy
import json
import logging
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jobbot import applications, config as C, db, documents, exporter, pipeline  # noqa: E402
from jobbot.scoring import decide_status, evaluate  # noqa: E402
from jobbot.sources.manual_csv import ManualCsvSource  # noqa: E402

LOG = logging.getLogger("jobbot-test")
LOG.addHandler(logging.NullHandler())

GOOD_JD = dict(
    company="Good Co", title="Data Analyst - Japan Market (Entry-Level)", url="https://jobs.example.com/a/1?utm_source=x",
    job_id="G-1", location="Remote (US)",
    description="Entry-level role. Collect and analyze data, build reports and dashboards, communicate in Japanese and English. "
                "Documentation of procedures matters. Excel and Python used daily.",
    requirements="Bachelor's degree in Physics, Mathematics, Statistics or another quantitative field. Business-level Japanese and English. 0-2 years of experience.",
    start_date="January 2028", deadline="2028-01-15", date_found="2026-12-17",
    work_authorization="OPT and CPT students are welcome to apply.", application_questions="Earliest start date?")


class Base(unittest.TestCase):
    def setUp(self):
        os.environ["JOBBOT_TODAY"] = "2026-12-17"
        self.tmp = Path(tempfile.mkdtemp(prefix="jobbot_test_"))
        self.cfg = C.load_config()
        self.cfg["_root"] = str(self.tmp)
        self.cfg["test_mode"] = True
        self.cfg["thresholds"] = {"candidate": 75, "review": 50}   # 厳格モードを基準に検証
        self.cfg["auto_accept_flags"] = []
        shutil.copy(ROOT / "data" / "profile.json", self.tmp / "profile.json")
        self.cfg["paths"] = dict(self.cfg["paths"], profile="profile.json", db_test="t.db",
                                 exports_dir="exports", applications_dir="apps", logs_dir="logs")
        self.conn = db.connect(C.db_path(self.cfg))

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.tmp, ignore_errors=True)
        os.environ.pop("JOBBOT_TODAY", None)

    def add(self, **over):
        rec = dict(GOOD_JD)
        rec.update(over)
        return db.insert_job(self.conn, self.cfg, rec)

    def status(self, i):
        return db.get_job(self.conn, i)["status"]

    def ready_job(self, n):
        return self.add(company="Co %d" % n, job_id="J-%d" % n, url="https://jobs.example.com/j/%d" % n)


class TestScoring(Base):
    def test_sample_csv_three_jobs(self):
        recs = list(ManualCsvSource(ROOT / "input" / "sample_jobs.csv").fetch())
        pipeline.import_jobs(self.conn, self.cfg, LOG, recs)
        pipeline.screen_all_new(self.conn, self.cfg, LOG)
        self.assertEqual([self.status(1), self.status(2), self.status(3)], ["READY", "NEEDS_REVIEW", "REJECTED"])
        self.assertGreaterEqual(db.get_job(self.conn, 1)["score"], 75)

    def test_weights_sum_to_100(self):
        self.assertEqual(sum(self.cfg["weights"].values()), 100)
        r = evaluate(GOOD_JD, self.cfg, C.today(self.cfg))
        self.assertLessEqual(r["score"], 100)

    def test_thresholds(self):
        for score, expect in [(75, "READY"), (74, "NEEDS_REVIEW"), (50, "NEEDS_REVIEW"), (49, "REJECTED")]:
            st, _ = decide_status({"score": score, "hard_fails": [], "flags": []}, self.cfg, ["score_mid"] if score >= 75 else [])
            self.assertEqual(st, expect, score)

    def test_hard_fail_overrides_high_score(self):
        i = self.add(job_id="G-2", url="https://jobs.example.com/a/2", company="Cit Co",
                     requirements=GOOD_JD["requirements"] + " U.S. citizens only.")
        pipeline.screen_one(self.conn, self.cfg, LOG, i)
        row = db.get_job(self.conn, i)
        self.assertGreaterEqual(row["score"], 75)          # 点数は高いが
        self.assertEqual(row["status"], "REJECTED")         # 必須資格を満たさないので不適合

    def test_missing_info_goes_to_review_not_ready(self):
        # 開始日なし / 就労資格の記載なし
        i = self.add(start_date="", work_authorization="", company="Missing Co", job_id="M-1", url="https://jobs.example.com/m/1")
        pipeline.screen_one(self.conn, self.cfg, LOG, i)
        row = db.get_job(self.conn, i)
        self.assertEqual(row["status"], "NEEDS_REVIEW")
        flags = db.jloads(row["review_flags"])
        self.assertIn("start_date_missing", flags)
        self.assertIn("work_auth_unknown", flags)

    def test_sponsorship_restricted_needs_review(self):
        i = self.add(work_authorization="We are unable to provide visa sponsorship.", company="NoSp Co", job_id="S-1",
                     url="https://jobs.example.com/s/1")
        pipeline.screen_one(self.conn, self.cfg, LOG, i)
        self.assertEqual(self.status(i), "NEEDS_REVIEW")
        self.assertIn("sponsorship_restricted", db.jloads(db.get_job(self.conn, i)["review_flags"]))

    def test_start_date_too_early_rejected(self):
        i = self.add(start_date="June 2027", company="Early Co", job_id="E-1", url="https://jobs.example.com/e/1")
        pipeline.screen_one(self.conn, self.cfg, LOG, i)
        self.assertEqual(self.status(i), "REJECTED")

    def test_expired_deadline_rejected(self):
        i = self.add(deadline="2026-12-01", company="Old Co", job_id="O-1", url="https://jobs.example.com/o/1")
        pipeline.screen_one(self.conn, self.cfg, LOG, i)
        self.assertEqual(self.status(i), "REJECTED")

    def test_negated_and_soft_requirements_do_not_reject(self):
        base = GOOD_JD["requirements"]
        cases = ["No security clearance required.", "Master's degree preferred.", "2+ years of experience preferred.",
                 "Spanish is a plus."]
        for n, extra in enumerate(cases):
            i = self.add(requirements=base + " " + extra, company="Soft %d" % n, job_id="SF-%d" % n,
                         url="https://jobs.example.com/soft/%d" % n)
            pipeline.screen_one(self.conn, self.cfg, LOG, i)
            self.assertEqual(self.status(i), "READY", extra)

    def test_required_other_language_rejected(self):
        i = self.add(requirements=GOOD_JD["requirements"] + " Fluent Spanish required.", company="Es Co", job_id="L-1",
                     url="https://jobs.example.com/l/1")
        pipeline.screen_one(self.conn, self.cfg, LOG, i)
        self.assertEqual(self.status(i), "REJECTED")


class TestDuplicates(Base):
    def test_same_job_id_is_duplicate(self):
        a = self.add()
        b = self.add(url="https://other.example.com/zzz")  # 同じ会社・同じ求人ID
        pipeline.screen_one(self.conn, self.cfg, LOG, a)
        pipeline.screen_one(self.conn, self.cfg, LOG, b)
        self.assertEqual(self.status(a), "READY")
        self.assertEqual(self.status(b), "DUPLICATE")

    def test_same_normalized_url_is_duplicate(self):
        a = self.add()
        b = self.add(job_id="G-999", url="HTTPS://www.jobs.example.com/a/1/?utm_campaign=y#apply")
        pipeline.screen_one(self.conn, self.cfg, LOG, a)
        pipeline.screen_one(self.conn, self.cfg, LOG, b)
        self.assertEqual(self.status(b), "DUPLICATE")

    def test_company_title_location_is_held_for_review(self):
        a = self.add()
        b = self.add(job_id="G-555", url="https://jobs.example.com/new/555", company="GOOD CO., Inc.")
        pipeline.screen_one(self.conn, self.cfg, LOG, a)
        pipeline.screen_one(self.conn, self.cfg, LOG, b)
        self.assertEqual(self.status(b), "NEEDS_REVIEW")                      # 保留
        self.assertIn("possible_duplicate", db.jloads(db.get_job(self.conn, b)["review_flags"]))

    def test_reapplication_blocked_after_submit(self):
        a = self.add()
        pipeline.screen_one(self.conn, self.cfg, LOG, a)
        documents.generate_for_job(self.conn, self.cfg, LOG, a)
        applications.queue_ready(self.conn, self.cfg, LOG)
        applications.mark_submitted(self.conn, self.cfg, LOG, a, "Confirmation email 2026-12-17 10:32")
        b = self.add(url="https://jobs.example.com/a/1?ref=newsletter")      # 同じ求人が再掲載された
        pipeline.screen_one(self.conn, self.cfg, LOG, b)
        row = db.get_job(self.conn, b)
        self.assertEqual(row["status"], "DUPLICATE")
        self.assertIn("ALREADY APPLIED", row["notes"])

    def test_queue_time_guard_blocks_applied_lookalike(self):
        a = self.add()
        pipeline.screen_one(self.conn, self.cfg, LOG, a)
        documents.generate_for_job(self.conn, self.cfg, LOG, a)
        applications.queue_ready(self.conn, self.cfg, LOG)                    # a は QUEUED
        # 後から同じ会社・職種・勤務地の別IDの求人を、人間が「重複ではない」と誤って解除した想定
        b = self.add(job_id="G-777", url="https://jobs.example.com/zz/777")
        db.update_job(self.conn, self.cfg, b, cleared_flags=json.dumps(["possible_duplicate"]))
        pipeline.screen_one(self.conn, self.cfg, LOG, b)
        self.assertEqual(self.status(b), "READY")
        documents.generate_for_job(self.conn, self.cfg, LOG, b)
        res = applications.queue_ready(self.conn, self.cfg, LOG)
        self.assertEqual(res["queued"], [])                                   # 最終ガードで止まる
        self.assertEqual(self.status(b), "NEEDS_REVIEW")


class TestLimitsAndStats(Base):
    def _make_ready(self, n):
        ids = [self.ready_job(i) for i in range(1, n + 1)]
        pipeline.screen_all_new(self.conn, self.cfg, LOG)
        documents.generate_all_ready(self.conn, self.cfg, LOG)
        return ids

    def test_daily_limit_20(self):
        self._make_ready(25)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) c FROM jobs WHERE status='READY'").fetchone()["c"], 25)
        r1 = applications.queue_ready(self.conn, self.cfg, LOG)
        self.assertEqual(len(r1["queued"]), 20)
        self.assertTrue(r1["limit_hit"])
        r2 = applications.queue_ready(self.conn, self.cfg, LOG)               # 同日2回目は0件
        self.assertEqual(len(r2["queued"]), 0)
        s = applications.daily_stats(self.conn, self.cfg)
        self.assertEqual((s["candidates"], s["queued"], s["submitted"], s["failed"], s["remaining_slots"]), (25, 20, 0, 0, 0))
        # 翌日は残り5件
        os.environ["JOBBOT_TODAY"] = "2026-12-18"
        r3 = applications.queue_ready(self.conn, self.cfg, LOG)
        self.assertEqual(len(r3["queued"]), 5)
        self.assertEqual(applications.daily_stats(self.conn, self.cfg)["queued"], 5)

    def test_counts_are_separate_and_evidence_required(self):
        ids = self._make_ready(4)
        applications.queue_ready(self.conn, self.cfg, LOG)
        with self.assertRaises(ValueError):
            applications.mark_submitted(self.conn, self.cfg, LOG, ids[0], "   ")   # 証拠なしは不可
        applications.mark_submitted(self.conn, self.cfg, LOG, ids[0], "Confirmation page 'Application received'")
        applications.mark_failed(self.conn, self.cfg, LOG, ids[1], "form error")
        applications.mark_unknown(self.conn, self.cfg, LOG, ids[2], "page froze after Submit")
        s = applications.daily_stats(self.conn, self.cfg)
        self.assertEqual((s["candidates"], s["queued"], s["submitted"], s["failed"], s["unknown"]), (4, 4, 1, 1, 1))
        self.assertEqual(self.status(ids[0]), "SUBMITTED")
        self.assertEqual(self.status(ids[1]), "FAILED")
        self.assertEqual(self.status(ids[2]), "NEEDS_REVIEW")
        self.assertEqual(self.status(ids[3]), "QUEUED")                        # 未確認のまま SUBMITTED にならない

    def test_unknown_result_is_never_requeued_or_resolved(self):
        ids = self._make_ready(1)
        applications.queue_ready(self.conn, self.cfg, LOG)
        applications.mark_unknown(self.conn, self.cfg, LOG, ids[0], "no confirmation shown")
        row = db.get_job(self.conn, ids[0])
        self.assertEqual(row["no_auto_resubmit"], 1)
        with self.assertRaises(ValueError):
            pipeline.resolve(self.conn, self.cfg, LOG, ids[0], [], approve_all=True)
        os.environ["JOBBOT_TODAY"] = "2026-12-18"
        self.assertEqual(applications.queue_ready(self.conn, self.cfg, LOG)["queued"], [])
        # 人間が確認メールを見つけたら、証拠つきで SUBMITTED にできる
        applications.mark_submitted(self.conn, self.cfg, LOG, ids[0], "Found confirmation email 12/18")
        self.assertEqual(self.status(ids[0]), "SUBMITTED")

    def test_needs_review_never_queued_until_resolved(self):
        i = self.add(start_date="", work_authorization="", company="Rv Co", job_id="R-1", url="https://jobs.example.com/r/1")
        pipeline.screen_one(self.conn, self.cfg, LOG, i)
        self.assertEqual(applications.queue_ready(self.conn, self.cfg, LOG)["queued"], [])
        db.update_job(self.conn, self.cfg, i, start_date="January 2028", work_authorization="")
        pipeline.resolve(self.conn, self.cfg, LOG, i, ["work_auth_unknown"])
        self.assertEqual(self.status(i), "READY")                              # 人間が確認した項目だけ解除される
        documents.generate_for_job(self.conn, self.cfg, LOG, i)
        self.assertEqual(applications.queue_ready(self.conn, self.cfg, LOG)["queued"], [i])

    def test_cannot_queue_without_documents(self):
        i = self.ready_job(1)
        pipeline.screen_all_new(self.conn, self.cfg, LOG)
        res = applications.queue_ready(self.conn, self.cfg, LOG)               # docs 未生成
        self.assertEqual(res["queued"], [])
        self.assertEqual(len(res["blocked"]), 1)

    def test_export_has_required_columns(self):
        self._make_ready(2)
        out = exporter.export_csv(self.conn, self.cfg, LOG)
        with open(out["tracker"], encoding="utf-8-sig") as f:
            header = f.readline().strip().split(",")
        for col in ["Job ID", "Company", "Job Title", "URL", "Location", "Start Date", "Score", "Match Reason",
                    "Eligibility Questions", "Status", "Date Found", "Date Queued", "Date Applied",
                    "Submission Evidence", "Notes"]:
            self.assertIn(col, header)


class TestDocuments(Base):
    def test_documents_use_only_resume_facts(self):
        i = self.add()
        pipeline.screen_one(self.conn, self.cfg, LOG, i)
        r = documents.generate_for_job(self.conn, self.cfg, LOG, i)
        self.assertEqual(r["verdict"], "PASS")
        d = Path(r["dir"])
        for name in ("resume.md", "cover_letter.md", "intro_100w.txt", "form_answers.md", "claims_check.txt"):
            self.assertTrue((d / name).exists(), name)
        body = " ".join((d / n).read_text(encoding="utf-8") for n in ("resume.md", "cover_letter.md", "intro_100w.txt")).lower()
        self.assertNotIn("python", body)        # 履歴書にないスキルは書かない
        self.assertNotIn("excel", body)
        self.assertTrue(85 <= r["intro_words"] <= 115, r["intro_words"])
        form = (d / "form_answers.md").read_text(encoding="utf-8")
        self.assertIn("[HUMAN INPUT REQUIRED]", form)  # 就労資格・給与などは自動回答しない

    def test_claims_check_catches_fabrication(self):
        profile = C.load_profile(self.cfg)
        bad = {"cover_letter.md": "I have 3 years of experience with SQL and Tableau and I am a certified analyst.",
               "resume.md": "Interned for 6 months at a bank."}
        problems = documents.claims_check(profile, bad, allow_unverified=False)
        joined = " | ".join(problems)
        for needle in ("sql", "tableau", "certified", "3 years", "6 months"):
            self.assertIn(needle, joined.lower())

    def test_allow_unverified_flag_is_respected(self):
        profile = C.load_profile(self.cfg)
        text = {"resume.md": "Tools: Python, Excel"}
        self.assertTrue(documents.claims_check(profile, text, allow_unverified=False))
        self.assertFalse(documents.claims_check(profile, text, allow_unverified=True))

    def test_docs_not_generated_for_rejected(self):
        i = self.add(start_date="ASAP", company="Asap Co", job_id="A-1", url="https://jobs.example.com/asap/1")
        pipeline.screen_one(self.conn, self.cfg, LOG, i)
        with self.assertRaises(ValueError):
            documents.generate_for_job(self.conn, self.cfg, LOG, i)



class TestVolumeMode(Base):
    def test_auto_accept_flags_do_not_block_but_questions_stay(self):
        self.cfg["auto_accept_flags"] = ["start_date_missing", "work_auth_unknown", "graduation_unclear", "score_mid"]
        self.cfg["thresholds"] = {"candidate": 60, "review": 50}
        rec = dict(GOOD_JD, start_date="", work_authorization="", job_id="V1", url="https://ex.com/v1")
        rid = db.insert_job(self.conn, self.cfg, rec)
        st = pipeline.screen_one(self.conn, self.cfg, logging.getLogger("t"), rid)
        job = db.get_job(self.conn, rid)
        self.assertEqual(st, "READY")
        self.assertIn("Work authorization", job["eligibility_questions"])

    def test_hard_fail_still_rejected_in_volume_mode(self):
        self.cfg["auto_accept_flags"] = ["start_date_missing", "work_auth_unknown", "graduation_unclear", "score_mid"]
        rec = dict(GOOD_JD, requirements="US citizenship required. Security clearance required.", job_id="V2", url="https://ex.com/v2")
        rid = db.insert_job(self.conn, self.cfg, rec)
        self.assertEqual(pipeline.screen_one(self.conn, self.cfg, logging.getLogger("t"), rid), "REJECTED")

    def test_job_without_url_is_not_queued(self):
        rid = db.insert_job(self.conn, self.cfg, dict(GOOD_JD, job_id="V3", url=""))
        db.update_job(self.conn, self.cfg, rid, status="READY", docs_check="PASS", score=90)
        r = applications.queue_ready(self.conn, self.cfg, logging.getLogger("t"))
        self.assertEqual(r["queued"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
