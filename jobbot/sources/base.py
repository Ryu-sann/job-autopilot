"""求人ソースの共通インターフェース。

新しいソース（許可されたAPI・求人サイトのデータ提供など）を足すときは、
JobSource を継承して fetch() で下記キーを持つ dict を返すだけです。

  company, title, url, job_id, location, description, requirements,
  start_date, deadline, date_found, work_authorization, application_questions

注意: サイトの利用規約・robots.txt・APIの利用条件で許可されている方法のみを使うこと。
      CAPTCHAやアクセス制限は回避しない。ログイン情報を使った自動取得は行わない。
"""
from __future__ import annotations

from typing import Dict, Iterable


class JobSource:
    name = "base"

    def fetch(self) -> Iterable[Dict]:
        raise NotImplementedError
