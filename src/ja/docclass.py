"""Content-first document sorting (Bit 62).

A folder given against one slot routinely contains several kinds: CVs,
cover letters and certificates mixed together. The file name and the
slot/folder it arrived in are only weak hints; what the document says
decides. Every classification carries a confidence and the reasons, so
the page can show proof and the candidate can override it.
"""

import re

KINDS = ("cv", "letter", "certificate", "linkedin", "notes", "other")
LABELS = {"cv": "CV", "letter": "Cover letter", "certificate": "Certificate",
          "linkedin": "LinkedIn profile", "notes": "Your answers",
          "other": "Other"}

_NAME_HINTS = (
    ("linkedin", r"linkedin"),
    ("cv", r"resum|\bcvs?\b|_cv|cv_|curriculum"),
    ("letter", r"cover.?letter|\bletter\b|\bcl\b|_cl[._]"),
    ("certificate", r"certif|coursera|alison|udemy|edx|diploma|degree|"
                    r"transcript|award|licen[cs]e"),
)
_FOLDER_HINTS = (
    ("cv", r"\bcvs?\b|resum|curriculum"),
    ("letter", r"cover|letter"),
    ("certificate", r"certif|diploma|degree|award"),
    ("linkedin", r"linkedin"),
)

# (kind, pattern, points, reason) — content signals, strongest first.
_SIGNALS = (
    ("certificate", r"certificate of (completion|achievement|attendance)", 6, "says “certificate of completion”"),
    ("certificate", r"has successfully completed|successfully completed the (course|programme|program)", 6, "says a course was completed"),
    ("certificate", r"this is to certify|certifies that|is hereby awarded|has been awarded", 6, "certifies an award"),
    ("certificate", r"credential (id|url)|verify (at|this certificate)|verification code", 4, "has a credential check"),
    ("certificate", r"\bcertificate\b", 3, "calls itself a certificate"),
    ("certificate", r"awarded to|presented to|in recognition of", 3, "is presented to someone"),
    ("letter", r"dear (hiring manager|sir|madam|mr|ms|mrs|dr|team|recruit)", 5, "opens with a letter greeting"),
    ("letter", r"i am writing to (apply|express)|i write to apply|applying for the (role|position|post)", 5, "says it is applying for a role"),
    ("letter", r"yours (sincerely|faithfully)|kind regards|best regards|warm regards", 3, "closes like a letter"),
    ("letter", r"i would welcome the opportunity|i look forward to (hearing|discussing)|thank you for your consideration", 3, "asks for an interview"),
    ("letter", r"cover letter", 4, "calls itself a cover letter"),
    ("cv", r"work experience|professional experience|employment history|career history", 5, "has a work-experience section"),
    ("cv", r"curriculum vitae", 6, "calls itself a curriculum vitae"),
    ("cv", r"professional summary|career summary|profile summary|executive summary", 3, "has a profile summary"),
    ("cv", r"\beducation\b", 2, "has an education section"),
    ("cv", r"core skills|technical skills|key skills|skills &|competenc", 2, "lists skills"),
    ("cv", r"achievements|key accomplishments|selected accomplishments", 2, "lists achievements"),
    ("cv", r"references available|referees available", 2, "mentions references"),
    ("linkedin", r"linkedin\.com/in/|linkedin profile", 5, "is a LinkedIn profile"),
)
_DATE_RANGE = re.compile(
    r"\b(19|20)\d{2}\s*(?:-|–|—|to)\s*(?:(19|20)\d{2}|present|current|now)\b", re.I)
_MONTH_RANGE = re.compile(
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+"
    r"(?:19|20)\d{2}\s*(?:-|–|—|to)\s*"
    r"(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+)?"
    r"(?:(?:19|20)\d{2}|present|current|now)\b", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_BULLET = re.compile(r"^\s*[-•*]\s+\S", re.M)


def classify(name, text, given_folder=""):
    """Kind + confidence + reasons for one document.

    Content outranks the name, which outranks the folder/slot it was
    given in — so a cover letter inside a folder uploaded against the
    CV slot is sorted as a letter, and a CV named "document1.pdf"
    is still a CV."""
    name = str(name or "")
    text = str(text or "")
    if name.startswith("candidate-interview"):
        return {"kind": "notes", "confidence": 1.0,
                "reasons": ["your own answers"], "scores": {"notes": 99}}
    scores = {kind: 0 for kind in KINDS}
    reasons = {kind: [] for kind in KINDS}
    low_name = name.casefold()
    for kind, pattern in _NAME_HINTS:
        if re.search(pattern, low_name):
            scores[kind] += 2
            reasons[kind].append("the file name suggests it")
            break
    folder = str(given_folder or "").casefold()
    for kind, pattern in _FOLDER_HINTS:
        if folder and re.search(pattern, folder):
            scores[kind] += 1
            reasons[kind].append("the folder it came from suggests it")
            break
    head = text[:12000].casefold()
    for kind, pattern, points, reason in _SIGNALS:
        if re.search(pattern, head):
            scores[kind] += points
            reasons[kind].append(reason)
    ranges = len(_DATE_RANGE.findall(text)) + len(_MONTH_RANGE.findall(text))
    if ranges >= 2:
        scores["cv"] += 4
        reasons["cv"].append(f"shows {ranges} job date ranges")
    elif ranges == 1:
        scores["cv"] += 2
        reasons["cv"].append("shows a job date range")
    bullets = len(_BULLET.findall(text))
    if bullets >= 4 and scores["cv"]:
        scores["cv"] += 2
        reasons["cv"].append("lists achievement bullets")
    if _EMAIL.search(text[:2000]) and scores["cv"]:
        scores["cv"] += 1
        reasons["cv"].append("shows contact details")
    # A short first-person letter must not become a CV just because it
    # mentions experience; a long structured CV must not become a
    # letter because a summary says "kind regards" once.
    words = len(text.split())
    if scores["letter"] >= 5 and words < 900 and ranges < 2:
        scores["letter"] += 3
        reasons["letter"].append("is a short letter, not a career history")
    if scores["cv"] >= 7 and words >= 250:
        scores["letter"] = max(0, scores["letter"] - 3)
    ranked = sorted(scores.items(), key=lambda item: -item[1])
    kind, best = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0
    if best <= 0:
        kind, confidence = "other", 0.35
        why = ["nothing in it clearly says CV, letter or certificate"]
    else:
        confidence = round(min(0.99, 0.45 + 0.07 * best
                               + 0.05 * max(0, best - second)), 2)
        why = reasons[kind][:3]
    return {"kind": kind, "confidence": confidence, "reasons": why,
            "scores": {k: v for k, v in scores.items() if v}}


def cv_version_score(name, text, modified=0):
    """How current a CV looks: latest role end/current role, a year or
    version in the name, readability and length. Used to recommend
    one primary CV among several and to ask when two are close."""
    text = str(text or "")
    years = [int(y) for y in re.findall(r"\b(20[0-3]\d)\b", text)]
    current = bool(re.search(
        r"(?:-|–|—|to)\s*(present|current|now)\b", text, re.I))
    latest = max(years, default=0)
    name_years = [int(y) for y in re.findall(r"\b(20[0-3]\d)\b", str(name))]
    version = re.search(r"\bv(?:ersion)?\s*(\d{1,2})\b", str(name), re.I)
    score = 0.0
    score += max(0, latest - 2015) * 2
    score += 12 if current else 0
    score += max(0, max(name_years, default=0) - 2015)
    score += int(version.group(1)) if version else 0
    if re.search(r"current|latest|final|updated|new", str(name), re.I):
        score += 5
    if re.search(r"\bcopy\b|old|archive|backup", str(name), re.I):
        score -= 5
    score += min(8, len(text) // 1500)
    score += 4 if len(text.strip()) >= 800 else 0
    return {"score": round(score, 2), "latest_year": latest or None,
            "current_role": current, "modified": modified}
