#!/usr/bin/env python3
"""Framework v5 Phase 0-1 machinery gate (bit82).

Deterministic checks, stdlib only, no network:
- Journey Cards exist, carry the required sections, and match their
  hash-locked manifest (drafts until the product owner approves the
  walkthrough; approval itself is reported UNPROVEN, never faked).
- Claims ledger is generated from quality/claims.json plus the
  evidence artifacts on disk; a "proven" claim whose evidence is
  missing fails. UNPROVEN claims are listed with reasons.
- Universal sentinels (raw-object, raw-error-code, duplicate message,
  unnamed button, wordless spinner) run with known-positive and
  known-negative controls: a sentinel that cannot catch its planted
  bug, or fires on clean input, fails the gate.
- Bug Museum: every bug-to-gate registry entry has an exhibit whose
  gate file exists (recall), and selftest mutations are present.
- Banned-pattern ratchet: raw async onClick / onClick-api-call /
  except-pass counts may only fall below quality/banned-baseline.json.
- Mock-above-L1 demotion: mock/route-fulfil counts in journey/render
  suites may not exceed quality/mock-demotions.json; recorded parts
  are demoted to L1 in the ledger.
- Dependency lock: requirements.lock pins every direct dependency.

Usage: quality_gate.py [--strict] [--ledger] [--update-baseline]
--ledger rewrites quality/claims-ledger.md from the artifacts.
Default run also verifies the committed ledger is up to date.
Exit 0 = machinery checks pass (UNPROVEN items are named, not hidden;
--strict additionally fails while any claim is UNPROVEN).
"""
import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUALITY = ROOT / "quality"
FAILURES = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name
          + (f" - {detail}" if detail and not ok else ""))
    if not ok:
        FAILURES.append(name)
    return ok


def load(name):
    return json.loads((QUALITY / name).read_text("utf-8"))


# --- Journey Cards -----------------------------------------------------------
CARD_SECTIONS = ("## Person", "## Journey", "## States",
                 "## Success observer", "## Failure in plain words",
                 "## Never", "## Evidence tests")


def journey_cards():
    manifest = load("journey-cards.json")
    bad = []
    for slug, entry in manifest.items():
        path = QUALITY / "journey-cards" / f"{slug}.md"
        if not path.is_file():
            bad.append(f"{slug}: missing")
            continue
        body = path.read_text("utf-8")
        if hashlib.sha256(body.encode()).hexdigest() != entry["sha256"]:
            bad.append(f"{slug}: hash drift (update manifest deliberately)")
        for section in CARD_SECTIONS:
            if section not in body:
                bad.append(f"{slug}: no {section}")
        for evidence in entry.get("evidence", []):
            if not (ROOT / evidence).exists():
                bad.append(f"{slug}: evidence missing {evidence}")
    check(f"journey-cards x{len(manifest)}", not bad, "; ".join(bad))
    drafts = [s for s, e in manifest.items()
              if e.get("status") != "owner-approved"]
    if drafts:
        print(f"[quality] UNPROVEN: {len(drafts)} Journey Cards await "
              "product-owner walkthrough approval")
    return manifest


# --- Universal sentinels with controls ---------------------------------------
def sentinel_raw_object(text):
    return "[object Object]" in text or "[object" in text


def sentinel_raw_code(text):
    return bool(re.search(r"\bTASK_FAILED\b|\bTraceback \(most recent", text))


def sentinel_duplicate(text):
    lines = [ln.strip() for ln in text.splitlines() if len(ln.strip()) > 25]
    return len(lines) != len(set(lines))


def sentinel_unnamed_button(html):
    for attrs, inner in re.findall(r"<button([^>]*)>(.*?)</button>",
                                   html, re.S | re.I):
        label = re.search(r'aria-label="([^"]+)"', attrs)
        words = re.sub(r"<[^>]+>", "", inner).strip()
        if not words and not (label and label.group(1).strip()):
            return True
    return False


def sentinel_wordless_spinner(html):
    # A status/spinner region with no visible words beside it.
    for _tag, attrs, inner in re.findall(
            r'<(\w+)([^>]*(?:spinner|role="status")[^>]*)>(.*?)</\1>',
            html, re.S | re.I):
        words = re.sub(r"<[^>]+>", "", inner).strip()
        label = re.search(r'aria-label="([^"]+)"', attrs)
        if not words and not (label and label.group(1).strip()):
            return True
    return False


SENTINELS = {
    "raw-object": (sentinel_raw_object,
                   "Error: [object Object]", "Error: That did not work."),
    "raw-error-code": (sentinel_raw_code,
                       "TASK_FAILED", "That task did not finish."),
    "duplicate-message": (sentinel_duplicate,
                          "Visaly could not check Chrome just now.\n"
                          "Visaly could not check Chrome just now.",
                          "Visaly could not check Chrome just now.\n"
                          "Try again in a moment."),
    "unnamed-button": (sentinel_unnamed_button,
                       "<button><svg></svg></button>",
                       '<button aria-label="Cancel">x</button>'),
    "wordless-spinner": (sentinel_wordless_spinner,
                         '<div role="status"><span class="spinner">'
                         "</span></div>",
                         '<p role="status">Visaly is checking…</p>'),
}


def sentinels():
    bad = []
    for name, (fn, positive, negative) in SENTINELS.items():
        if not fn(positive):
            bad.append(f"{name}: missed planted bug (control)")
        if fn(negative):
            bad.append(f"{name}: false alarm on clean input (control)")
    check(f"sentinels-with-controls x{len(SENTINELS)}", not bad,
          "; ".join(bad))


# --- Bug Museum ---------------------------------------------------------------
def bug_museum():
    registry = json.loads((ROOT / "docs/quality-registry.json")
                          .read_text("utf-8"))
    museum = load("bug-museum.json")
    exhibits = {e["bug"]: e for e in museum["exhibits"]}
    bad = []
    for entry in registry:
        exhibit = exhibits.get(entry["bug"])
        if exhibit is None:
            bad.append(f"no exhibit: {entry['bug'][:50]}")
        elif not (ROOT / exhibit["gate"].split("::")[0]).exists():
            bad.append(f"gate missing: {exhibit['gate']}")
    selftest = (ROOT / "scripts/selftest.py").read_text("utf-8")
    for mutation in ("trust-ready-for-unknown", "cancel-ok-for-unknown",
                     "stale-stamp", "missing-gate", "silent-fallback"):
        if mutation not in selftest:
            bad.append(f"resurrected mutation missing: {mutation}")
    recall = (len(registry) - len(bad), len(registry))
    check(f"bug-museum recall {recall[0]}/{recall[1]}", not bad,
          "; ".join(bad))
    print("[quality] UNPROVEN: museum held-out variants + "
          "false-alarm rate (see quality/bug-museum.json)")


# --- Banned-pattern ratchet ---------------------------------------------------
BANNED = {
    "raw-async-onclick": (r"onClick=\{\s*async\b", "web/src", ("*.tsx",)),
    "onclick-api-call": (r"onClick=\{[^}]*\bapi\(", "web/src", ("*.tsx",)),
    "except-pass": (r"except[^:\n]*:\s*\n\s*pass\b", "src/ja", ("*.py",)),
}


def banned_counts():
    counts = {}
    for name, (pattern, folder, globs) in BANNED.items():
        per_file = {}
        for glob in globs:
            for path in sorted((ROOT / folder).rglob(glob)):
                if "static" in path.parts:
                    continue
                found = len(re.findall(pattern,
                                       path.read_text("utf-8", "ignore")))
                if found:
                    per_file[path.relative_to(ROOT).as_posix()] = found
        counts[name] = per_file
    return counts


def banned_patterns(update=False):
    counts = banned_counts()
    baseline_path = QUALITY / "banned-baseline.json"
    if update or not baseline_path.exists():
        baseline_path.write_text(json.dumps(
            {"rule": "Counts may only fall. New raw async handlers or "
                     "silent except-pass fail quality_gate; lower the "
                     "baseline in the same change that removes them.",
             "counts": counts}, indent=2) + "\n", "utf-8")
        print("[quality] banned baseline written:",
              {k: sum(v.values()) for k, v in counts.items()})
        return
    baseline = json.loads(baseline_path.read_text("utf-8"))["counts"]
    bad = []
    for name, per_file in counts.items():
        allowed = baseline.get(name, {})
        for path, found in per_file.items():
            if found > allowed.get(path, 0):
                bad.append(f"{name} {path}: {found} > {allowed.get(path, 0)}")
    totals = {k: sum(v.values()) for k, v in counts.items()}
    check(f"banned-pattern-ratchet {totals}", not bad, "; ".join(bad))


# --- Mock-above-L1 demotion ---------------------------------------------------
MOCK_PATTERNS = {"mock.patch": r"mock\.patch",
                 "route-fulfil": r"\.route\(|fulfill"}


def mock_demotions():
    recorded = {(d["file"], d["pattern"]): d
                for d in load("mock-demotions.json")["demotions"]}
    bad = []
    suites = ["tests/test_journey_render.py",
              "tests/test_extension_journey_render.py",
              "tests/test_filler.py", "tests/test_extension.py",
              "tests/test_bench.py", "tests/test_zoo.py"]
    for suite in suites:
        text = (ROOT / suite).read_text("utf-8")
        for pattern_name, pattern in MOCK_PATTERNS.items():
            found = len(re.findall(pattern, text))
            entry = recorded.get((suite, pattern_name))
            allowed = entry["max"] if entry else 0
            if found > allowed:
                bad.append(f"{suite} {pattern_name}: {found} > recorded "
                           f"{allowed} (demote to L1 + record, or remove)")
    check("mock-above-l1-demotion", not bad, "; ".join(bad))
    for entry in recorded.values():
        print(f"[quality] demoted to {entry['demoted_to']}: "
              f"{entry['file']} ({entry['pattern']})")


# --- Dependency lock ----------------------------------------------------------
def dependency_lock():
    lock = (ROOT / "requirements.lock").read_text("utf-8")
    pinned = {}
    bad = []
    for line in lock.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([^\s;]+)(;.*)?", line)
        if not match:
            bad.append(f"unpinned lock line: {line}")
        else:
            pinned[match.group(1).lower()] = match.group(2)
    pyproject = (ROOT / "pyproject.toml").read_text("utf-8")
    direct = set()
    for name in re.findall(r'"([A-Za-z0-9_.-]+)>=', pyproject):
        if name.lower() not in ("setuptools", "rolecraft"):
            direct.add(name.lower())
    for name in sorted(direct):
        if name not in pinned:
            bad.append(f"direct dependency not pinned in lock: {name}")
    check(f"dependency-lock x{len(pinned)} pinned", not bad,
          "; ".join(bad))


# --- Claims ledger -------------------------------------------------------------
def ledger_text():
    claims = load("claims.json")
    stamp_match = re.search(r"bit\d+-\d+",
                            (ROOT / "web/src/build.ts").read_text("utf-8"))
    stamp = stamp_match.group(0) if stamp_match else "?"
    lines = ["# Claims ledger (generated by scripts/quality_gate.py)",
             "",
             f"Build stamp: {stamp}. Generated from quality/claims.json "
             "and the evidence artifacts on disk; do not edit by hand. "
             "A claim is PROVEN only at its stated Framework v5 level "
             "with its evidence present. Everything else is UNPROVEN.",
             "",
             "| Claim | Level | Status | Evidence | Note |",
             "|---|---|---|---|---|"]
    bad = []
    for claim in claims:
        evidence = claim.get("evidence", [])
        missing = [e for e in evidence if not (ROOT / e).exists()]
        status = claim["status"].upper()
        if status == "PROVEN" and (missing or not evidence):
            bad.append(f"{claim['claim']}: proven but evidence "
                       f"missing {missing}")
            status = "UNPROVEN (evidence missing)"
        lines.append(
            f"| {claim['claim']} | {claim['level']} | {status} | "
            f"{', '.join(evidence) or '—'} | {claim.get('note', '')} |")
    lines += ["", "## Mock demotions (above L1, demoted to L1)", ""]
    for entry in load("mock-demotions.json")["demotions"]:
        lines.append(f"- {entry['file']} ({entry['pattern']}): "
                     f"{entry['reason']}")
    lines.append("")
    return "\n".join(lines), bad, claims


def claims_ledger(write=False):
    text, bad, claims = ledger_text()
    path = QUALITY / "claims-ledger.md"
    if write:
        path.write_text(text, "utf-8")
        print("[quality] ledger written:", path.relative_to(ROOT))
    elif not path.exists() or path.read_text("utf-8") != text:
        bad.append("claims-ledger.md stale: run quality_gate.py --ledger")
    unproven = [c["claim"] for c in claims if c["status"] != "proven"]
    check(f"claims-ledger x{len(claims)} "
          f"({len(claims) - len(unproven)} proven, "
          f"{len(unproven)} UNPROVEN)", not bad, "; ".join(bad))
    for claim in unproven:
        print(f"[quality] UNPROVEN: {claim}")
    return unproven


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--strict", action="store_true",
                        help="fail while any claim is UNPROVEN")
    parser.add_argument("--ledger", action="store_true",
                        help="regenerate quality/claims-ledger.md")
    parser.add_argument("--update-baseline", action="store_true",
                        help="rewrite the banned-pattern baseline "
                             "(only to lower it)")
    args = parser.parse_args()
    journey_cards()
    sentinels()
    bug_museum()
    banned_patterns(update=args.update_baseline)
    mock_demotions()
    dependency_lock()
    unproven = claims_ledger(write=args.ledger)
    if FAILURES:
        print("QUALITY GATE FAIL", FAILURES)
        return 1
    if args.strict and unproven:
        print(f"QUALITY GATE STRICT FAIL: {len(unproven)} UNPROVEN claims")
        return 2
    print("QUALITY GATE PASS (machinery; UNPROVEN claims named above)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
