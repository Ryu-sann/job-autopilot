from __future__ import annotations

from pathlib import Path

from .base import JobSource
from .manual_csv import ManualCsvSource
from .open_apis import OpenApisSource
from .public_boards import PublicBoardsSource

# 新しいソースはここに登録（例: "some_api": SomeApiSource）。現状は手入力CSVのみ実装済み。
REGISTRY = {"manual_csv": ManualCsvSource, "public_boards": PublicBoardsSource, "open_apis": OpenApisSource}


def enabled_sources(cfg: dict):
    out = []
    for name, opts in cfg.get("sources", {}).items():
        if not opts.get("enabled") or name not in REGISTRY:
            continue
        if name == "public_boards":
            out.append(PublicBoardsSource(opts, cfg.get("related_title_keywords", [])))
        elif name == "open_apis":
            out.append(OpenApisSource(opts, cfg.get("related_title_keywords", [])))
        else:
            out.append(REGISTRY[name](Path(cfg["_root"]) / opts["path"]))
    return out
