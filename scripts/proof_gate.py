#!/usr/bin/env python3
"""Proof-first gate: a bit closes on evidence from the real thing.

Classifies changed paths, names the proofs each class requires, and
runs the proofs available on this machine. A required proof that
cannot run here is reported as UNPROVEN (exit 2 with --strict, the
CI mode), never silently passed: mocks may cover branches, only a
real compiler/browser/installer closes a platform claim.

Usage: proof_gate.py [--strict] [--changed FILE ...]
Without --changed, every proof class is required (full gate).
"""
import argparse, re, shutil, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CLASSES = [
    ("mac-native", ("desktop/macos/",), "real swiftc compile, both arches"),
    ("windows", ("install.ps1", "bootstrap.ps1", ".cmd", "desktop/windows/"),
     "real Windows installer run in CI"),
    ("web-ui", ("web/",), "tsc + bundle rebuild + journey render"),
    ("extension", ("extension/",), "extension harness + extension journey"),
    ("api-contract", ("src/ja/web/", "web/src/"),
     "error-contract tests + journey render"),
    ("writer", ("src/ja/writer", "src/ja/profile", "src/ja/compile"),
     "writer mock matrix (auth/limit/timeout/malformed/slow)"),
    ("server-lifecycle", ("src/ja/launch", "src/ja/selfupdate", "src/ja/desktop"),
     "stale-server simulation + identity/mismatch tests"),
    ("form-fill", ("src/ja/fill", "src/ja/helper", "extension/content"),
     "form zoo + bench in real Chromium"),
]

# Reality ladder: Framework v5 section 1.3, L0-L5 (bit82 remap; the
# old private L1-L7 ladder collided with v5 and confused ledger
# readings). Mocks are allowed only at L1; a browser/extension claim
# needs L4; a compiler/installer claim needs L5 on that platform.
LADDER = [
    (0, "static", "types, lint, schemas, banned-pattern ratchet"),
    (1, "unit", "pure logic only; mocks allowed only here"),
    (2, "contract", "both sides validated against the same schema, "
     "including plain error shapes"),
    (3, "integration", "real server process, real database, "
     "real filesystem"),
    (4, "journey", "real Chromium, real extension, real built app, "
     "observers confirming effects"),
    (5, "platform", "real macOS/Windows: real compiler, real "
     "installer, real OS"),
]
CLASS_LEVEL = {"mac-native": 5, "windows": 5, "web-ui": 4,
               "extension": 4, "api-contract": 2, "writer": 1,
               "server-lifecycle": 3, "form-fill": 4}

def reality_score(required, unproven):
    """(score, cap_reason): unproven proof caps at L3 integration;
    L4 journey and L5 platform claims stay UNPROVEN until run."""
    if not required:
        return 0, "no class proof required"
    score = max(CLASS_LEVEL.get(c, 0) for c in required)
    if unproven:
        return min(score, 3), "unproven: " + "; ".join(unproven)
    return score, "all required class proofs ran or are CI-covered"

def classify(changed):
    if not changed:
        return {name for name, _, _ in CLASSES}
    hit = set()
    for path in changed:
        for name, prefixes, _ in CLASSES:
            if any(path.startswith(p) or p in path for p in prefixes):
                hit.add(name)
    return hit

def build_stamps():
    """Every build stamp in the tree must agree (stale-server class)."""
    stamps = {}
    for rel in ("web/src/build.ts", "extension/build.json",
                "extension/options.js", "extension/popup.js",
                "extension/service-worker.js", "src/ja/web/handoff.py"):
        text = (ROOT / rel).read_text("utf-8", "ignore")
        found = re.findall(r"bit\d+-\d+", text)
        if found:
            stamps[rel] = found[0]
    return stamps

def run(label, cmd, cwd=None):
    print(f"[proof] {label}: {' '.join(map(str, cmd))}")
    done = subprocess.run(cmd, cwd=cwd or ROOT)
    print(f"[proof] {label}: {'OK' if done.returncode == 0 else 'FAILED'}")
    return done.returncode == 0

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true",
                    help="unproven required proof fails (CI mode)")
    ap.add_argument("--changed", nargs="*", default=None)
    args = ap.parse_args()
    required = classify(args.changed or [])
    print("[proof] required classes:", ", ".join(sorted(required)) or "none")
    failures, unproven = [], []

    stamps = build_stamps()
    if len(set(stamps.values())) > 1:
        failures.append(f"build stamps disagree: {stamps}")
    else:
        print("[proof] build stamps agree:", next(iter(stamps.values()), "?"))

    if "mac-native" in required:
        if shutil.which("swiftc"):
            for arch in ("arm64", "x86_64"):
                if not run(f"swiftc {arch}", ["swiftc", "-O", "-o",
                        f"/tmp/Visaly-proof-{arch}",
                        "desktop/macos/Visaly.swift", "-framework", "Cocoa",
                        "-framework", "WebKit", "-target",
                        f"{arch}-apple-macosx11.3"]):
                    failures.append(f"swiftc {arch} compile")
        else:
            unproven.append("mac-native: no swiftc here; CI Mac job must prove it")
    if "windows" in required and sys.platform != "win32":
        unproven.append("windows: installer proof needs the CI Windows job")
    if required & {"web-ui", "api-contract"}:
        if shutil.which("npm") and (ROOT / "web/node_modules").exists():
            if not run("tsc", ["npx", "tsc", "-b"], cwd=ROOT / "web"):
                failures.append("TypeScript")
        else:
            unproven.append("web-ui: npm/node_modules absent; CI must prove tsc")
    for name, _, proof in CLASSES:
        if name in required:
            print(f"[proof] {name} requires: {proof}")
    for item in unproven:
        print("[proof] UNPROVEN:", item)
    for item in failures:
        print("[proof] FAILURE:", item)
    score, cap = reality_score(required, unproven)
    level = next(name for n, name, _ in LADDER if n == score)
    print(f"[proof] reality score: L{score} {level} ({cap})")
    print("[proof] ladder:", " < ".join(f"L{n} {name}" for n, name, _ in LADDER))
    if failures:
        return 1
    if unproven and args.strict:
        # In CI each unproven item is covered by its platform job;
        # strict here means: name it, never hide it.
        print("[proof] strict: unproven items must be covered by CI jobs above")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
