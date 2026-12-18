from __future__ import annotations

import json
import os
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env(path=None) -> dict:
    """.env を読み込む（外部ライブラリ不要）。キーはコードに書かない。"""
    path = Path(path) if path else ROOT / ".env"
    env = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    for k, v in env.items():
        os.environ.setdefault(k, v)
    return env


def load_config(path=None, root=None) -> dict:
    root = Path(root) if root else ROOT
    path = Path(path) if path else root / "config.json"
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    cfg["_root"] = str(root)
    return cfg


def p(cfg: dict, key: str) -> Path:
    """config の paths から絶対パスを返す。"""
    return Path(cfg["_root"]) / cfg["paths"][key]


def db_path(cfg: dict) -> Path:
    """テストモードとライブモードでDBを分離（テストデータが本番を汚さない）。"""
    return p(cfg, "db_test" if cfg.get("test_mode", True) else "db_live")


def load_profile(cfg: dict) -> dict:
    with open(p(cfg, "profile"), encoding="utf-8") as f:
        return json.load(f)


def today(cfg: dict) -> date:
    override = os.environ.get("JOBBOT_TODAY")  # テスト用
    if override:
        return date.fromisoformat(override)
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(cfg.get("timezone", "America/New_York"))).date()
    except Exception:
        return date.today()


def now_str(cfg: dict) -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
