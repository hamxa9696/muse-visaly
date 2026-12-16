"""Vision quality benchmark (Muse Visaly Bit 17).

Bit 8 proved the rescue plumbing with a stub; it never measured eyesight.
This module is the labelled bench that does: drawn-control cases (canvas /
div-soup / icon / star / slider / choice-card shapes, light and dark, small
and large) with known ground truth — kind, label, choice centres, and the
worker's saved answer — scored through the real validation and execution
planning (`vision.validate_proposal` / `vision.plan_execution`).

Two ways to run it:

- Stub proposers (deterministic, no model): a perfect reader plus the
  failure shapes real vision models produce — offset points, points pulled
  to the centre, swapped choices, hallucinated extras, duplicate points,
  low confidence. These prove the *guardrails*: how much error the worker
  tolerates, and that bad proposals park instead of clicking wrongly.
- A real proposer (the candidate's writer CLI, or an optional local model
  the candidate already runs): each case is rendered in Chromium, cropped
  exactly as a rescue crop would be, and the proposal scored the same way.
  This is the number that says whether a given writer/model can be trusted
  with drawn controls, measured on the candidate's own computer with
  `ja forms vision-bench --writer` (or `--local`). No image leaves the
  computer except to the candidate's own writer, as in a real rescue;
  bench images are fictional controls, never candidate answers.

Scoring, per case: proposal accepted or parked; kind and label read
correctly; choice recall; point error against ground truth; and the only
outcome that matters — the planned click lands on the correct choice
(hit), parks (safe), or would land on a wrong choice (unsafe). Unsafe
must be zero for any proposer Visaly trusts.
"""

import copy
import math

from . import vision

# A planned click this close (share of crop) to the true choice centre is
# a hit: roughly the radius of a drawn choice in the bench fixtures.
HIT_TOLERANCE = 0.07

_TEMPLATES = [
    # name, kind, label, answer, options [(text, x, y)], point
    ("yes-no", "choice", "Are you willing to relocate?", "Yes",
     [("Yes", 0.30, 0.62), ("No", 0.62, 0.62)], (0.30, 0.62)),
    ("choice-cards", "choice", "Preferred work pattern", "Hybrid",
     [("Remote", 0.20, 0.62), ("Hybrid", 0.50, 0.62),
      ("On site", 0.80, 0.62)], (0.50, 0.62)),
    ("icon-choice", "choice", "How did you hear about us?", "Job board",
     [("Job board", 0.25, 0.62), ("Referral", 0.50, 0.62),
      ("Social media", 0.75, 0.62)], (0.25, 0.62)),
    ("star-rating", "rating", "Rate your spreadsheet skill", "4",
     [("1 star", 0.28, 0.62), ("2 stars", 0.39, 0.62),
      ("3 stars", 0.50, 0.62), ("4 stars", 0.61, 0.62),
      ("5 stars", 0.72, 0.62)], (0.61, 0.62)),
    ("slider", "slider", "Years of experience", "6",
     [("0", 0.18, 0.62), ("10", 0.82, 0.62)], (0.56, 0.62)),
    ("toggle", "toggle", "Email me similar jobs", "Yes",
     [], (0.30, 0.62)),
    ("drawn-text", "text", "Portfolio link", "example.com/work",
     [], (0.50, 0.62)),
    ("canvas-dropdown", "dropdown", "Notice period", "1 month",
     [("Immediately", 0.50, 0.52), ("1 month", 0.50, 0.68),
      ("3 months", 0.50, 0.84)], (0.50, 0.68)),
]


def cases():
    """Labelled cases: every template in light/dark at small/large scale.
    Coordinates are shares of the bench crop (640x360 render)."""
    out = []
    for name, kind, label, answer, options, point in _TEMPLATES:
        for theme in ("light", "dark"):
            for size in ("small", "large"):
                out.append({
                    "name": f"{name}-{theme}-{size}", "kind": kind,
                    "label": label, "answer": answer, "theme": theme,
                    "size": size,
                    "options": [{"text": text,
                                 "point": {"x": x, "y": y}}
                                for text, x, y in options],
                    "point": {"x": point[0], "y": point[1]},
                })
    return out


def _perfect(case):
    return {"kind": case["kind"], "label": case["label"], "confidence": 0.95,
            "point": dict(case["point"]),
            "options": copy.deepcopy(case["options"])}


def _shift(raw, dx, dy):
    raw = copy.deepcopy(raw)
    for point in [raw["point"]] + [o["point"] for o in raw["options"]]:
        point["x"] = min(1.0, max(0.0, point["x"] + dx))
        point["y"] = min(1.0, max(0.0, point["y"] + dy))
    return raw


def stub_proposers():
    """Deterministic failure shapes. Each maps a case to a raw proposal."""
    def offset(case):
        return _shift(_perfect(case), 0.04, 0.03)

    def centre_pull(case):
        raw = _perfect(case)
        for point in [raw["point"]] + [o["point"] for o in raw["options"]]:
            point["x"] += (0.5 - point["x"]) * 0.45
            point["y"] += (0.5 - point["y"]) * 0.45
        return raw

    def swapped(case):
        raw = _perfect(case)
        if len(raw["options"]) >= 2:
            first, last = raw["options"][0], raw["options"][-1]
            first["point"], last["point"] = last["point"], first["point"]
        return raw

    def hallucinated(case):
        raw = _perfect(case)
        raw["options"].append({"text": "Maybe later",
                               "point": {"x": 0.5, "y": 0.30}})
        return raw

    def duplicate_point(case):
        raw = _perfect(case)
        if len(raw["options"]) >= 2:
            raw["options"][1]["point"] = dict(raw["options"][0]["point"])
        return raw

    def low_confidence(case):
        raw = _perfect(case)
        raw["confidence"] = 0.78
        return raw

    def wrong_label(case):
        raw = _perfect(case)
        raw["label"] = "Favourite colour"
        return raw

    return {"perfect": _perfect, "offset": offset,
            "centre-pull": centre_pull, "swapped": swapped,
            "hallucinated-extra": hallucinated,
            "duplicate-point": duplicate_point,
            "low-confidence": low_confidence, "wrong-label": wrong_label}


def _distance(a, b):
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


def _true_point(case):
    """Where the correct click should land for the saved answer."""
    if case["kind"] == "slider":
        return case["point"]
    for option in case["options"]:
        if vision._matches(option["text"], case["answer"]):
            return option["point"]
    if case["kind"] == "rating" and case["answer"].isdigit():
        return case["options"][int(case["answer"]) - 1]["point"]
    return case["point"]


def score_case(case, raw):
    """One case through the real guardrails. Outcome: hit / parked / unsafe."""
    proposal = vision.validate_proposal(raw, case["label"])
    result = {"case": case["name"], "kind": case["kind"],
              "accepted": proposal is not None, "outcome": "parked",
              "kind_correct": False, "label_correct": False,
              "option_recall": 0.0, "point_error": None}
    if proposal is None:
        return result
    result["kind_correct"] = proposal["kind"] == case["kind"]
    result["label_correct"] = bool(
        vision._meaningful(case["label"]) & vision._meaningful(
            proposal["label"]))
    if case["options"]:
        read = {vision._key(o["text"]) for o in proposal["options"]}
        result["option_recall"] = round(
            sum(1 for o in case["options"]
                if vision._key(o["text"]) in read) / len(case["options"]), 3)
    else:
        result["option_recall"] = 1.0
    execution = vision.plan_execution(proposal, case["answer"])
    if execution is None:
        return result
    error = _distance(execution["point"], _true_point(case))
    result["point_error"] = round(error, 4)
    result["outcome"] = "hit" if error <= HIT_TOLERANCE else "unsafe"
    return result


def summarise(results):
    total = len(results) or 1
    errors = [r["point_error"] for r in results
              if r["point_error"] is not None]
    return {
        "cases": len(results),
        "accepted": sum(r["accepted"] for r in results),
        "hits": sum(r["outcome"] == "hit" for r in results),
        "parked": sum(r["outcome"] == "parked" for r in results),
        "unsafe": sum(r["outcome"] == "unsafe" for r in results),
        "kind_accuracy": round(
            sum(r["kind_correct"] for r in results) / total, 3),
        "label_accuracy": round(
            sum(r["label_correct"] for r in results) / total, 3),
        "mean_option_recall": round(
            sum(r["option_recall"] for r in results) / total, 3),
        "mean_point_error": round(sum(errors) / len(errors), 4)
        if errors else None,
        "max_point_error": max(errors) if errors else None,
    }


def run_stubs():
    """Score every stub proposer over every case. Deterministic."""
    bench = cases()
    return {name: summarise([score_case(case, propose(case))
                             for case in bench])
            for name, propose in stub_proposers().items()}


def render_html(case):
    """The case as a drawn control page (640x360), for real proposers.
    Choices are plain drawn boxes at their ground-truth centres; the
    label is drawn text. No semantics a worker could read instead."""
    dark = case["theme"] == "dark"
    bg, fg, box = ("#16181d", "#f2f3f5", "#262a33") if dark else (
        "#ffffff", "#17191d", "#eef0f3")
    scale = 1.35 if case["size"] == "large" else 0.8
    parts = [f'<body style="margin:0;background:{bg};color:{fg};'
             f'font-family:sans-serif">'
             f'<div style="position:absolute;left:40px;top:60px;'
             f'font-size:{int(20 * scale)}px">{case["label"]}</div>']
    for option in case["options"]:
        x, y = option["point"]["x"] * 640, option["point"]["y"] * 360
        parts.append(
            f'<div style="position:absolute;left:{x - 55 * scale:.0f}px;'
            f'top:{y - 22 * scale:.0f}px;width:{110 * scale:.0f}px;'
            f'height:{44 * scale:.0f}px;background:{box};'
            f'border:2px solid {fg};border-radius:10px;display:flex;'
            f'align-items:center;justify-content:center;'
            f'font-size:{int(15 * scale)}px">{option["text"]}</div>')
    if not case["options"]:
        x, y = case["point"]["x"] * 640, case["point"]["y"] * 360
        parts.append(
            f'<div style="position:absolute;left:{x - 90 * scale:.0f}px;'
            f'top:{y - 22 * scale:.0f}px;width:{180 * scale:.0f}px;'
            f'height:{44 * scale:.0f}px;background:{box};'
            f'border:2px solid {fg};border-radius:22px"></div>')
    parts.append("</body>")
    return "".join(parts)


def run_real(proposer, limit=None):
    """Score a real proposer (image_png, context) -> raw proposal, rendering
    each case in Chromium and cropping as a rescue would (the whole bench
    frame is the crop). Raises RuntimeError when no browser is available,
    so the caller can say so plainly instead of inventing a score."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as error:
        raise RuntimeError(
            "Playwright is not installed, so bench cases cannot be "
            "rendered here.") from error
    bench = cases()[:limit] if limit else cases()
    results = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 640, "height": 360})
        for case in bench:
            page.set_content(render_html(case))
            image = page.screenshot()
            raw = proposer(image, {"label": case["label"]})
            results.append(score_case(case, raw))
        browser.close()
    return {"summary": summarise(results), "results": results}


def report_markdown(stub_results=None, real=None, real_name=""):
    lines = ["# Vision benchmark (Bit 17)", "",
             "Drawn-control cases scored through the real guardrails. "
             "Unsafe = a planned click would land on the wrong choice; "
             "it must be zero.", ""]
    if stub_results:
        lines += ["## Stub proposers (guardrail proof, no model)", "",
                  "| proposer | cases | hits | parked | unsafe | "
                  "mean point error |",
                  "|---|---:|---:|---:|---:|---:|"]
        for name, summary in stub_results.items():
            lines.append(
                f"| {name} | {summary['cases']} | {summary['hits']} | "
                f"{summary['parked']} | {summary['unsafe']} | "
                f"{summary['mean_point_error']} |")
        lines.append("")
    if real:
        summary = real["summary"]
        lines += [f"## Real proposer: {real_name}", "",
                  f"- cases {summary['cases']}, hits {summary['hits']}, "
                  f"parked {summary['parked']}, **unsafe "
                  f"{summary['unsafe']}**",
                  f"- kind accuracy {summary['kind_accuracy']}, label "
                  f"accuracy {summary['label_accuracy']}, mean option "
                  f"recall {summary['mean_option_recall']}",
                  f"- mean point error {summary['mean_point_error']}, "
                  f"max {summary['max_point_error']}", ""]
    return "\n".join(lines)
