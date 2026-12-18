"""URL・会社名・職種・勤務地の正規化（重複検知用）。"""
from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TRACKING = {
    "ref", "refid", "ref_id", "source", "src", "gclid", "fbclid", "trk", "trackingid",
    "lipi", "mc_cid", "mc_eid", "cid", "campaign", "gh_src", "lever-source", "lever-origin",
    "referrer", "referer", "sid", "from", "feature", "vjk", "tk",
}
_CORP_SUFFIX = {"inc", "incorporated", "llc", "ltd", "limited", "corp", "corporation",
                "co", "company", "plc", "gmbh", "kk", "lp", "llp"}


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    if "://" not in url:
        url = "https://" + url
    sp = urlsplit(url)
    host = sp.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    host = re.sub(r":(80|443)$", "", host)
    path = re.sub(r"/{2,}", "/", sp.path).lower().rstrip("/")
    query = sorted(
        (k.lower(), v.lower())
        for k, v in parse_qsl(sp.query, keep_blank_values=False)
        if not (k.lower().startswith("utm_") or k.lower() in _TRACKING)
    )
    return urlunsplit(("https", host, path, urlencode(query), ""))


def norm_text(s: str) -> str:
    s = (s or "").lower().replace("&", " and ")
    s = re.sub(r"[^\w\s]", " ", s, flags=re.UNICODE)
    s = s.replace("_", " ")
    return re.sub(r"\s+", " ", s).strip()


def norm_company(s: str) -> str:
    words = [w for w in norm_text(s).split() if w not in _CORP_SUFFIX]
    return " ".join(words)


def norm_title(s: str) -> str:
    s = re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", s or "")  # (Remote) [Req 123] を除去
    return norm_text(s)


def norm_location(s: str) -> str:
    t = norm_text(s)
    if re.search(r"\bremote\b", t):
        return "remote"
    t = re.sub(r"\b(united states|usa|us)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def dedupe_key(company: str, title: str, location: str) -> str:
    return "|".join([norm_company(company), norm_title(title), norm_location(location)])


def auto_job_id(url: str, company: str, title: str, location: str) -> str:
    """求人IDが無い場合の仮ID（URL または 会社+職種+勤務地 のハッシュ）。"""
    basis = normalize_url(url) or dedupe_key(company, title, location)
    return "AUTO-" + hashlib.sha1(basis.encode("utf-8")).hexdigest()[:10]
