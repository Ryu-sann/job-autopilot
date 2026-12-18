"""job_autopilot: 求人管理・適合判定・応募書類生成（テストモード優先）。"""
__version__ = "0.1.0"

STATUSES = [
    "NEW", "SCREENING", "NEEDS_REVIEW", "REJECTED", "DUPLICATE", "READY",
    "QUEUED", "SUBMITTED", "FAILED", "INTERVIEW", "OFFER",
]
# 「すでに応募した／応募中」とみなす状態（再応募禁止の対象）
APPLIED_STATES = ["QUEUED", "SUBMITTED", "INTERVIEW", "OFFER"]
