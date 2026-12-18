"""企業が公開している求人ボードのJSON（Greenhouse / Lever の公開API）から求人を取得する。

- 認証・ログイン・スクレイピング・CAPTCHA回避は一切使わない。各社が公開しているJSONエンドポイントのみ。
- 取得したいのは config.json の sources.public_boards に書いた会社（board名）だけ。
- 既にDBにある求人は import 時に静かにスキップする（skip_if_seen）。
"""
from __future__ import annotations

import json
import re
import urllib.request
from html import unescape
from typing import Dict, Iterable, List

from .base import JobSource

UA = "job-autopilot/1.0 (personal job search; public job board JSON)"


def _get_json(url: str, timeout: int = 20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", unescape(html or ""))).strip()


class PublicBoardsSource(JobSource):
    name = "public_boards"

    def __init__(self, opts: dict, keywords: List[str], log=None):
        self.greenhouse = list(opts.get("greenhouse") or [])
        self.lever = list(opts.get("lever") or [])
        self.keywords = [k.lower() for k in keywords]
        self.max_per_run = int(opts.get("max_per_run", 200))
        self.log = log
        self.errors: List[str] = []

    def _title_ok(self, title: str) -> bool:
        t = (title or "").lower()
        return any(k in t for k in self.keywords) if self.keywords else True

    def _warn(self, msg: str):
        self.errors.append(msg)
        if self.log:
            self.log.warning(msg)

    def fetch(self) -> Iterable[Dict]:
        rows: List[Dict] = []
        for token in self.greenhouse:
            try:
                data = _get_json("https://boards-api.greenhouse.io/v1/boards/%s/jobs?content=true" % token)
            except Exception as e:  # ネットワーク不通・board名違いは記録して続行
                self._warn("greenhouse:%s 取得失敗: %s" % (token, e))
                continue
            for j in data.get("jobs", []):
                if not self._title_ok(j.get("title", "")):
                    continue
                rows.append({
                    "source": "greenhouse:" + token, "company": token, "title": j.get("title", ""),
                    "url": j.get("absolute_url", ""), "job_id": str(j.get("id", "")),
                    "location": (j.get("location") or {}).get("name", ""),
                    "description": _text(j.get("content", ""))[:6000], "requirements": "",
                })
        for site in self.lever:
            try:
                data = _get_json("https://api.lever.co/v0/postings/%s?mode=json" % site)
            except Exception as e:
                self._warn("lever:%s 取得失敗: %s" % (site, e))
                continue
            for j in data if isinstance(data, list) else []:
                if not self._title_ok(j.get("text", "")):
                    continue
                cats = j.get("categories") or {}
                rows.append({
                    "source": "lever:" + site, "company": site, "title": j.get("text", ""),
                    "url": j.get("hostedUrl", ""), "job_id": str(j.get("id", "")),
                    "location": cats.get("location", ""),
                    "description": (j.get("descriptionPlain") or _text(j.get("description", "")))[:6000],
                    "requirements": "",
                })
        for r in rows:
            r["skip_if_seen"] = True
        return rows[: self.max_per_run]
