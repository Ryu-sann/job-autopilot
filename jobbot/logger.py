from __future__ import annotations

import logging
from datetime import datetime

from .config import p

_configured = False


def get_logger(cfg: dict) -> logging.Logger:
    """実行ログを data/logs/jobbot_YYYYMMDD.log に保存し、画面にも出す。"""
    global _configured
    log = logging.getLogger("jobbot")
    if _configured:
        return log
    log.setLevel(logging.INFO)
    logs_dir = p(cfg, "logs_dir")
    logs_dir.mkdir(parents=True, exist_ok=True)
    fh = logging.FileHandler(logs_dir / ("jobbot_%s.log" % datetime.now().strftime("%Y%m%d")), encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    sh = logging.StreamHandler()
    sh.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(fh)
    log.addHandler(sh)
    _configured = True
    return log
