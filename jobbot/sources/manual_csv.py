"""手入力CSV（Excelで編集可）から求人を読み込むソース。英語・日本語どちらの列名でも可。"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Dict, Iterable

from .base import JobSource

ALIASES = {
    "company": ["company", "company_name", "employer", "会社名"],
    "title": ["title", "job_title", "position", "職種"],
    "url": ["url", "job_url", "link", "求人url", "求人URL"],
    "job_id": ["job_id", "id", "requisition_id", "req_id", "求人id", "求人ID"],
    "location": ["location", "勤務地"],
    "description": ["description", "job_description", "求人内容"],
    "requirements": ["requirements", "qualifications", "応募条件"],
    "start_date": ["start_date", "勤務開始日"],
    "deadline": ["deadline", "application_deadline", "募集期限"],
    "date_found": ["date_found", "date_collected", "情報取得日"],
    "work_authorization": ["work_authorization", "visa", "sponsorship", "就労資格"],
    "application_questions": ["application_questions", "questions", "eligibility_questions", "応募時の質問"],
}


def _key(s: str) -> str:
    return (s or "").strip().lower().replace(" ", "_").replace("-", "_")


_LOOKUP = {_key(a): canon for canon, al in ALIASES.items() for a in al}


class ManualCsvSource(JobSource):
    name = "manual_csv"

    def __init__(self, path):
        self.path = Path(path)

    def fetch(self) -> Iterable[Dict]:
        if not self.path.exists():
            return []
        rows = []
        with open(self.path, newline="", encoding="utf-8-sig") as f:
            for raw in csv.DictReader(f):
                rec = {"source": "manual_csv"}
                for k, v in raw.items():
                    canon = _LOOKUP.get(_key(k or ""))
                    if canon and v is not None:
                        rec[canon] = v.strip()
                if any(rec.get(c) for c in ("company", "title", "url")):
                    rows.append(rec)
        return rows
