"""適合判定（100点満点）とハード不適合・要確認フラグの判定。ルールベースで説明可能。"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7,
           "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
_SEASON_END = {"winter": (2, None), "spring": (5, None), "summer": (8, None),
               "fall": (11, None), "autumn": (11, None)}

FLAG_LABELS = {
    "start_date_missing": "勤務開始日が不明（候補者の就業可能時期は 2028年1月）",
    "graduation_unclear": "卒業条件（卒業時期・学位授与条件）が不明確",
    "work_auth_unknown": "就労資格・OPT・スポンサーシップの記載なし",
    "work_auth_unconfirmed": "「就労許可が必要」とあるがOPTで可否か不明",
    "sponsorship_restricted": "スポンサーなし（OPT期間中は可能か人間が確認）",
    "location_outside_us": "米国外勤務（OPT対象外の可能性）",
    "possible_duplicate": "重複の可能性あり（保留）",
    "score_mid": "点数が50〜74（要確認ゾーン）",
}

FLAG_QUESTIONS = {
    "start_date_missing": "Start date? (candidate available Jan 2028)",
    "graduation_unclear": "Graduation/degree-conferral requirement?",
    "work_auth_unknown": "Work authorization / OPT / sponsorship policy?",
    "work_auth_unconfirmed": "Is OPT-based work authorization acceptable?",
    "sponsorship_restricted": "No sponsorship — is OPT employment acceptable?",
    "location_outside_us": "Is the role/location outside the US eligible?",
    "possible_duplicate": "Is this a duplicate of an earlier posting?",
    "score_mid": "Fit score 50-74: approve manually?",
}


# ---------- 日付 ----------
def _end_of_month(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def parse_when(s: Optional[str]) -> Tuple[str, Optional[date]]:
    """('none'|'asap'|'flexible'|'date', date) を返す。期間は『最も遅い日』で表す。"""
    if not s or not s.strip():
        return ("none", None)
    t = s.strip().lower()
    if t in ("tbd", "n/a", "na", "unknown", "-", "?"):
        return ("none", None)
    if re.search(r"\b(asap|immediate|immediately|right away)\b", t):
        return ("asap", None)
    if re.search(r"\b(flexible|negotiable|rolling)\b", t):
        return ("flexible", None)
    m = re.search(r"\b(\d{4})[-/](\d{1,2})(?:[-/](\d{1,2}))?\b", t)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            d = int(m.group(3)) if m.group(3) else None
            try:
                return ("date", date(y, mo, d) if d else _end_of_month(y, mo))
            except ValueError:
                pass
    m = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", t)
    if m:
        try:
            return ("date", date(int(m.group(3)), int(m.group(1)), int(m.group(2))))
        except ValueError:
            pass
    m = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*(?:\d{1,2}(?:st|nd|rd|th)?,?\s*)?(\d{4})\b", t)
    if m:
        return ("date", _end_of_month(int(m.group(2)), _MONTHS[m.group(1)]))
    m = re.search(r"\b(winter|spring|summer|fall|autumn)\s+(\d{4})\b", t)
    if m:
        return ("date", _end_of_month(int(m.group(2)), _SEASON_END[m.group(1)][0]))
    m = re.search(r"\bq([1-4])\s+(\d{4})\b", t)
    if m:
        return ("date", _end_of_month(int(m.group(2)), int(m.group(1)) * 3))
    m = re.search(r"\b(20\d{2})\b", t)
    if m:
        return ("date", date(int(m.group(1)), 12, 31))
    return ("none", None)


_START_IN_TEXT = re.compile(
    r"(?:start(?:ing)?|begin(?:ning)?|commenc\w+)(?:\s+date)?[^.\n]{0,30}?"
    r"((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*(?:\d{1,2},?\s*)?\d{4}"
    r"|(?:winter|spring|summer|fall|autumn)\s+\d{4}|\d{4}-\d{2}(?:-\d{2})?|asap|immediately)", re.I)


# ---------- テキスト補助 ----------
def _sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?;])\s+|\n+|•|\u2022", text) if s.strip()]


def _neg_before(s: str, idx: int) -> bool:
    return bool(re.search(r"\b(no|not|without|never|neither)\b[^.;]{0,25}$", s[:idx], re.I))


def _find(pattern: str, text: str, flags=re.I) -> bool:
    """否定語（no/not/without）の直後でない一致があるか。"""
    for m in re.finditer(pattern, text, flags):
        if not _neg_before(text, m.start()):
            return True
    return False


_SOFT = re.compile(r"\b(preferred|prefer|plus|desired|desirable|nice to have|bonus|or equivalent|a plus|ideally)\b", re.I)
_HARD = re.compile(r"\b(required|require|requires|must|mandatory|minimum|necessary)\b", re.I)


# ---------- ハード不適合 ----------
_OTHER_LANGS = ["spanish", "french", "german", "korean", "portuguese", "arabic", "hindi", "russian",
                "italian", "vietnamese", "tagalog", "thai", "hebrew", "turkish", "polish", "dutch",
                "cantonese", "indonesian"]


def hard_fails(job: dict, text: str, cfg: dict, today: date) -> List[str]:
    out: List[str] = []
    title = job.get("title", "")
    cand = cfg["candidate"]

    # 1) 市民権/永住権/セキュリティクリアランス
    if (_find(r"\bu\.?s\.?\s+citizens?(hip)?\s+(only|required|is required)", text)
            or _find(r"\bmust\s+be\s+(a\s+)?u\.?s\.?\s+citizen", text)
            or _find(r"\b(citizens?|permanent residents?)\s+only\b", text)
            or _find(r"\bgreen\s*card\s+(holder\s+)?required", text)
            or _find(r"\bsecurity\s+clearance\b", text)
            or _find(r"\b(top secret|ts/sci)\b", text)
            or _find(r"\bu\.?s\.?\s+persons?\s+(only|required)", text)):
        out.append("US citizenship / permanent residency / security clearance required")
    if re.search(r"\b(opt|cpt|f-?1)\b[^.;]{0,30}\b(not (accepted|eligible|considered|permitted)|ineligible)", text, re.I) \
            or re.search(r"\b(no|not accept(ing)?|do(es)? not accept)\s+(opt|cpt|f-?1|student visa)", text, re.I):
        out.append("OPT/F-1 explicitly not accepted")

    # 2) 上位学位が必須
    for s in _sentences(text):
        if re.search(r"\b(master'?s|ph\.?d\.?|doctorate|doctoral)\b", s, re.I) and _HARD.search(s) \
                and not _SOFT.search(s) and not re.search(r"\b(bachelor|b\.?s\.?|b\.?a\.?)\b", s, re.I):
            out.append("Advanced degree (Master's/PhD) required")
            break

    # 3) 必須経験年数
    max_years = int(cand.get("max_required_years", 2))
    for s in _sentences(text):
        if "experience" not in s.lower() or _SOFT.search(s):
            continue
        m = re.search(r"(\d+)\s*(?:\+|plus)?\s*(?:[-–]|to)?\s*(\d+)?\s*\+?\s*years?", s, re.I)
        if m and int(m.group(1)) > max_years:
            out.append("Requires %s+ years of experience (limit: %d)" % (m.group(1), max_years))
            break

    # 4) 上位職
    if re.search(r"\b(senior|sr\.?|staff|principal|lead|manager|director|head of|vp|vice president|chief)\b", title, re.I):
        out.append("Senior/management-level title")

    # 5) 必須資格
    certs = cfg.get("required_certifications", [])
    for s in _sentences(text):
        if _HARD.search(s) and not _SOFT.search(s):
            for c in certs:
                if re.search(r"(?<![\w])%s(?![\w])" % re.escape(c), s, re.I):
                    out.append("Required certification/license not on resume: %s" % c.upper())
                    break
            else:
                continue
            break

    # 6) 必須言語（履歴書にない言語）
    for s in _sentences(text):
        if re.search(r"\b(required|must|fluen\w+|proficien\w+|native)\b", s, re.I) and not _SOFT.search(s):
            for lang in _OTHER_LANGS:
                if re.search(r"\b%s\b" % lang, s, re.I):
                    out.append("Required language not on resume: %s" % lang.title())
                    break
            else:
                continue
            break

    # 7) 開始日が候補者の就業可能時期より早すぎる
    kind, d = parse_when(job.get("start_date", ""))
    if kind == "none":
        m = _START_IN_TEXT.search(text)
        if m:
            kind, d = parse_when(m.group(1))
    avail = date.fromisoformat(cand["availability_date"])
    tol = int(cand.get("start_date_tolerance_days", 31))
    if kind == "asap":
        out.append("Start date ASAP/immediate (candidate available %s)" % avail.strftime("%b %Y"))
    elif kind == "date" and d < avail - timedelta(days=tol):
        out.append("Start date %s is before candidate availability (%s)" % (d.isoformat(), avail.strftime("%b %Y")))

    # 8) 卒業時期の条件（例: 2026年卒限定）
    for s in _sentences(text):
        if not re.search(r"graduat|class of|degree", s, re.I):
            continue
        for m in re.finditer(r"class of (\d{4})", s, re.I):
            if int(m.group(1)) <= 2026:
                out.append("Graduation-year requirement (class of %s) not met" % m.group(1))
        k2, d2 = parse_when(s) if re.search(r"(by|before|prior to|no later than|between)", s, re.I) and re.search(r"graduat", s, re.I) else ("none", None)
        if k2 == "date" and d2 <= date(2027, 6, 30):
            out.append("Graduation required by %s (candidate: Dec 2027)" % d2.isoformat())
    out = list(dict.fromkeys(out))

    # 9) 応募期限切れ
    dk, dd = parse_when(job.get("deadline", ""))
    if dk == "date" and dd < today:
        out.append("Application deadline passed (%s)" % dd.isoformat())
    return out


# ---------- 要確認フラグ ----------
def work_auth_state(text: str) -> str:
    opt_ok = bool(re.search(r"\b(opt|cpt|stem opt)\b", text, re.I)) and not re.search(
        r"\b(opt|cpt)\b[^.;]{0,30}not", text, re.I)
    spons_ok = _find(r"\b(sponsorship\s+(is\s+)?(available|provided|offered)|(will|can|able to)\s+sponsor|we\s+(do\s+)?sponsor|visa sponsorship (available|provided|offered))", text)
    intl_ok = _find(r"international students? (are )?(welcome|eligible|encouraged)", text)
    restricted = bool(re.search(
        r"(will not|won'?t|unable to|cannot|can'?t|do not|does not|not able to|not)\s+(\w+\s+){0,2}(provide\s+)?(visa\s+)?sponsor"
        r"|no\s+(visa\s+)?sponsorship|without\s+(the need for\s+)?(visa\s+)?sponsorship|sponsorship\s+(is\s+)?not\s+(available|provided|offered)", text, re.I))
    mention = bool(re.search(r"authori[sz]ed to work|eligible to work|work authori[sz]ation|legally (authori[sz]ed|permitted)|right to work|e-?verify|visa", text, re.I))
    if opt_ok or spons_ok or intl_ok:
        return "ok"
    if restricted:
        return "restricted"
    if mention:
        return "unconfirmed"
    return "unknown"


def review_flags(job: dict, text: str, cfg: dict) -> List[str]:
    flags: List[str] = []
    # 開始日
    kind, _ = parse_when(job.get("start_date", ""))
    if kind == "none" and not _START_IN_TEXT.search(text):
        flags.append("start_date_missing")
    # 卒業条件：新卒/インターン系なのに卒業時期の指定が無い、または曖昧
    gradish = bool(re.search(r"new grad|recent grad|graduate program|class of|intern(ship)?\b|co-?op|graduating|university grad", text, re.I))
    has_grad_date = bool(re.search(r"(graduat\w+|class of)[^.;\n]{0,60}(20\d{2})", text, re.I))
    if gradish and not has_grad_date:
        flags.append("graduation_unclear")
    # 就労資格
    state = work_auth_state(text)
    if state != "ok":
        flags.append({"unknown": "work_auth_unknown", "unconfirmed": "work_auth_unconfirmed",
                      "restricted": "sponsorship_restricted"}[state])
    return flags


# ---------- 点数 ----------
_STEM = r"physics|mathematic|\bmath\b|\bstem\b|science|engineering|quantitative|statistic|data science|analytics|computer science|technical field|natural science"
_UNRELATED_FIELDS = r"business|accounting|finance|marketing|nursing|education|communications?|english|history|psychology|sociology|hospitality|journalism|art"


def score_education(text: str) -> Tuple[int, str]:
    if re.search(r"\bphysics\b|\bmathematic\w*|\bmath\b", text, re.I):
        return 25, "physics/math named"
    if re.search(_STEM, text, re.I):
        return 20, "STEM/quantitative field named"
    m = re.search(r"degree\s+in\s+([^.;\n]{0,60})", text, re.I)
    if m and re.search(_UNRELATED_FIELDS, m.group(1), re.I) and not re.search(r"or (a )?related|any (field|major|discipline)", m.group(1), re.I):
        return 6, "degree field mismatch (%s)" % m.group(1).strip()[:30]
    if re.search(r"bachelor|\bb\.?s\.?\b|\bb\.?a\.?\b|college degree|university degree|any major|any discipline|\bdegree\b", text, re.I):
        return 15, "bachelor's, any/unspecified field"
    return 10, "no degree requirement stated"


def score_language(text: str) -> Tuple[int, str]:
    jp = bool(re.search(r"japanese|日本語|nihongo", text, re.I))
    zh = bool(re.search(r"chinese|mandarin|中文|普通话", text, re.I))
    if jp and zh:
        return 25, "Japanese + Chinese"
    if jp:
        return 25, "Japanese"
    if zh:
        return 22, "Chinese/Mandarin"
    if re.search(r"english|communication", text, re.I):
        return 10, "English/communication only"
    return 8, "no language requirement"


_SKILL_GROUPS = [
    ("lab", 6, [r"\blab(oratory|oratories)?\b", r"experiment\w*", r"instrument\w*", r"measurement", r"calibrat\w+",
                r"optics", r"physics", r"spectroscop\w+", r"test equipment", r"\bresearch\b", r"sample"]),
    ("data", 6, [r"data analy\w+", r"quantitative", r"statistic\w*", r"analytics", r"data collection", r"metrics",
                 r"dashboards?", r"reporting", r"forecast\w*", r"modeling", r"mathematic\w*", r"\bdata\b"]),
    ("docs", 4, [r"documentation", r"document\w*", r"report writing", r"procedures?", r"\bsafety\b", r"quality",
                 r"compliance", r"\bsops?\b", r"\btesting\b", r"\bqa\b", r"attention to detail", r"record[- ]keeping"]),
]
_TOOL_STATED = [r"\bpython\b", r"\bexcel\b", r"spreadsheets?", r"scripting"]
_TOOL_VERIFIED = [r"programming", r"coding"]
_GAPS = {"SQL": r"\bsql\b", "Tableau": r"\btableau\b", "Power BI": r"power\s*bi", "R": r"\bR\b(?= programming| language|,| and)",
         "SAS": r"\bsas\b", "Java": r"\bjava\b", "C++": r"c\+\+", "JavaScript": r"javascript",
         "Salesforce": r"salesforce", "AWS": r"\baws\b", "Looker": r"\blooker\b", "Snowflake": r"snowflake"}


def score_skills(text: str, credit_stated: bool) -> Tuple[int, str, List[str]]:
    pts, parts = 0, []
    for name, mx, pats in _SKILL_GROUPS:
        hits = sum(1 for p in pats if re.search(p, text, re.I))
        got = mx if hits >= 2 else (mx // 2 if hits == 1 else 0)
        pts += got
        if got:
            parts.append("%s %d/%d" % (name, got, mx))
    stated = sum(1 for p in _TOOL_STATED if re.search(p, text, re.I))
    verified = sum(1 for p in _TOOL_VERIFIED if re.search(p, text, re.I))
    tool = 0
    if stated and credit_stated:
        tool = 4
        parts.append("tools 4/4 (Python/Excel = user-stated, not on resume)")
    elif verified:
        tool = 3
        parts.append("tools 3/4 (programming coursework)")
    pts += tool
    gaps = [n for n, p in _GAPS.items() if re.search(p, text, re.I if n != "R" else 0)]
    pts = max(0, pts - min(6, 2 * len(gaps)))
    if gaps:
        parts.append("gaps: " + ", ".join(gaps))
    return min(20, pts), "; ".join(parts) or "no matching skills", gaps


def score_experience(text: str, title: str) -> Tuple[int, str, Optional[int]]:
    entry = bool(re.search(r"entry[- ]level|new grad\w*|recent grad\w*|graduate program|junior|early career|\bintern(ship)?\b|co-?op|no experience (is )?(required|necessary)|0\s*[-–to]+\s*[12]\s*years|fresh grad", text + " " + title, re.I))
    yrs = None
    for s in _sentences(text):
        if "experience" in s.lower() and not _SOFT.search(s):
            m = re.search(r"(\d+)\s*(?:\+|plus)?\s*(?:[-–]|to)?\s*(\d+)?\s*\+?\s*years?", s, re.I)
            if m:
                yrs = int(m.group(1))
                break
    if entry and (yrs is None or yrs <= 1):
        return 15, "entry-level / new-grad", yrs
    if yrs in (1, 2):
        return (12 if entry else 8), "%d yr experience asked" % yrs, yrs
    if yrs == 0:
        return 15, "0 years required", yrs
    if re.search(r"associate|assistant|coordinator|technician", title, re.I):
        return 11, "associate-level title, no years stated", yrs
    return 9, "experience level not stated", yrs


def score_location(job: dict, text: str, cfg: dict) -> Tuple[int, str, bool]:
    loc = (job.get("location") or "")
    loc_l = (loc + " " + job.get("title", "")).lower()
    outside = False
    remote = bool(re.search(r"\bremote\b|work from home|telecommut", loc_l)) or bool(re.search(r"fully remote|100% remote", text, re.I))
    non_us = any(re.search(r"\b%s\b" % re.escape(m), loc.lower()) for m in cfg.get("non_us_markers", []))
    us_hint = bool(re.search(r",\s*[A-Z]{2}\b|united states|\busa\b|\bu\.s\.", loc))
    if non_us and not us_hint:
        outside = True
        return 3, "outside US (%s)" % loc.strip()[:30], outside
    if remote and cfg["candidate"].get("remote_ok", True):
        return 10, "remote", outside
    if not loc.strip():
        return 5, "location not stated", outside
    if cfg["candidate"].get("location_flexible", True):
        return 8, "on-site/hybrid, candidate flexible", outside
    return 4, "on-site", outside


def score_career(title: str, cfg: dict) -> Tuple[int, str]:
    t = title.lower()
    for pt in cfg.get("priority_titles", []):
        if pt.lower() in t:
            return 5, "priority title: %s" % pt
    if "bilingual" in t and ("japanese" in t or "chinese" in t):
        return 5, "priority-like: bilingual JP/ZH role"
    for kw in cfg.get("related_title_keywords", []):
        if kw in t:
            return 3, "related title keyword: %s" % kw
    return 1, "outside target titles"


def evaluate(job: dict, cfg: dict, today: date) -> Dict:
    """job: dict（title, description, requirements, location, start_date, deadline, work_authorization 等）"""
    text = " \n".join([job.get("title", ""), job.get("description", ""), job.get("requirements", ""),
                       job.get("work_authorization", "")])
    w = cfg["weights"]
    e, e_r = score_education(text)
    l, l_r = score_language(text)
    s, s_r, gaps = score_skills(text, cfg.get("scoring", {}).get("credit_user_stated_skills", True))
    x, x_r, yrs = score_experience(text, job.get("title", ""))
    lo, lo_r, outside = score_location(job, text, cfg)
    c, c_r = score_career(job.get("title", ""), cfg)
    # 重みが 25/25/20/15/10/5 以外に設定された場合は比率で換算
    scale = {"education": (e, 25), "language": (l, 25), "skills": (s, 20), "experience": (x, 15),
             "location": (lo, 10), "career": (c, 5)}
    breakdown = {k: int(round(v * w[k] / mx)) for k, (v, mx) in scale.items()}
    total = sum(breakdown.values())

    fails = hard_fails(job, text, cfg, today)
    flags = review_flags(job, text, cfg)
    if outside:
        flags.append("location_outside_us")

    reason = ("Edu %d (%s) | Lang %d (%s) | Skills %d (%s) | Exp %d (%s) | Loc %d (%s) | Career %d (%s)"
              % (breakdown["education"], e_r, breakdown["language"], l_r, breakdown["skills"], s_r,
                 breakdown["experience"], x_r, breakdown["location"], lo_r, breakdown["career"], c_r))
    return {"score": total, "breakdown": breakdown, "match_reason": reason,
            "hard_fails": fails, "flags": flags, "skill_gaps": gaps}


def decide_status(result: Dict, cfg: dict, cleared: List[str]) -> Tuple[str, List[str]]:
    """(status, unresolved_flags) を返す。ハード不適合 > 点数 > 要確認フラグの順。"""
    th = cfg["thresholds"]
    if result["hard_fails"]:
        return "REJECTED", []
    if result["score"] < th["review"]:
        return "REJECTED", []
    auto = set(cfg.get("auto_accept_flags", []))  # 人間が応募フォームで最終確認する前提で、ブロックしない項目
    flags = [f for f in result["flags"] if f not in cleared and f not in auto]
    if result["score"] < th["candidate"] and "score_mid" not in cleared and "score_mid" not in auto:
        flags.append("score_mid")
    if flags:
        return "NEEDS_REVIEW", flags
    return "READY", []
