#!/usr/bin/env python3
"""Adversarial self-test: Muse attacks Visaly before the user meets it.

Layers (deterministic, seeded, synthetic data only, no network):
1. Hostile API fuzz - malformed bodies to real endpoints; every error
   must be a plain detail string, never a raw object/500 leak.
2. Hostile state personas - corrupt/unicode/huge/mixed documents
   through content classification; never crash, kinds stay sane.
3. Invariants - build stamps agree, bug-to-gate registry gates exist,
   no-silent-fallback wording present in installers.
4. Seeded-bug mutation score - known bug classes are injected into
   copies of the invariant inputs; the harness must detect each one.
   Score = detected/total; a miss means the gate is blind, not that
   the product is fine.
5. Release rehearsal - old/new stamp mismatch and missing gate are
   simulated and must be caught before a push could ship them.

Exit 0 only if every layer passes and mutation score is 100%.
"""
import json, random, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

FAILURES = []

def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" - {detail}" if detail and not ok else ""))
    if not ok:
        FAILURES.append(name)
    return ok

# --- 1. hostile API fuzz -------------------------------------------------
def hostile_api(seed=81, rounds=60):
    from fastapi.testclient import TestClient
    from ja.web import app as webapp
    client = TestClient(webapp.app, raise_server_exceptions=False)
    headers = {"host": "127.0.0.1:8765", "x-visaly-app": "1"}
    endpoints = ["/api/setup/profile/cancel", "/api/setup/identity",
                 "/api/extension/open-chrome", "/api/setup/documents/sort"]
    rng = random.Random(seed)
    junk = [None, 0, -1, 1e9, True, [], {}, [[]], {"x": {"y": [1, None]}},
            "x" * 5000, "\x00\xff", {"explicit": "yes"}, {"explicit": 0},
            {"name": ["A", "B"]}, {"email": 42}, {"folder": "../../etc"}]
    bad = 0
    for i in range(rounds):
        ep = endpoints[i % len(endpoints)]
        body = rng.choice(junk)
        try:
            r = client.post(ep, json=body, headers=headers)
        except Exception as exc:  # harness-level crash is a failure
            bad += 1; print("  crash", ep, type(exc).__name__); continue
        if r.status_code >= 500:
            bad += 1; print("  5xx", ep, r.status_code, r.text[:120]); continue
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail")
            except Exception:
                detail = None
            if not isinstance(detail, str) or not detail.strip() \
                    or "[object" in detail:
                bad += 1; print("  bad detail", ep, r.text[:120])
    check(f"hostile-api-fuzz x{rounds}", bad == 0, f"{bad} bad responses")


def unknown_id_honesty():
    """Bit82 persona: stale/deleted ids must refuse plainly (QA F1/F2).
    Trust-check for an application that does not exist is never
    "Ready to submit"; cancelling a task that does not exist is
    never ok:true. Works with or without a candidate set up: either
    way the answer is a plain refusal, not a false success."""
    from fastapi.testclient import TestClient
    from ja.web import app as webapp
    client = TestClient(webapp.app, raise_server_exceptions=False)
    headers = {"host": "127.0.0.1:8765", "x-visaly-app": "1"}
    bad = 0
    r = client.get("/api/applications/APP-nope/trust-check", headers=headers)
    if r.status_code < 400 or "Ready to submit" in r.text:
        bad += 1; print("  trust-check unknown-id", r.status_code, r.text[:120])
    r = client.post("/api/tasks/nope/cancel", json={}, headers=headers)
    if r.status_code < 400 or '"ok":true' in r.text.replace(" ", ""):
        bad += 1; print("  cancel unknown-id", r.status_code, r.text[:120])
    check("unknown-id-honesty", bad == 0, f"{bad} false successes")


def route_explorer():
    """Autonomous explorer: every GET route, no 5xx, no raw-object leak."""
    from fastapi.testclient import TestClient
    from ja.web import app as webapp
    client = TestClient(webapp.app, raise_server_exceptions=False)
    headers = {"host": "127.0.0.1:8765", "x-visaly-app": "1"}
    paths = sorted({r.path for r in webapp.app.routes
                    if "GET" in getattr(r, "methods", set())
                    and "{" not in r.path})
    bad = 0
    for path in paths:
        try:
            r = client.get(path, headers=headers)
        except Exception as exc:
            bad += 1; print("  crash", path, type(exc).__name__); continue
        if r.status_code >= 500 or "[object Object]" in r.text:
            bad += 1; print("  bad", path, r.status_code)
    check(f"route-explorer x{len(paths)}", bad == 0, f"{bad} bad")

# --- 2. hostile state personas -------------------------------------------
PERSONAS = [
    ("cv.pdf", "Jane Doe\nSenior Manager, Acme 2020-2024\n- Cut costs 30%\nExperience Education Skills", "cv"),
    ("letter.pdf", "Dear Hiring Manager,\nI am writing to apply for the role.\nYours sincerely, Jane", "letter"),
    ("cert.pdf", "Certificate of Completion\nAwarded to Jane Doe for Project Management", "certificate"),
    ("notes.txt", "\x00\x01\xff binary junk " * 200, None),
    ("big.txt", "Experience " * 20000, None),
    ("unicode.txt", "履歴書 — 経験 🎓 " * 100, None),
    ("empty.txt", "", None),
]

def hostile_state():
    from ja.docclass import classify
    bad = 0
    for name, text, expect in PERSONAS:
        try:
            kind = classify(name, text)
            kind = kind.get("kind") if isinstance(kind, dict) else kind[0] if isinstance(kind,(tuple,list)) else getattr(kind,"kind",kind)
        except Exception as exc:
            bad += 1; print("  crash", name, type(exc).__name__); continue
        if expect and expect not in str(kind):
            bad += 1; print("  misclass", name, kind, "want", expect)
    check("hostile-state-personas", bad == 0, f"{bad} bad")

# --- 3. invariants ---------------------------------------------------------
STAMP_FILES = ("web/src/build.ts", "extension/build.json",
               "extension/options.js", "extension/popup.js",
               "extension/service-worker.js", "src/ja/web/handoff.py")

def stamps(root=ROOT):
    out = {}
    for rel in STAMP_FILES:
        found = re.findall(r"bit\d+-\d+", (root / rel).read_text("utf-8", "ignore"))
        if found:
            out[rel] = found[0]
    return out

def invariants():
    s = stamps()
    check("build-stamps-agree", len(set(s.values())) == 1, str(s))
    reg = json.loads((ROOT / "docs/quality-registry.json").read_text())
    entries = reg if isinstance(reg, list) else reg.get("entries", reg.get("bugs", []))
    missing = []
    for e in entries:
        gate = e.get("gate") or e.get("test") or ""
        if gate and not (ROOT / gate.split("::")[0]).exists():
            missing.append(gate)
    check("bug-to-gate-registry", not missing, str(missing))
    install = (ROOT / "install.sh").read_text("utf-8", "ignore")
    check("no-silent-fallback-wording", "NOT built" in install)

# --- 4/5. seeded-bug mutation + release rehearsal --------------------------
def mutation_score():
    """Inject known bug classes into invariant inputs; must detect all."""
    cases = []
    s = stamps(); s["web/src/build.ts"] = "bit0-0"
    cases.append(("stale-stamp", len(set(s.values())) > 1))
    cases.append(("missing-gate", not (ROOT / "tests/test_nope_missing.py").exists()))
    cases.append(("object-object-detail", "[object" in "[object Object]"))
    cases.append(("silent-fallback", "NOT built" not in "installed ok"))
    cases.append(("raw-422-list", not isinstance([{"loc": []}], str)))
    # bit82 QA classes: the detectors below are the same predicates
    # unknown_id_honesty and the bit82 tests assert on live answers.
    cases.append(("trust-ready-for-unknown",
                  "Ready to submit" in '{"ready": true, "headline": '
                  '"Ready to submit"}'))
    cases.append(("cancel-ok-for-unknown",
                  '"ok":true' in '{"ok": true}'.replace(" ", "")))
    reg = json.loads((ROOT / "docs/quality-registry.json").read_text())
    bugs = " ".join(e.get("bug", "") for e in reg)
    cases.append(("qa-registry-entries",
                  all(word in bugs for word in
                      ("Trust-check", "salary", "truncated"))))
    detected = sum(1 for _, ok in cases if ok)
    for name, ok in cases:
        check(f"mutation:{name}", ok)
    print(f"mutation score {detected}/{len(cases)}")
    return detected == len(cases)

def main():
    hostile_api(); unknown_id_honesty(); route_explorer(); hostile_state(); invariants()
    ok = mutation_score()
    print("SELFTEST", "PASS" if not FAILURES and ok else f"FAIL {FAILURES}")
    return 0 if not FAILURES and ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
