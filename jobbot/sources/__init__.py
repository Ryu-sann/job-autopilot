from __future__ import annotations

from pathlib import Path

from .base import JobSource
from .manual_csv import ManualCsvSource

# 新しいソースはここに登録（例: "some_api": SomeApiSource）。現状は手入力CSVのみ実装済み。
REGISTRY = {"manual_csv": ManualCsvSource}


def enabled_sources(cfg: dict):
    out = []
    for name, opts in cfg.get("sources", {}).items():
        if not opts.get("enabled") or name not in REGISTRY:
            continue
        out.append(REGISTRY[name](Path(cfg["_root"]) / opts["path"]))
    return out
