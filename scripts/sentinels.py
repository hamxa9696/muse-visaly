#!/usr/bin/env python3
"""Framework v5 universal sentinels (bit83, workstream B).

Eight sentinel classes run over a *page snapshot* dict, so the same
checks work on a live Chromium screen (collected by SNAPSHOT_JS via
``page.evaluate`` in tests/test_journey_render.py), on a saved JSON
snapshot, and on Bug Museum held-out variants (scripts/museum_heldout.py)
without any of them knowing about the others.

Snapshot schema (every key optional; missing means "not observed",
never silently treated as clean evidence for a claim):

    {
      "name": "documents",              # screen label for reports
      "url": "http://127.0.0.1:8765/",
      "text": "visible body text",
      "messages": ["toast / alert texts"],
      "blocks": [{"text": "paragraph text", "context": "section id"}],
      # duplicate is judged within a context: the same status line
      # in four different document slots is design, not duplication
      "controls": [{"tag": "button", "label": "Continue",
                    "visible": true, "disabled": false,
                    "href": null, "actionable": true,
                    "parent_id": 3, "region": "footer",
                    "rect": {"x": 0, "y": 0, "width": 80, "height": 32}}],
      "timers": [{"label": "Waiting for Codex", "text": "0:00",
                  "kind": "timer"|"status", "running": true,
                  "elapsed_s": 12,
                  "samples": [{"at_s": 0.0, "value_s": 0},
                              {"at_s": 5.0, "value_s": 0}]}],
      "lists": [{"name": "steps", "items": ["1. Documents", ...],
                 "sorted_by": "asc"|"desc"|null,
                 "expected_order": [...]|null}],
      "layout": {"viewport": {"width": 1280, "height": 800},
                 "scroll_width": 1280,
                 "elements": [{"label": "...", "visible": true,
                               "rect": {...}}]},
      "perf": {"load_ms": 900, "long_tasks_ms": [120],
               "slowest_resource_ms": 300,
               "budgets": {"load_ms": 15000, "long_task_ms": 2000,
                           "resource_ms": 10000}},
      "console_errors": ["..."],
      "network_errors": [{"status": 500, "url": "..."}],
      "duplicate_allowlist": ["exact repeated line that is intended"]
    }

Each sentinel ships a known-positive and known-negative control.
A sentinel that misses its planted bug, or fires on its clean
control, fails scripts/quality_gate.py: a detector that cannot
prove it can detect proves nothing.

False-alarm tracking lives in quality/sentinel-stats.json. Runs are
recorded only when a caller asks (``record_run`` / the render test
with VISALY_SENTINEL_STATS=1), so CI never dirties the tree; a human
adjudicates a finding as a false alarm with
``sentinels.py --false-alarm <class> --note "..."``.

Usage:
  sentinels.py --controls            # prove every detector detects
  sentinels.py --snapshot FILE.json  # check one saved snapshot
  sentinels.py --init-stats          # (re)create sentinel-stats.json
  sentinels.py --false-alarm NAME --note TEXT
Exit 0 = no findings / controls pass; 1 = findings or control failure.
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATS_PATH = ROOT / "quality" / "sentinel-stats.json"

CLASSES = ("raw-text", "dead-button", "frozen-timer", "duplicate",
           "console-network", "layout", "sort", "performance")


def _finding(cls, detail):
    return {"sentinel": cls, "detail": detail}


def _norm(text):
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


# --- 1. raw-text ---------------------------------------------------------------
# Machine words a person should never see: stringified objects, raw
# error codes, stack traces, JS sentinels, dumped JSON error bodies.
RAW_PATTERNS = (
    (r"\[object [^\]]*\]", "stringified object"),
    (r"\bTASK_FAILED\b", "raw task code"),
    (r"\b[A-Z][A-Z0-9_]{2,}_(?:FAILED|ERROR|DENIED)\b", "raw error code"),
    (r"Traceback \(most recent call last\)", "Python traceback"),
    (r"\bTypeError: .* is not a function\b", "raw JS error"),
    (r"\bundefined\b", "undefined"),
    (r"\bNaN\b", "NaN"),
    (r"(?m)^\s*null\s*$", "bare null"),
    (r'\{\s*"(?:detail|error|message)"\s*:', "dumped JSON error body"),
    (r"\bHTTP \d{3}\b.*\b(?:Internal Server Error|Bad Gateway)\b",
     "raw HTTP error"),
)


def sentinel_raw_text(snapshot):
    text = snapshot.get("text") or ""
    findings = []
    for pattern, label in RAW_PATTERNS:
        match = re.search(pattern, text)
        if match:
            findings.append(_finding(
                "raw-text", f"{label} on screen: {match.group(0)[:80]!r}"))
    return findings


# --- 2. dead-button ------------------------------------------------------------
# A visible control a person can see but cannot use or cannot name:
# no accessible label, a placeholder href, explicitly not actionable,
# or zero-size. React handlers are not observable from a snapshot, so
# "has a handler" is never guessed: only explicit dead signals fire.
def sentinel_dead_button(snapshot):
    findings = []
    for control in snapshot.get("controls") or []:
        if not control.get("visible", True):
            continue
        label = _norm(control.get("label"))
        tag = control.get("tag") or "control"
        href = control.get("href")
        rect = control.get("rect") or {}
        if not label:
            where = ""
            if rect:
                where = (f" at {rect.get('x', 0):.0f},"
                         f"{rect.get('y', 0):.0f} "
                         f"{rect.get('width', 0):.0f}x"
                         f"{rect.get('height', 0):.0f}")
            cls = str(control.get("class_name") or "")[:60]
            findings.append(_finding(
                "dead-button",
                f"unnamed visible {tag}{where}"
                + (f" class={cls!r}" if cls else "")))
        elif href is not None and str(href).strip() in (
                "", "#", "javascript:void(0)", "javascript:;"):
            findings.append(_finding(
                "dead-button",
                f"{tag} {label[:40]!r} points nowhere ({href!r})"))
        elif control.get("actionable") is False \
                and not control.get("disabled"):
            findings.append(_finding(
                "dead-button",
                f"{tag} {label[:40]!r} looks usable but does nothing"))
        elif rect and (not rect.get("width") or not rect.get("height")):
            findings.append(_finding(
                "dead-button",
                f"{tag} {label[:40]!r} has zero size"))
    return findings


# --- 3. frozen-timer -----------------------------------------------------------
# A waiting clock that does not move (the live 0:00-forever bug), a
# displayed elapsed far behind the real elapsed, or a visible
# spinner/status region with no words beside it.
def _timer_value(timer):
    if timer.get("value_s") is not None:
        return float(timer["value_s"])
    match = re.search(r"(\d+):(\d{2})(?::(\d{2}))?",
                      str(timer.get("text") or ""))
    if not match:
        return None
    first, second, third = match.groups()
    if third is not None:
        return int(first) * 3600 + int(second) * 60 + int(third)
    return int(first) * 60 + int(second)


def sentinel_frozen_timer(snapshot):
    findings = []
    for timer in snapshot.get("timers") or []:
        label = (timer.get("label") or timer.get("text")
                 or "waiting indicator")
        if timer.get("kind") == "status":
            if not _norm(timer.get("text")) \
                    and not _norm(timer.get("aria_label")):
                findings.append(_finding(
                    "frozen-timer",
                    "visible spinner/status with no words beside it"))
            continue
        samples = timer.get("samples") or []
        values = [(float(s["at_s"]), float(s["value_s"]))
                  for s in samples
                  if s.get("at_s") is not None
                  and s.get("value_s") is not None]
        if len(values) >= 2 and timer.get("running", True):
            span = values[-1][0] - values[0][0]
            if span >= 3 and len({v for _at, v in values}) == 1:
                findings.append(_finding(
                    "frozen-timer",
                    f"timer {str(label)[:40]!r} stuck at "
                    f"{values[0][1]:.0f}s over {span:.0f}s of waiting"))
                continue
        shown = _timer_value(timer)
        elapsed = timer.get("elapsed_s")
        if shown is not None and elapsed is not None \
                and float(elapsed) - shown > 3:
            findings.append(_finding(
                "frozen-timer",
                f"timer {str(label)[:40]!r} shows {shown:.0f}s but "
                f"{float(elapsed):.0f}s have passed"))
    return findings


# --- 4. duplicate --------------------------------------------------------------
# The same message twice (duplicated legal text, stacked identical
# toasts). Short repeated labels (nav + heading) are normal; only
# sentence-length lines and explicit messages count.
def sentinel_duplicate(snapshot):
    allow = {_norm(item)
             for item in snapshot.get("duplicate_allowlist") or []}
    findings = []
    seen = {}
    for message in snapshot.get("messages") or []:
        key = _norm(message)
        if len(key) >= 10 and key not in allow:
            seen[key] = seen.get(key, 0) + 1
    for key, count in seen.items():
        if count > 1:
            findings.append(_finding(
                "duplicate", f"message shown {count}x: {key[:80]!r}"))
    blocks = snapshot.get("blocks")
    if blocks:
        # Context-aware: identical text in different sections (four
        # document slots each saying "Nothing received yet") is
        # intended repetition; twice in one section is duplication.
        grouped = {}
        for block in blocks:
            key = (str(block.get("context") or ""), _norm(block.get("text")))
            if len(key[1]) > 30 and key[1] not in allow:
                grouped[key] = grouped.get(key, 0) + 1
        for (_context, key), count in grouped.items():
            if count > 1 and key not in seen:
                findings.append(_finding(
                    "duplicate",
                    f"line shown {count}x in one section: {key[:80]!r}"))
        return findings
    lines = {}
    for line in str(snapshot.get("text") or "").splitlines():
        key = _norm(line)
        if len(key) > 30 and key not in allow:
            lines[key] = lines.get(key, 0) + 1
    for key, count in lines.items():
        if count > 1 and key not in seen:
            findings.append(_finding(
                "duplicate", f"line shown {count}x: {key[:80]!r}"))
    return findings


# --- 5. console-network --------------------------------------------------------
def sentinel_console_network(snapshot):
    findings = []
    for error in snapshot.get("console_errors") or []:
        text = error.get("text") if isinstance(error, dict) else error
        if text and "favicon" not in str(text):
            findings.append(_finding(
                "console-network", f"console error: {str(text)[:120]}"))
    for error in snapshot.get("network_errors") or []:
        if isinstance(error, dict):
            status, url = error.get("status"), error.get("url") or ""
            failed = error.get("failed")
        else:
            status, url, failed = None, str(error), True
        if "favicon" in str(url):
            continue
        if failed or (status is not None and int(status) >= 400):
            findings.append(_finding(
                "console-network",
                f"network failure: HTTP {status} {str(url)[:100]}"))
    return findings


# --- 6. layout -----------------------------------------------------------------
# Horizontal overflow, visible elements pushed off-screen sideways,
# and sibling controls stacked on top of each other. Overlap is only
# judged between siblings (same parent_id): a sticky footer over
# scrolled content is a design choice other gates check precisely.
def _rect(item):
    rect = item.get("rect") or {}
    return (float(rect.get("x") or 0), float(rect.get("y") or 0),
            float(rect.get("width") or 0), float(rect.get("height") or 0))


def sentinel_layout(snapshot):
    layout = snapshot.get("layout") or {}
    viewport = layout.get("viewport") or {}
    width = float(viewport.get("width") or 0)
    findings = []
    scroll_width = layout.get("scroll_width")
    if width and scroll_width and float(scroll_width) > width + 1:
        findings.append(_finding(
            "layout",
            f"page scrolls sideways: content {float(scroll_width):.0f}px "
            f"in a {width:.0f}px window"))
    elements = [e for e in layout.get("elements") or []
                if e.get("visible", True)]
    if width:
        for element in elements:
            x, _y, w, _h = _rect(element)
            if w and (x < -2 or x + w > width + 2):
                findings.append(_finding(
                    "layout",
                    f"{str(element.get('label') or 'element')[:40]!r} "
                    f"sticks out sideways (x={x:.0f}, right={x + w:.0f}, "
                    f"window={width:.0f})"))
    controls = [c for c in snapshot.get("controls") or []
                if c.get("visible", True) and c.get("parent_id") is not None]
    for i, first in enumerate(controls):
        fx, fy, fw, fh = _rect(first)
        if not fw or not fh:
            continue
        for second in controls[i + 1:]:
            if second.get("parent_id") != first.get("parent_id"):
                continue
            sx, sy, sw, sh = _rect(second)
            if not sw or not sh:
                continue
            overlap_w = min(fx + fw, sx + sw) - max(fx, sx)
            overlap_h = min(fy + fh, sy + sh) - max(fy, sy)
            if overlap_w > 0 and overlap_h > 0 and \
                    overlap_w * overlap_h > 0.5 * min(fw * fh, sw * sh):
                findings.append(_finding(
                    "layout",
                    f"sibling controls overlap: "
                    f"{str(first.get('label'))[:30]!r} over "
                    f"{str(second.get('label'))[:30]!r}"))
    return findings


# --- 7. sort -------------------------------------------------------------------
def _natural_key(item):
    parts = re.split(r"(\d+(?:\.\d+)?)", _norm(item))
    return tuple((0, float(p)) if re.fullmatch(r"\d+(?:\.\d+)?", p)
                 else (1, p) for p in parts if p != "")


def sentinel_sort(snapshot):
    findings = []
    for lst in snapshot.get("lists") or []:
        items = [str(i) for i in lst.get("items") or []]
        name = lst.get("name") or "list"
        expected = lst.get("expected_order")
        if expected is not None and [_norm(i) for i in items] != \
                [_norm(i) for i in expected]:
            findings.append(_finding(
                "sort", f"{name} order {items} != expected {expected}"))
            continue
        direction = lst.get("sorted_by")
        if direction in ("asc", "desc") and len(items) > 1:
            ordered = sorted(items, key=_natural_key,
                             reverse=direction == "desc")
            if [_norm(i) for i in items] != [_norm(i) for i in ordered]:
                findings.append(_finding(
                    "sort",
                    f"{name} claims {direction} order but is {items}"))
            continue
        # Numbered steps (1. Documents, 2. Writer, ...) must ascend.
        numbers = []
        for item in items:
            match = re.match(r"\s*(\d+)[.)]\s+\S", item)
            numbers.append(int(match.group(1)) if match else None)
        if len(items) >= 3 and all(n is not None for n in numbers) \
                and max(numbers) <= len(items) + 1 \
                and numbers != sorted(numbers):
            findings.append(_finding(
                "sort", f"{name} numbered steps out of order: {numbers}"))
    return findings


# --- 8. performance ------------------------------------------------------------
# Generous budgets by default: this catches a wedged page (multi-second
# main-thread block, a load that never finishes), not CI jitter.
DEFAULT_BUDGETS = {"load_ms": 15000, "long_task_ms": 2000,
                   "resource_ms": 10000}


def sentinel_performance(snapshot):
    perf = snapshot.get("perf") or {}
    budgets = {**DEFAULT_BUDGETS, **(perf.get("budgets") or {})}
    findings = []
    load = perf.get("load_ms")
    if load is not None and float(load) > budgets["load_ms"]:
        findings.append(_finding(
            "performance",
            f"page load {float(load):.0f}ms over budget "
            f"{budgets['load_ms']}ms"))
    for task in perf.get("long_tasks_ms") or []:
        if float(task) > budgets["long_task_ms"]:
            findings.append(_finding(
                "performance",
                f"main thread blocked {float(task):.0f}ms "
                f"(budget {budgets['long_task_ms']}ms)"))
    slowest = perf.get("slowest_resource_ms")
    if slowest is not None and float(slowest) > budgets["resource_ms"]:
        findings.append(_finding(
            "performance",
            f"slowest resource {float(slowest):.0f}ms over budget "
            f"{budgets['resource_ms']}ms"))
    return findings


SENTINELS = {
    "raw-text": sentinel_raw_text,
    "dead-button": sentinel_dead_button,
    "frozen-timer": sentinel_frozen_timer,
    "duplicate": sentinel_duplicate,
    "console-network": sentinel_console_network,
    "layout": sentinel_layout,
    "sort": sentinel_sort,
    "performance": sentinel_performance,
}

_CLEAN = {
    "name": "control-clean", "text": "Welcome to Visaly\nContinue",
    "messages": ["Your CV was received."],
    "blocks": [{"text": "Nothing received in this slot yet.",
                "context": "slot-cv"},
               {"text": "Nothing received in this slot yet.",
                "context": "slot-letters"}],
    "controls": [{"tag": "button", "label": "Continue", "visible": True,
                  "parent_id": 1,
                  "rect": {"x": 10, "y": 10, "width": 90, "height": 36}}],
    "timers": [{"label": "Waiting", "text": "0:05", "kind": "timer",
                "running": True,
                "samples": [{"at_s": 0, "value_s": 0},
                            {"at_s": 5, "value_s": 5}]}],
    "lists": [{"name": "steps",
               "items": ["1. Documents", "2. Writer", "3. Goals"]}],
    "layout": {"viewport": {"width": 1280, "height": 800},
               "scroll_width": 1280,
               "elements": [{"label": "Continue", "visible": True,
                             "rect": {"x": 10, "y": 10,
                                      "width": 90, "height": 36}}]},
    "perf": {"load_ms": 800, "long_tasks_ms": [90],
             "slowest_resource_ms": 250},
    "console_errors": ["Failed to load favicon.ico"],
    "network_errors": [{"status": 404, "url": "/favicon.ico"}],
}

# Known-positive (planted bug must fire) / known-negative (clean
# control must not) per class. Controls are minimal snapshots that
# differ from _CLEAN only in the planted fault.
CONTROLS = {
    "raw-text": ({**_CLEAN, "text": "Error: [object Object]"}, _CLEAN),
    "dead-button": (
        {**_CLEAN, "controls": [{"tag": "button", "label": "",
                                 "visible": True, "parent_id": 1,
                                 "rect": {"x": 0, "y": 0,
                                          "width": 40, "height": 40}}]},
        _CLEAN),
    "frozen-timer": (
        {**_CLEAN, "timers": [{"label": "Waiting for Codex",
                               "text": "0:00", "kind": "timer",
                               "running": True,
                               "samples": [{"at_s": 0, "value_s": 0},
                                           {"at_s": 6, "value_s": 0}]}]},
        _CLEAN),
    "duplicate": (
        {**_CLEAN, "messages": ["Visaly could not check Chrome just now.",
                                "Visaly could not check Chrome just now."]},
        _CLEAN),
    "console-network": (
        {**_CLEAN, "console_errors": ["TypeError: x is not a function"],
         "network_errors": [{"status": 500, "url": "/api/setup"}]},
        _CLEAN),
    "layout": (
        {**_CLEAN, "layout": {"viewport": {"width": 1280, "height": 800},
                              "scroll_width": 1600, "elements": []}},
        _CLEAN),
    "sort": (
        {**_CLEAN, "lists": [{"name": "steps",
                              "items": ["1. Documents", "3. Goals",
                                        "2. Writer"]}]},
        _CLEAN),
    "performance": (
        {**_CLEAN, "perf": {"load_ms": 30000, "long_tasks_ms": [4000],
                            "slowest_resource_ms": 250}},
        _CLEAN),
}


def run_controls():
    """{class: (positive_fired, negative_clean)} for every sentinel."""
    results = {}
    for name in CLASSES:
        positive, negative = CONTROLS[name]
        results[name] = (bool(SENTINELS[name](positive)),
                         not SENTINELS[name](negative))
    return results


def run_all(snapshot):
    """Every finding from every sentinel class, in class order."""
    findings = []
    for name in CLASSES:
        findings.extend(SENTINELS[name](snapshot))
    return findings


# --- False-alarm tracking --------------------------------------------------------
def _blank_stats():
    controls = run_controls()
    return {
        "rule": "Counters move only via sentinels.py record/false-alarm "
                "calls (render test: VISALY_SENTINEL_STATS=1). A finding "
                "is a false alarm only when a human adjudicates it so; "
                "false_alarm_rate = false_alarms / findings, null until "
                "the first finding.",
        "sentinels": {
            name: {"runs": 0, "findings": 0, "false_alarms": 0,
                   "false_alarm_rate": None, "last_screen": None,
                   "controls": {
                       "positive": "pass" if controls[name][0] else "FAIL",
                       "negative": "pass" if controls[name][1] else "FAIL"}}
            for name in CLASSES},
    }


def load_stats(path=STATS_PATH):
    path = Path(path)
    if path.is_file():
        return json.loads(path.read_text("utf-8"))
    return _blank_stats()


def _save_stats(stats, path):
    for entry in stats["sentinels"].values():
        entry["false_alarm_rate"] = (
            round(entry["false_alarms"] / entry["findings"], 4)
            if entry["findings"] else None)
    stats["updated_at"] = datetime.now(timezone.utc).isoformat(
        timespec="seconds")
    Path(path).write_text(json.dumps(stats, indent=2) + "\n", "utf-8")


def record_run(findings, screen="", path=STATS_PATH):
    """Count one screen checked by every sentinel + its findings."""
    stats = load_stats(path)
    by_class = {}
    for finding in findings:
        by_class[finding["sentinel"]] = \
            by_class.get(finding["sentinel"], 0) + 1
    for name in CLASSES:
        entry = stats["sentinels"].setdefault(
            name, _blank_stats()["sentinels"][name])
        entry["runs"] += 1
        entry["findings"] += by_class.get(name, 0)
        entry["last_screen"] = screen or entry.get("last_screen")
    _save_stats(stats, path)
    return stats


def mark_false_alarm(name, note="", path=STATS_PATH):
    if name not in CLASSES:
        raise ValueError(f"unknown sentinel class: {name}")
    stats = load_stats(path)
    entry = stats["sentinels"][name]
    entry["false_alarms"] += 1
    entry.setdefault("false_alarm_notes", []).append(
        {"note": note, "at": datetime.now(timezone.utc).isoformat(
            timespec="seconds")})
    _save_stats(stats, path)
    return stats


# --- Live-page collector ---------------------------------------------------------
# Evaluated in the page by the render journey; returns one snapshot.
# Timer samples accumulate on window across calls, so successive
# screens prove a waiting clock actually advances.
SNAPSHOT_JS = r"""
() => {
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    if (!(r.width > 0 && r.height > 0 && s.display !== 'none'
      && s.visibility !== 'hidden')) return false;
    // Closed <details> children keep rects in Chromium but are
    // not shown (bit84 pairing screen false positive).
    if (el.checkVisibility) {
      return el.checkVisibility(
        {checkOpacity: true, checkVisibilityCSS: true});
    }
    return true;
  };
  const rect = (el) => { const r = el.getBoundingClientRect();
    return {x: r.x, y: r.y, width: r.width, height: r.height}; };
  const label = (el) => (el.getAttribute('aria-label')
    || el.innerText || el.value || el.title
    || el.getAttribute('placeholder') || '').trim();
  const parents = new Map();
  const parentId = (el) => {
    const p = el.parentElement;
    if (!p) return null;
    if (!parents.has(p)) parents.set(p, parents.size);
    return parents.get(p);
  };
  const controlEls = [...document.querySelectorAll(
    "button, a[href], input[type='button'], input[type='submit'], "
    + "[role='button']")].filter(visible);
  const controls = controlEls.map((el) => ({
    tag: el.tagName.toLowerCase(), label: label(el), visible: true,
    disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true',
    href: el.tagName === 'A' ? el.getAttribute('href') : null,
    parent_id: parentId(el),
    region: (el.closest('footer,nav,header,main') || {}).tagName || null,
    rect: rect(el), class_name: el.className || '',
  }));
  const messages = [...document.querySelectorAll(
    "[role='alert'], [class*='toast']")].filter(visible)
    .map((el) => el.innerText.trim()).filter(Boolean);
  const contexts = new Map();
  const contextId = (el) => {
    const ctx = el.closest("section, [role='alert'], form, main")
      || document.body;
    const name = ctx.getAttribute && (ctx.getAttribute('aria-label')
      || ctx.id);
    if (name) return name;
    if (!contexts.has(ctx)) contexts.set(ctx, contexts.size);
    return 'ctx-' + contexts.get(ctx);
  };
  const blocks = [...document.querySelectorAll(
    "p, li, h1, h2, h3, h4, [role='alert']")].filter(visible)
    .map((el) => ({text: (el.innerText || '').trim(),
                   context: contextId(el)}))
    .filter((b) => b.text.length > 30);
  // Timers: leaf elements showing m:ss; status: visible spinner/status
  // regions (empty aria-live boxes have no size and are excluded).
  const store = window.__visalySentinelTimers
    || (window.__visalySentinelTimers = {});
  const now = performance.now() / 1000;
  const timers = [];
  const timeRe = /\b(\d+):(\d{2})(?::(\d{2}))?\b/;
  for (const el of document.querySelectorAll('body *')) {
    if (!visible(el) || el.children.length > 2) continue;
    const text = (el.innerText || '').trim();
    const m = text.match(timeRe);
    if (!m || text.length > 120) continue;
    if ([...el.children].some((c) => timeRe.test(c.innerText || ''))) {
      continue;
    }
    const value = m[3] !== undefined
      ? +m[1] * 3600 + +m[2] * 60 + +m[3] : +m[1] * 60 + +m[2];
    const key = text.replace(timeRe, '#').slice(0, 80);
    const samples = store[key] || (store[key] = []);
    samples.push({at_s: now, value_s: value});
    if (samples.length > 20) samples.shift();
    timers.push({label: key, text, kind: 'timer', running: true,
                 samples: [...samples]});
  }
  for (const el of document.querySelectorAll(
      "[role='status'], .spinner, [aria-busy='true']")) {
    if (!visible(el)) continue;
    const r = el.getBoundingClientRect();
    // sr-only live regions are 1px announcements, not spinners.
    if (r.width <= 2 || r.height <= 2) continue;
    // A spinner nested in a worded status line has words beside it;
    // judge the outer region once, not the icon alone.
    if (el.parentElement
        && el.parentElement.closest("[role='status']")) continue;
    let text = (el.innerText || '').trim();
    if (!text && el.parentElement) {
      const beside = (el.parentElement.innerText || '').trim();
      if (beside && beside.length < 200) text = beside;
    }
    timers.push({label: 'status', kind: 'status', text,
                 aria_label: el.getAttribute('aria-label') || ''});
  }
  const lists = [...document.querySelectorAll(
    "ul, ol, [role='list'], table")].filter(visible).map((el) => ({
      name: el.getAttribute('aria-label') || el.id
        || el.tagName.toLowerCase(),
      items: [...el.querySelectorAll(
        ":scope > li, :scope > [role='listitem'], tbody tr")]
        .map((li) => (li.innerText || '').trim().split('\n')[0])
        .filter(Boolean),
      sorted_by: el.getAttribute('data-sort')
        || (el.querySelector('[aria-sort="ascending"]') ? 'asc'
          : el.querySelector('[aria-sort="descending"]') ? 'desc' : null),
    })).filter((l) => l.items.length > 1);
  const nav = performance.getEntriesByType('navigation')[0];
  const resources = performance.getEntriesByType('resource');
  return {
    name: document.title, url: location.href,
    text: document.body ? document.body.innerText : '',
    messages, blocks, controls, timers, lists,
    layout: {
      viewport: {width: innerWidth, height: innerHeight},
      scroll_width: document.documentElement.scrollWidth,
      elements: controls.map((c) => ({label: c.label, visible: true,
                                      rect: c.rect})),
    },
    perf: {
      load_ms: nav ? nav.duration : null,
      long_tasks_ms: performance.getEntriesByType('longtask')
        .map((e) => e.duration),
      slowest_resource_ms: resources.length
        ? Math.max(...resources.map((e) => e.duration)) : null,
    },
  };
}
"""


def check_page(page, screen="", errors=None, classes=None):
    """Run the sentinels over one live Playwright page (bit 84).

    Every L4 screen — app journey, timer, pairing, extension
    options/popup/panel, employer-form fixtures — goes through
    this one hook, so no screen is sentinel-free by accident.
    ``classes`` narrows which findings are returned (employer
    fixtures own their layout/duplicates; Visaly owns the raw
    words and console errors it injects there). Stats recording
    still counts the full run when VISALY_SENTINEL_STATS is set.
    Returns the findings list; the caller asserts it empty.
    """
    snapshot = page.evaluate(SNAPSHOT_JS)
    snapshot["name"] = screen or snapshot.get("name") or ""
    snapshot["console_errors"] = list(errors or [])
    findings = run_all(snapshot)
    if os.environ.get("VISALY_SENTINEL_STATS"):
        record_run(findings, screen=snapshot["name"])
    if classes is not None:
        findings = [f for f in findings if f["sentinel"] in classes]
    return findings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--controls", action="store_true",
                        help="run known-positive/negative controls")
    parser.add_argument("--snapshot", metavar="FILE",
                        help="check one saved snapshot JSON")
    parser.add_argument("--init-stats", action="store_true",
                        help="write quality/sentinel-stats.json afresh")
    parser.add_argument("--false-alarm", metavar="CLASS",
                        help="record one adjudicated false alarm")
    parser.add_argument("--note", default="")
    args = parser.parse_args(argv)
    if args.init_stats:
        _save_stats(_blank_stats(), STATS_PATH)
        print(f"[sentinels] stats written: {STATS_PATH}")
        return 0
    if args.false_alarm:
        mark_false_alarm(args.false_alarm, args.note)
        print(f"[sentinels] false alarm recorded: {args.false_alarm}")
        return 0
    if args.snapshot:
        snapshot = json.loads(Path(args.snapshot).read_text("utf-8"))
        findings = run_all(snapshot)
        for finding in findings:
            print(f"FINDING {finding['sentinel']}: {finding['detail']}")
        print(f"[sentinels] {len(findings)} finding(s) over "
              f"{len(CLASSES)} classes")
        return 1 if findings else 0
    # Default and --controls: prove every detector detects.
    results = run_controls()
    bad = []
    for name in CLASSES:
        positive, negative = results[name]
        print(f"{'PASS' if positive and negative else 'FAIL'} "
              f"sentinel {name} "
              f"(planted bug {'caught' if positive else 'MISSED'}, "
              f"clean control {'quiet' if negative else 'FALSE ALARM'})")
        if not (positive and negative):
            bad.append(name)
    if bad:
        print("SENTINEL CONTROLS FAIL", bad)
        return 1
    print(f"SENTINEL CONTROLS PASS x{len(CLASSES)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
