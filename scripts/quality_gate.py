#!/usr/bin/env python3
"""Framework v5 Phase 0-1 machinery gate (bit82).

Deterministic checks, stdlib only, no network:
- Journey Cards exist, carry every Framework v5 Appendix A section
  (tier, goal, entry points, per-step idle/loading/empty/partial/
  error/success/recovery states, effects/proof observer table,
  performance budget, Appendix B Petty Bug Checklist x20 each mapped
  to an existing test id or UNPROVEN, UX overrides, reference
  screens), and match their hash-locked manifest (drafts until the
  product owner approves the walkthrough; approval itself is
  reported UNPROVEN, never faked).
- Claims ledger is generated from quality/claims.json plus the
  evidence artifacts on disk; a "proven" claim whose evidence is
  missing fails. UNPROVEN claims are listed with reasons.
- Universal sentinels (raw-object, raw-error-code, duplicate message,
  unnamed button, wordless spinner) run with known-positive and
  known-negative controls: a sentinel that cannot catch its planted
  bug, or fires on clean input, fails the gate.
- Bug Museum: every bug-to-gate registry entry has an exhibit whose
  gate file exists (recall), and selftest mutations are present.
- Bit83 workstream B: the eight snapshot sentinel classes
  (scripts/sentinels.py) pass their controls and their false-alarm
  stats file is well-formed; the museum held-out commitment is
  hashes-only and honestly UNPROVEN while empty; the Gate R harness
  and design doc name all six machine snapshots.
- Banned-pattern ratchet: raw async onClick / onClick-api-call /
  except-pass counts may only fall below quality/banned-baseline.json.
- Mock-above-L1 demotion: mock/route-fulfil counts in journey/render
  suites may not exceed quality/mock-demotions.json; recorded parts
  are demoted to L1 in the ledger.
- Dependency lock: requirements.lock pins every direct dependency,
- Pins: scripts/verify_pins.py verifies the Python lock and the
  web lock's integrity hashes (hash-locking/signing UNPROVEN,
  see docs/INSTALLER-PINNING-SIGNING.md).

Usage: quality_gate.py [--strict] [--ledger] [--update-baseline]
--ledger rewrites quality/claims-ledger.md from the artifacts.
Default run also verifies the committed ledger is up to date.
Exit 0 = machinery checks pass (UNPROVEN items are named, not hidden;
--strict additionally fails while any claim is UNPROVEN).
"""
import argparse
import ast
import hashlib
import importlib.util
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


# --- Journey Cards (Framework v5 Appendix A) ---------------------------------
CARD_SECTIONS = ("## Person", "## Goal", "## Entry points", "## Journey",
                 "## Steps and states", "## States",
                 "## Effects and proof", "## Performance budget",
                 "## Petty Bug Checklist (Appendix B)",
                 "## UX contract overrides", "## Reference screens",
                 "## Success observer", "## Failure in plain words",
                 "## Never", "## Evidence tests",
                 "## Approved by / date / hash")
CARD_STATES = ("idle", "loading", "empty", "partial", "error",
               "success", "recovery")
# Appendix B, verbatim: every card answers all 20, each mapped to an
# existing test id (tests/<file>.py::test_<name>) or UNPROVEN.
# "N/A" needs product-owner approval, so the gate rejects it.
PETTY_CHECKLIST = (
    "Double-click or rapid repeated clicks",
    "Empty, huge, Unicode or Japanese input; paths with spaces",
    "A slow response (over 3 s) and timeouts",
    "Offline, or the network drops mid-step",
    "A permission declined, then granted later",
    "An older version installed, or an old server still running",
    "A second instance of the app running",
    "The app is closed or restarted mid-flow",
    "Partial failure (some parts succeed)",
    "Back, refresh, or a reopen after a week",
    "Errors shown in human language",
    "Every control visibly responds, or is visibly disabled",
    "Every timer or counter actually moves",
    "Lists have a declared sort order",
    "No message appears twice",
    "External actions open the correct target "
    "(the user's Chrome, the user's folder)",
    "Timezone and date edges",
    "Large data volumes (over 1,000 rows, paging)",
    "Upgrade from N-1 and N-2 with real data",
    "Every entry point into the journey works",
)


def card_problems(slug, entry, body):
    """Appendix A completeness for one card; [] means complete."""
    bad = []
    if hashlib.sha256(body.encode()).hexdigest() != entry["sha256"]:
        bad.append(f"{slug}: hash drift (update manifest deliberately)")
    for section in CARD_SECTIONS:
        if section not in body:
            bad.append(f"{slug}: no {section}")
    if not re.search(r"^JOURNEY: .+TIER: (Critical|Standard|Cosmetic)\s*$",
                     body, re.M):
        bad.append(f"{slug}: no JOURNEY/TIER line (Appendix A)")
    if not re.search(r"^USER GOAL: \S", body, re.M):
        bad.append(f"{slug}: no USER GOAL line (Appendix A)")
    if entry.get("status") != "owner-approved" and "DRAFT" not in body:
        bad.append(f"{slug}: unapproved card must say DRAFT")
    # Every step specifies every visible state.
    steps = re.split(r"^### Step \d+: ", body, flags=re.M)[1:]
    if not steps:
        bad.append(f"{slug}: no steps under Steps and states")
    for number, step in enumerate(steps, 1):
        for state in CARD_STATES:
            if not re.search(rf"^- {state}: \S", step, re.M):
                bad.append(f"{slug}: step {number} has no {state} state")
    # Effects/proof observer table has at least one claim row.
    effects = body.split("## Effects and proof", 1)[-1] \
        .split("\n## ", 1)[0]
    if not re.search(r"^\| .+ \| .+ \|$", effects, re.M) or \
            effects.count("\n|") < 3:
        bad.append(f"{slug}: effects/proof table has no claim rows")
    # Petty Bug Checklist: all 20 items, mapped or UNPROVEN, never N/A.
    rows = {}
    for match in re.finditer(r"^\| (\d+) \| (.+?) \| (.+?) \|$",
                             body, re.M):
        rows[int(match.group(1))] = (match.group(2), match.group(3))
    for number, item in enumerate(PETTY_CHECKLIST, 1):
        row = rows.get(number)
        if row is None or row[0] != item:
            bad.append(f"{slug}: checklist {number} missing/misworded")
            continue
        covered = row[1].strip()
        if covered.startswith("UNPROVEN"):
            continue
        if covered.startswith("N/A"):
            bad.append(f"{slug}: checklist {number} N/A needs owner "
                       "approval")
            continue
        ids = re.findall(r"(tests/[\w./-]+\.py)::(test_\w+)", covered)
        if not ids:
            bad.append(f"{slug}: checklist {number} maps to no test id "
                       "and is not UNPROVEN")
        for test_file, test_name in ids:
            path = ROOT / test_file
            if not path.is_file() or \
                    f"def {test_name}" not in path.read_text("utf-8"):
                bad.append(f"{slug}: checklist {number} test missing "
                           f"{test_file}::{test_name}")
    for evidence in entry.get("evidence", []):
        if not (ROOT / evidence).exists():
            bad.append(f"{slug}: evidence missing {evidence}")
    return bad



def checklist_counts():
    """Recount Appendix B rows from the cards themselves.

    A row is full UNPROVEN when its Covered-by cell starts with
    UNPROVEN (bare or with a reason), partial when it maps to a test
    but says partial, and partial_unproven when that partial also
    names an UNPROVEN remainder. marked_unproven (full + partial
    naming a remainder) is the count reports must cite; bit85 cited
    only the 32 bare "| UNPROVEN |" rows and understated it.
    """
    counts = {"total": 0, "mapped": 0, "partial": 0,
              "partial_unproven": 0, "full_unproven": 0}
    for path in sorted((QUALITY / "journey-cards").glob("*.md")):
        for match in re.finditer(r"^\| (\d+) \| (.+?) \| (.+?) \|$",
                                 path.read_text("utf-8"), re.M):
            covered = match.group(3).strip()
            counts["total"] += 1
            if covered.startswith("UNPROVEN"):
                counts["full_unproven"] += 1
            elif "partial" in covered.lower():
                counts["partial"] += 1
                if "UNPROVEN" in covered:
                    counts["partial_unproven"] += 1
            else:
                counts["mapped"] += 1
    counts["marked_unproven"] = (counts["full_unproven"]
                                 + counts["partial_unproven"])
    return counts

def journey_cards():
    manifest = load("journey-cards.json")
    bad = []
    for slug, entry in manifest.items():
        path = QUALITY / "journey-cards" / f"{slug}.md"
        if not path.is_file():
            bad.append(f"{slug}: missing")
            continue
        bad += card_problems(slug, entry, path.read_text("utf-8"))
    check(f"journey-cards x{len(manifest)}", not bad, "; ".join(bad))
    counts = checklist_counts()
    print(f"[quality] checklist rows {counts['total']}: "
          f"{counts['mapped']} mapped, {counts['partial']} partial "
          f"({counts['partial_unproven']} naming an UNPROVEN remainder), "
          f"{counts['full_unproven']} full UNPROVEN; rows explicitly "
          f"marked UNPROVEN {counts['marked_unproven']} "
          f"(bit85 claimed 32 bare rows; corrected bit86)")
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


# --- Bit83 B: sentinel classes, held-out commitment, Gate R -------------------
def _load_script(name):
    spec = importlib.util.spec_from_file_location(
        f"quality_gate_{name}", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SENTINEL_CLASSES = ("raw-text", "dead-button", "frozen-timer",
                    "duplicate", "console-network", "layout", "sort",
                    "performance")
GATE_R_SCENARIOS = ("fresh", "dirty-stale", "port-conflict",
                    "locked-down", "upgrade-rollback", "offline-writer")


def sentinel_classes():
    bad = []
    try:
        module = _load_script("sentinels")
    except Exception as error:
        check("sentinel-classes x8 controls+stats", False, str(error))
        return
    if tuple(module.CLASSES) != SENTINEL_CLASSES:
        bad.append(f"classes {module.CLASSES} != {SENTINEL_CLASSES}")
    for name, (positive, negative) in module.run_controls().items():
        if not positive:
            bad.append(f"{name}: missed planted bug (control)")
        if not negative:
            bad.append(f"{name}: false alarm on clean input (control)")
    stats_path = QUALITY / "sentinel-stats.json"
    if not stats_path.is_file():
        bad.append("quality/sentinel-stats.json missing")
    else:
        stats = json.loads(stats_path.read_text("utf-8"))
        entries = stats.get("sentinels") or {}
        for name in SENTINEL_CLASSES:
            entry = entries.get(name)
            if entry is None:
                bad.append(f"stats missing {name}")
                continue
            for counter in ("runs", "findings", "false_alarms"):
                if not isinstance(entry.get(counter), int) \
                        or entry[counter] < 0:
                    bad.append(f"stats {name}.{counter} not a count")
            rate = entry.get("false_alarm_rate")
            expected = (round(entry["false_alarms"] / entry["findings"], 4)
                        if entry.get("findings") else None)
            if rate != expected:
                bad.append(f"stats {name} false_alarm_rate {rate} "
                           f"!= {expected}")
            controls = entry.get("controls") or {}
            if controls.get("positive") != "pass" \
                    or controls.get("negative") != "pass":
                bad.append(f"stats {name} controls not recorded pass")
    check("sentinel-classes x8 controls+stats", not bad, "; ".join(bad))


def museum_heldout():
    bad = []
    for path in ("scripts/museum_heldout.py",
                 "quality/HELD-OUT-PROCESS.md",
                 "quality/heldout-commitment.json"):
        if not (ROOT / path).is_file():
            bad.append(f"missing {path}")
    committed = []
    if not bad:
        manifest = load("heldout-commitment.json")
        committed = manifest.get("committed") or []
        if committed and manifest.get("status") != "COMMITTED":
            bad.append("commitment has variants but status not COMMITTED")
        if not committed and manifest.get("status") != "UNPROVEN":
            bad.append("empty commitment must say UNPROVEN")
        for entry in committed:
            if not re.fullmatch(r"[0-9a-f]{64}",
                                str(entry.get("sha256") or "")):
                bad.append(f"{entry.get('id')}: sha256 not a hash")
            leaked = {"snapshot", "text", "content"} & set(entry)
            if leaked:
                bad.append(f"{entry.get('id')}: variant content in repo "
                           f"({sorted(leaked)})")
        process = (ROOT / "quality/HELD-OUT-PROCESS.md").read_text("utf-8")
        for phrase in ("VISALY_HELDOUT_DIR", "builder-blind",
                       "Never store variants in the repo"):
            if phrase.lower() not in process.lower():
                bad.append(f"HELD-OUT-PROCESS.md missing {phrase!r}")
    check(f"museum-heldout commitment x{len(committed)}", not bad,
          "; ".join(bad))
    if not committed:
        print("[quality] UNPROVEN: museum held-out recall (no variants "
              "committed; quality/HELD-OUT-PROCESS.md)")
    else:
        # Bit 84: hashes landed; variants stay outside the repo, so
        # recall can only be measured by the Verifier who holds them.
        print("[quality] UNPROVEN: museum held-out recall is not "
              "builder-reproducible (variants outside repo; "
              "Verifier-measured, quality/HELD-OUT-PROCESS.md)")


def gate_r():
    bad = []
    for path in ("scripts/gate_r.py", "quality/GATE-R.md"):
        if not (ROOT / path).is_file():
            bad.append(f"missing {path}")
    if not bad:
        harness = (ROOT / "scripts/gate_r.py").read_text("utf-8")
        design = (ROOT / "quality/GATE-R.md").read_text("utf-8")
        for scenario in GATE_R_SCENARIOS:
            if scenario not in harness:
                bad.append(f"gate_r.py missing scenario {scenario}")
            if scenario not in design:
                bad.append(f"GATE-R.md missing scenario {scenario}")
        if "UNPROVEN" not in design:
            bad.append("GATE-R.md does not name UNPROVEN remainder")
    check(f"gate-r harness x{len(GATE_R_SCENARIOS)} snapshots", not bad,
          "; ".join(bad))
    print("[quality] UNPROVEN: Gate R real-data/real-machine/human "
          "remainder (quality/GATE-R.md)")


# --- Banned-pattern ratchet ---------------------------------------------------
BANNED = {
    "raw-async-onclick": (r"onClick=\{\s*async\b", "web/src", ("*.tsx",)),
    "onclick-api-call": (r"onClick=\{[^}]*\bapi\(", "web/src", ("*.tsx",)),
    # bit85: comment-annotated forms count too. bit86: same-line
    # "except OSError: pass" counts too (setupguide.py:123 was the
    # 120th AST site the bit85 regex missed); banned_patterns()
    # cross-checks this detector against an independent AST count.
    "except-pass": (r"except[^:\n]*:(?:\s*#[^\n]*)?(?:\s*\n\s*|\s+)pass\b", "src/ja", ("*.py",)),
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


def ast_except_pass_count():
    total = 0
    for path in sorted((ROOT / "src/ja").rglob("*.py")):
        if "static" in path.parts:
            continue
        tree = ast.parse(path.read_text("utf-8", "ignore"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.ExceptHandler)
                    and len(node.body) == 1
                    and isinstance(node.body[0], ast.Pass)):
                total += 1
    return total


def banned_patterns(update=False):
    counts = banned_counts()
    detector = sum(counts["except-pass"].values())
    independent = ast_except_pass_count()
    check(f"except-pass-detector-agrees-with-ast {detector}={independent}",
          detector == independent,
          "gate regex and AST disagree; a form is hiding from one")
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
        if not line or line.startswith("#") \
                or line.startswith("--hash="):
            continue
        line = line.rstrip("\\").strip()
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


# --- Dependency pins ------------------------------------------------------------
def dependency_pins():
    """verify_pins.py as a gate check: broken pins fail here, and
    the UNPROVEN hash/signing state is named on every run."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "verify_pins", ROOT / "scripts" / "verify_pins.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    problems, notes, counts = module.verify(root=ROOT,
                                            require_hashes=True)
    check(f"dependency-pins python={counts['python_pins']} "
          f"hashed={counts['python_hashed']}", not problems,
          "; ".join(problems))
    for note in notes:
        print(f"[quality] {note}")
    print("[quality] UNPROVEN: installer signing/notarisation "
          "(owner certificates; docs/INSTALLER-PINNING-SIGNING.md)")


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
    sentinel_classes()
    bug_museum()
    museum_heldout()
    gate_r()
    banned_patterns(update=args.update_baseline)
    mock_demotions()
    dependency_lock()
    dependency_pins()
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
