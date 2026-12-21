"""キー不要の公開求人API（The Muse / Remotive）から求人を取得する。

- 公開されているJSON APIのみ。ログイン・スクレイピング・CAPTCHA回避はしない。
- Remotive は利用規約で呼び出し頻度が制限されている（1日数回まで）ので、1回の実行で各カテゴリ1回だけ。
- 取得済みの求人は import 時に静かにスキップされる（skip_if_seen）。
"""
from __future__ import annotations

import re
from html import unescape
from typing import Dict, Iterable, List

from .base import JobSource
from .public_boards import _get_json


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", unescape(html or ""))).strip()


class OpenApisSource(JobSource):
    name = "open_apis"

    def __init__(self, opts: dict, keywords: List[str], log=None):
        self.pages = int(opts.get("themuse_pages", 3))
        self.categories = list(opts.get("remotive_categories") or [])
        self.keywords = [k.lower() for k in keywords]
        self.max_per_run = int(opts.get("max_per_run", 100))
        self.log = log
        self.errors: List[str] = []

    def _ok(self, title: str) -> bool:
        t = (title or "").lower()
        return any(k in t for k in self.keywords) if self.keywords else True

    def _warn(self, msg):
        self.errors.append(msg)
        if self.log:
            self.log.warning(msg)

    def fetch(self) -> Iterable[Dict]:
        rows: List[Dict] = []
        for page in range(self.pages):  # The Muse（新卒・インターン向けのレベルに限定）
            url = ("https://www.themuse.com/api/public/jobs?page=%d&level=Entry%%20Level&level=Internship" % page)
            try:
                data = _get_json(url)
            except Exception as e:
                self._warn("themuse page %d 取得失敗: %s" % (page, e))
                break
            for j in data.get("results", []):
                if not self._ok(j.get("name", "")):
                    continue
                rows.append({
                    "source": "themuse", "company": (j.get("company") or {}).get("name", ""),
                    "title": j.get("name", ""), "url": (j.get("refs") or {}).get("landing_page", ""),
                    "job_id": "muse-%s" % j.get("id", ""),
                    "location": ", ".join(l.get("name", "") for l in j.get("locations", [])),
                    "description": _text(j.get("contents", ""))[:6000], "requirements": "",
                })
        for cat in self.categories:  # Remotive（リモート求人）
            try:
                data = _get_json("https://remotive.com/api/remote-jobs?category=%s&limit=50" % cat)
            except Exception as e:
                self._warn("remotive %s 取得失敗: %s" % (cat, e))
                continue
            for j in data.get("jobs", []):
                if not self._ok(j.get("title", "")):
                    continue
                rows.append({
                    "source": "remotive", "company": j.get("company_name", ""), "title": j.get("title", ""),
                    "url": j.get("url", ""), "job_id": "remotive-%s" % j.get("id", ""),
                    "location": "Remote — " + (j.get("candidate_required_location") or ""),
                    "description": _text(j.get("description", ""))[:6000], "requirements": "",
                })
        for r in rows:
            r["skip_if_seen"] = True
        return rows[: self.max_per_run]
