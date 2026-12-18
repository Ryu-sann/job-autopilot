"""応募書類の生成（英語）。profile.json に根拠がある内容のみ使用。

生成物（data/applications/<ID>_<会社>_<職種>/）:
  resume.docx / resume.md   求人別Resume（並び順と強調だけを変える。事実は変えない）
  cover_letter.docx / .md   Cover Letter
  intro_100w.txt            100語程度の自己紹介
  form_answers.md           応募フォーム回答案（就労資格・給与などは人間入力欄）
  claims_check.txt          捏造チェックの結果（PASS/FAIL）
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Tuple

from .config import load_profile, p
from .db import get_job, update_job

# ---- 求人テキストから「何を重視しているか」を判定 ----
TAG_PATTERNS = {
    "lab": r"\blab(oratory|oratories)?\b|experiment\w*|instrument\w*|optics|technician",
    "data": r"data analy\w+|\bdata\b|statistic\w*|analytics|quantitative|metrics|reporting|dashboard\w*",
    "quant": r"quantitative|mathematic\w*|\bmath\b|statistic\w*",
    "math": r"mathematic\w*|\bmath\b|modeling",
    "documentation": r"documentation|document\w*|procedures?|record",
    "safety": r"\bsafety\b|compliance|quality|\bqa\b",
    "research": r"\bresearch\b",
    "language": r"japanese|chinese|mandarin|bilingual|multilingual|translation|interpret\w*",
    "bilingual": r"bilingual|japanese|chinese|mandarin",
    "intl": r"international|global|overseas|cross[- ]cultural",
    "ops": r"operations?|coordinator|logistics|administrative|support",
    "support": r"support|help ?desk|customer|client|troubleshoot\w*",
    "teamwork": r"team|collaborat\w+",
    "service": r"customer|service|client",
    "quality": r"quality|\bqa\b|testing",
    "leadership": r"leadership|lead\b",
    "communication": r"communicat\w+|presentation|writing",
    "mentoring": r"mentor\w*|train\w*|coach\w*",
    "community": r"community|volunteer",
}
TAG_LABEL = {
    "lab": "laboratory and experimental work", "data": "data collection and analysis",
    "quant": "quantitative analysis", "math": "mathematical coursework",
    "documentation": "documentation", "safety": "safety and quality procedures",
    "research": "research", "language": "bilingual or multilingual communication",
    "bilingual": "bilingual communication", "intl": "international collaboration",
    "ops": "operations support", "support": "support work", "teamwork": "teamwork",
    "service": "service", "quality": "quality", "leadership": "leadership",
    "communication": "communication", "mentoring": "mentoring", "community": "community engagement",
}


def job_tags(job_text: str) -> List[str]:
    return [t for t, pat in TAG_PATTERNS.items() if re.search(pat, job_text, re.I)]


def job_track(job_text: str, title: str) -> str:
    t = (title + " " + job_text).lower()
    scores = {
        "lab": len(re.findall(r"\blab\w*|experiment\w*|instrument\w*|optics|technician", t)),
        "data": len(re.findall(r"\bdata\b|analy\w+|statistic\w*|\bbi\b|metrics|reporting", t)),
        "language": len(re.findall(r"japanese|chinese|mandarin|bilingual|translation|interpret\w*", t)),
        "ops": len(re.findall(r"operations?|coordinator|support|customer|international|client", t)),
    }
    best = max(["lab", "data", "language", "ops"], key=lambda k: (scores[k], -["lab", "data", "language", "ops"].index(k)))
    return best if scores[best] > 0 else "data"


def _slug(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")
    return s[:40] or "x"


# ---- Resume ----
def build_resume(profile: dict, track: str, allow_unverified: bool) -> List[Tuple[str, List[tuple]]]:
    """[(見出し, [項目...])]。項目: ('entry', 左, 右) / ('bullet', text) / ('text', text)。"""
    edu = profile["education"]
    sections: Dict[str, List[tuple]] = {}

    items: List[tuple] = []
    e0 = edu[0]
    items.append(("entry", "%s | %s" % (e0["school"], e0["location"]), ""))
    items.append(("text", "%s | Expected %s" % (e0["degree"], e0["expected_graduation"])))
    items.append(("text", "Anticipated availability: %s" % e0["availability"]))
    items.append(("text", "Selected coursework: " + e0["coursework"]))
    for e in edu[1:]:
        left = "%s: %s" % (e["school"], e["location"])
        right = " | ".join(x for x in (e.get("dates"), e.get("note")) if x)
        if e.get("degree"):
            items.append(("entry", "%s | %s" % (e["school"], e["location"]), e.get("dates", "")))
            items.append(("text", "%s%s" % (e["degree"], (" | " + e["note"]) if e.get("note") else "")))
        else:
            items.append(("text", "%s | %s" % (left, right)))
    sections["Education"] = items

    sk = profile["skills_on_resume"]
    lab_line = "Laboratory: " + sk["Laboratory"]
    lang_line = "Languages: " + sk["Languages"]
    skill_items = [("text", lang_line), ("text", lab_line)] if track in ("language", "ops") \
        else [("text", lab_line), ("text", lang_line)]
    if allow_unverified and profile.get("skills_stated_by_user_not_on_resume"):
        skill_items.append(("text", "Tools: " + ", ".join(profile["skills_stated_by_user_not_on_resume"])))
    sections["Skills"] = skill_items

    def exp_section(name: str) -> List[tuple]:
        out: List[tuple] = []
        for e in profile["experience"]:
            if e["section"] != name:
                continue
            out.append(("entry", "%s | %s" % (e["title"], e["org"]), e["dates"]))
            out += [("bullet", b) for b in e["bullets"]]
        return out

    for name in ("Research and Laboratory Experience", "Work Experience",
                 "Leadership and Campus Involvement", "Volunteer Experience"):
        sections[name] = exp_section(name)

    if track in ("lab", "data"):
        order = ["Education", "Skills", "Research and Laboratory Experience", "Work Experience",
                 "Leadership and Campus Involvement", "Volunteer Experience"]
    else:
        order = ["Education", "Skills", "Leadership and Campus Involvement", "Work Experience",
                 "Research and Laboratory Experience", "Volunteer Experience"]
    return [(n, sections[n]) for n in order if sections.get(n)]


def resume_to_md(profile: dict, sections) -> str:
    L = ["# " + profile["name"], "",
         " | ".join([profile["location"], profile["email"], profile["phone"], profile["linkedin"]]), ""]
    for name, items in sections:
        L += ["## " + name, ""]
        for it in items:
            if it[0] == "entry":
                L.append("**%s**%s" % (it[1], ("  — " + it[2]) if it[2] else ""))
            elif it[0] == "bullet":
                L.append("- " + it[1])
            else:
                L.append(it[1])
        L.append("")
    return "\n".join(L)


def _docx_module():
    try:
        import docx  # type: ignore
        return docx
    except Exception:
        return None


def write_resume_docx(path: Path, profile: dict, sections) -> bool:
    docx = _docx_module()
    if not docx:
        return False
    from docx.shared import Pt
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    d = docx.Document()
    st = d.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(10.5)
    h = d.add_paragraph()
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = h.add_run(profile["name"])
    r.bold = True
    r.font.size = Pt(18)
    c = d.add_paragraph(" | ".join([profile["location"], profile["email"], profile["phone"], profile["linkedin"]]))
    c.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for name, items in sections:
        hp = d.add_paragraph()
        hr = hp.add_run(name.upper())
        hr.bold = True
        hr.font.size = Pt(11.5)
        for it in items:
            if it[0] == "entry":
                pp = d.add_paragraph()
                rr = pp.add_run(it[1])
                rr.bold = True
                if it[2]:
                    pp.add_run("   " + it[2])
            elif it[0] == "bullet":
                d.add_paragraph(it[1], style="List Bullet")
            else:
                d.add_paragraph(it[1])
    d.save(str(path))
    return True


def write_text_docx(path: Path, paragraphs: List[str]) -> bool:
    docx = _docx_module()
    if not docx:
        return False
    d = docx.Document()
    for para in paragraphs:
        d.add_paragraph(para)
    d.save(str(path))
    return True


# ---- Cover letter / intro / form ----
def pick_evidence(profile: dict, tags: List[str], n: int = 3) -> List[dict]:
    scored = []
    for blk in profile["evidence_blocks"]:
        overlap = len(set(blk["tags"]) & set(tags))
        if blk["id"] == "lab" and overlap:
            overlap += 1.5  # 実験の根拠が最も強い
        scored.append((overlap, blk))
    scored.sort(key=lambda x: -x[0])  # 同点は定義順を維持
    chosen = [b for o, b in scored if o > 0]
    if not chosen:
        chosen = [b for b in profile["evidence_blocks"] if b["id"] in ("lab", "language")]
    # 求人が言語を求めているときは、言語の根拠を必ず入れる（2番目の位置）
    if ("language" in tags or "bilingual" in tags):
        lang = [b for b in profile["evidence_blocks"] if b["id"] == "language"]
        chosen = [b for b in chosen if b["id"] != "language"]
        chosen = chosen[:1] + lang + chosen[1:]
    return chosen[:n]


def matched_terms(tags: List[str]) -> List[str]:
    """求人が強調している点のうち、履歴書に根拠がある領域だけを最大3つ。"""
    order = ["language", "data", "lab", "documentation", "safety", "research", "intl", "teamwork",
             "leadership", "communication", "mentoring"]
    labels = []
    for t in order:
        if t in tags and TAG_LABEL[t] not in labels:
            labels.append(TAG_LABEL[t])
    return labels[:3]


def build_cover_letter(profile: dict, job: dict, tags: List[str]) -> List[str]:
    e0 = profile["education"][0]
    ev = pick_evidence(profile, tags, 3)
    # 同種ブロックの重複を避け、最大2〜3段落
    paras = ["Dear Hiring Team,",
             ("I am writing to apply for the %s position at %s. I am a Physics major (B.A.) with a Mathematics minor at "
              "SUNY Geneseo, expected to graduate in %s, and I am available to begin in %s."
              % (job["title"], job["company"], e0["expected_graduation"], e0["availability"]))]
    paras += [b["sentence"] for b in ev[:3]]
    terms = matched_terms(tags)
    if terms:
        paras.append("Your posting highlights %s, and I would welcome the opportunity to contribute in these areas while continuing to learn."
                     % _join(terms))
    else:
        paras.append("I would welcome the opportunity to learn more about the role and to contribute to your team.")
    paras.append("Thank you for your time and consideration.")
    paras.append("Sincerely,\n%s\n%s | %s" % (profile["name"], profile["email"], profile["phone"]))
    return paras


def _join(items: List[str]) -> str:
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + (", and " if len(items) > 2 else " and ") + items[-1]


def build_intro(profile: dict, job: dict, track: str) -> str:
    second = {
        "lab": "In my Intermediate Laboratory course, I collected experimental data, performed basic quantitative analysis, and documented procedures and results while following laboratory safety protocols.",
        "data": "In my Intermediate Laboratory course, I collected experimental data, performed basic quantitative analysis, and documented procedures and results while following laboratory safety protocols.",
        "language": "I have attended schools in Japan, China, the Philippines, and the United States, and I served as President of my high school English Debate Club for three years.",
        "ops": "I have attended schools in Japan, China, the Philippines, and the United States, and I have worked with a dining hall team in a fast-paced setting to uphold health and safety standards.",
    }[track]
    return ("I am Ryunosuke Tago, a Physics major (B.A.) with a Mathematics minor at SUNY Geneseo, graduating in December 2027 "
            "and available from January 2028. I speak Japanese (native), English (advanced academic proficiency), and Mandarin "
            "Chinese (near-native proficiency). %s I volunteered with children and families in Osaka for several years. "
            "I am applying for the %s role at %s and would value the chance to contribute while building my skills."
            % (second, job["title"], job["company"]))


HUMAN = "[HUMAN INPUT REQUIRED]"


def build_form_answers(profile: dict, job: dict, intro: str, tags: List[str]) -> str:
    e0 = profile["education"][0]
    terms = matched_terms(tags)
    why = ("I am interested in the %s role at %s because it involves %s, which connects to my laboratory coursework and language background."
           % (job["title"], job["company"], _join(terms) if terms else "work that matches my physics and mathematics training"))
    qa = [
        ("Full name", profile["name"]),
        ("Email", profile["email"]),
        ("Phone", profile["phone"]),
        ("Current location", profile["location"]),
        ("LinkedIn", profile["linkedin"]),
        ("Highest education / school", "%s, %s (expected %s)" % (e0["school"], e0["degree"], e0["expected_graduation"])),
        ("Graduation date", "Expected %s" % e0["expected_graduation"]),
        ("Earliest start date", "Anticipated availability: %s (per resume)" % e0["availability"]),
        ("Languages", "Japanese (native); English (advanced academic proficiency); Mandarin Chinese (near-native proficiency)"),
        ("Why are you interested in this role?", why),
        ("Short introduction (~100 words)", intro),
        ("Are you legally authorized to work in the United States?",
         "%s — not stated on the resume. Candidate plans to use OPT after graduation; confirm the exact wording yourself." % HUMAN),
        ("Will you now or in the future require visa sponsorship?", "%s — decide and answer accurately." % HUMAN),
        ("Salary expectations", HUMAN),
        ("Years of relevant professional experience", "%s — resume lists laboratory coursework and a part-time dining hall job; no professional years to claim." % HUMAN),
        ("Gender / race / veteran / disability (voluntary)", "%s — voluntary; your choice." % HUMAN),
        ("How did you hear about this job?", HUMAN),
    ]
    for q in [x.strip() for x in (job.get("application_questions") or "").replace("\n", "|").split("|") if x.strip()]:
        if q.lower() not in [a.lower() for a, _ in qa]:
            qa.append((q + "  (posting-specific)", "%s — draft manually from your resume facts only." % HUMAN))
    L = ["# Form answers — %s / %s" % (job["company"], job["title"]), "",
         "> Items marked %s are NOT auto-filled. Answer them yourself." % HUMAN, ""]
    for q, a in qa:
        L += ["**%s**" % q, a, ""]
    return "\n".join(L)


# ---- 捏造チェック ----
_UNVERIFIED_TERMS = ["python", "excel", "sql", "tableau", "power bi", "powerbi", "java", "javascript", "c++", "matlab",
                     "sas", "spss", "stata", "machine learning", "deep learning", "certified", "certification",
                     "certificate", "licensed", "license", "internship", "intern at", "years of experience",
                     "years' experience", "led a team", "managed a team", "work authorization", "authorized to work",
                     "citizen", "green card", "h-1b", "gpa"]


def _profile_facts(profile: dict) -> str:
    """履歴書に根拠がある事実だけを集めた文字列。本人申告のみのスキル・就労資格・注記(_で始まるキー)は含めない。"""
    import json
    skip = {"skills_stated_by_user_not_on_resume", "work_authorization"}
    clean = {k: v for k, v in profile.items() if not k.startswith("_") and k not in skip}
    return json.dumps(clean, ensure_ascii=False).lower()


def claims_check(profile: dict, texts: Dict[str, str], allow_unverified: bool, ignore=()) -> List[str]:
    """履歴書にない主張が混入していないかを機械的に検査。問題の一覧を返す（空=PASS）。
    ignore: 求人側の固有名（会社名・職種名）。これらの文字列に含まれる語は検査しない。"""
    problems: List[str] = []
    facts = _profile_facts(profile)
    stated = [s.lower() for s in profile.get("skills_stated_by_user_not_on_resume", [])]
    form_ok = ("work authorization", "authorized to work", "citizen", "green card", "h-1b", "certification", "license")
    for fname, body in texts.items():
        low = body.lower()
        for ig in ignore:
            if ig:
                low = low.replace(ig.lower(), " ")
        is_form = fname.startswith("form_answers")
        for term in _UNVERIFIED_TERMS:
            if allow_unverified and term in stated:
                continue
            if is_form and term in form_ok:
                continue  # フォームでは質問文として登場する
            if re.search(r"(?<![\w])%s(?![\w])" % re.escape(term), low) and term not in facts:
                problems.append("%s: claim term not supported by resume: '%s'" % (fname, term))
        for m in re.finditer(r"\b\d+(?:\.\d+)?\+?\s*(?:years?|months?|%|percent|projects?|people|students|clients)\b", low):
            # 数字+単位は、履歴書本体(resume.md)が原文どおり書き写す場合のみ許可。
            # 応募文・自己紹介・フォームでは数字での実績表現を一切使わない（捏造防止）。
            if fname != "resume.md" or m.group(0) not in facts:
                problems.append("%s: numeric claim not allowed/not in profile: '%s'" % (fname, m.group(0)))
        if not is_form and HUMAN.lower() in low:
            problems.append("%s: contains an unresolved human-input placeholder" % fname)
    return problems


# ---- 生成のエントリポイント ----
def generate_for_job(conn, cfg, log, row_id: int, force: bool = False) -> Dict:
    job = get_job(conn, row_id)
    if job is None:
        raise ValueError("ID %s が見つかりません" % row_id)
    if job["status"] not in ("READY", "QUEUED") and not force:
        raise ValueError("#%d は %s のため書類を作りません（READY/QUEUED のみ。確認用に作るなら --force）" % (row_id, job["status"]))
    profile = load_profile(cfg)
    allow = bool(cfg.get("documents", {}).get("allow_unverified_skills", False))
    text = " \n".join([job["title"], job["description"] or "", job["requirements"] or ""])
    tags = job_tags(text)
    track = job_track(text, job["title"])
    jd = {k: job[k] for k in job.keys()}

    sections = build_resume(profile, track, allow)
    resume_md = resume_to_md(profile, sections)
    paras = build_cover_letter(profile, jd, tags)
    cover_md = "\n\n".join(paras)
    intro = build_intro(profile, jd, track)
    form_md = build_form_answers(profile, jd, intro, tags)

    problems = claims_check(profile, {"resume.md": resume_md, "cover_letter.md": cover_md,
                                      "intro_100w.txt": intro, "form_answers.md": form_md}, allow,
                           ignore=[job["title"], job["company"]])
    out_dir = p(cfg, "applications_dir") / ("%03d_%s_%s" % (row_id, _slug(job["company"]), _slug(job["title"])))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "resume.md").write_text(resume_md, encoding="utf-8")
    (out_dir / "cover_letter.md").write_text(cover_md, encoding="utf-8")
    (out_dir / "intro_100w.txt").write_text(intro + "\n", encoding="utf-8")
    (out_dir / "form_answers.md").write_text(form_md, encoding="utf-8")
    docx_ok = write_resume_docx(out_dir / "resume.docx", profile, sections) and \
        write_text_docx(out_dir / "cover_letter.docx", paras)
    verdict = "PASS" if not problems else "FAIL"
    (out_dir / "claims_check.txt").write_text(
        "%s\nTrack: %s | Job tags: %s\n%s\n" % (verdict, track, ", ".join(tags) or "-", "\n".join(problems)), encoding="utf-8")
    update_job(conn, cfg, row_id, docs_path=str(out_dir), docs_check=verdict)
    wc = len(intro.split())
    log.info("#%d 書類生成: %s（%s, intro %d語%s）", row_id, verdict, out_dir.name, wc,
             "" if docx_ok else ", docx未作成: python-docx 未導入")
    for pr in problems:
        log.warning("  claims-check: %s", pr)
    return {"dir": str(out_dir), "verdict": verdict, "problems": problems, "intro_words": wc, "docx": docx_ok}


def generate_all_ready(conn, cfg, log) -> int:
    n = 0
    for r in conn.execute("SELECT id FROM jobs WHERE status='READY' AND (docs_check IS NULL OR docs_check!='PASS') ORDER BY id").fetchall():
        generate_for_job(conn, cfg, log, r["id"])
        n += 1
    return n
