#!/usr/bin/env python3
"""Verify Visaly's dependency pins (bit83 workstream C).

Stdlib only, no network. Checks, in order:

1. requirements.lock: every line is an exact ``name==version`` pin
   (an environment marker and ``--hash=sha256:…`` entries are
   allowed), no duplicates, and every direct dependency named in
   pyproject.toml is pinned. Hashes are verified for shape when
   present; their absence is reported, not hidden — a lock without
   hashes pins versions, not bytes, so hash-locking stays UNPROVEN
   until the lock is regenerated with hashes (see
   docs/INSTALLER-PINNING-SIGNING.md). ``--require-hashes`` turns
   that absence into a failure for the day the hashes land.
2. web/package-lock.json: lockfile present, every direct dependency
   in web/package.json resolves to a locked ``node_modules`` entry
   carrying a version and an integrity hash (npm's hash lock).
3. ``--installed``: the Python packages installed in this
   environment match the lock (marker-inapplicable pins are
   skipped; a pinned package that is not installed is named).

Usage: verify_pins.py [--require-hashes] [--installed] [--json]
Exit 0 = pins verify (UNPROVEN items named); 1 = a pin is broken.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PIN = re.compile(
    r"^([A-Za-z0-9_.-]+)==([^\s;\\]+)"
    r"(?:\s*;\s*([^\\]+?))?\s*(\\?)$")
HASH = re.compile(r"--hash=sha256:([0-9a-f]{64})\b")


def _norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_lock(text):
    """{normalised name: {name, version, marker, hashes}} + problems."""
    pins, problems = {}, []
    logical, pending = [], ""
    for raw in text.splitlines():
        line = raw.strip()
        if pending:
            line = pending + " " + line
            pending = ""
        if line.endswith("\\"):
            pending = line[:-1].rstrip()
            continue
        logical.append(line)
    if pending:
        logical.append(pending)
    for line in logical:
        if not line or line.startswith("#"):
            continue
        hashes = HASH.findall(line)
        if "--hash=" in line and not hashes:
            problems.append(f"malformed hash in lock line: {line[:80]}")
        core = re.sub(r"--hash=\S+", "", line).strip()
        match = PIN.fullmatch(core)
        if not match:
            problems.append(f"unpinned lock line: {line[:80]}")
            continue
        name, version, marker, _slash = match.groups()
        key = _norm(name)
        if key in pins:
            problems.append(f"duplicate pin: {name}")
            continue
        pins[key] = {"name": name, "version": version,
                     "marker": (marker or "").strip(),
                     "hashes": hashes}
    return pins, problems


def direct_dependencies(pyproject_text):
    names = set()
    for name in re.findall(r'"([A-Za-z0-9_.-]+)>=', pyproject_text):
        if name.lower() not in ("setuptools", "rolecraft"):
            names.add(_norm(name))
    return names


def check_python_lock(root):
    pins, problems = parse_lock(
        (root / "requirements.lock").read_text("utf-8"))
    for name in sorted(direct_dependencies(
            (root / "pyproject.toml").read_text("utf-8"))):
        if name not in pins:
            problems.append(f"direct dependency not pinned: {name}")
    hashed = sum(1 for pin in pins.values() if pin["hashes"])
    notes = []
    if hashed < len(pins):
        notes.append(
            f"UNPROVEN: {len(pins) - hashed}/{len(pins)} Python pins "
            "carry no --hash; versions are pinned, bytes are not "
            "(regenerate the lock with hashes, then "
            "--require-hashes)")
    return pins, problems, notes


def check_web_lock(root):
    problems, notes = [], []
    package = json.loads((root / "web/package.json").read_text("utf-8"))
    lock_path = root / "web/package-lock.json"
    if not lock_path.is_file():
        return problems + ["web/package-lock.json missing"], notes
    lock = json.loads(lock_path.read_text("utf-8"))
    packages = lock.get("packages") or {}
    direct = {**package.get("dependencies", {}),
              **package.get("devDependencies", {})}
    for name in sorted(direct):
        entry = packages.get(f"node_modules/{name}")
        if not entry:
            problems.append(f"web dependency not locked: {name}")
        elif not entry.get("version"):
            problems.append(f"web dependency locked without version: {name}")
        elif not entry.get("integrity"):
            problems.append(
                f"web dependency locked without integrity hash: {name}")
    locked = sum(1 for key, entry in packages.items()
                 if key and entry.get("integrity"))
    notes.append(f"web lock: {locked} packages carry integrity hashes")
    return problems, notes


def _marker_applies(marker):
    """Only the markers this lock uses; anything else applies."""
    match = re.fullmatch(
        r"sys_platform\s*==\s*['\"](\w+)['\"]", marker or "")
    if match:
        return sys.platform == match.group(1)
    return True


def check_installed(pins):
    from importlib import metadata
    problems, notes = [], []
    for key, pin in sorted(pins.items()):
        if not _marker_applies(pin["marker"]):
            continue
        try:
            found = metadata.version(pin["name"])
        except metadata.PackageNotFoundError:
            notes.append(f"not installed here: {pin['name']}")
            continue
        if found != pin["version"]:
            problems.append(
                f"installed {pin['name']}=={found}, "
                f"lock pins {pin['version']}")
    return problems, notes


def verify(root=ROOT, require_hashes=False, installed=False):
    """(problems, notes, counts) — used by quality_gate too."""
    pins, problems, notes = check_python_lock(root)
    if require_hashes:
        for pin in pins.values():
            if not pin["hashes"]:
                problems.append(f"pin without hash: {pin['name']}")
    web_problems, web_notes = check_web_lock(root)
    problems += web_problems
    notes += web_notes
    if installed:
        found_problems, found_notes = check_installed(pins)
        problems += found_problems
        notes += found_notes
    counts = {"python_pins": len(pins),
              "python_hashed": sum(1 for p in pins.values()
                                   if p["hashes"])}
    return problems, notes, counts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--require-hashes", action="store_true",
                        help="fail while any Python pin lacks a hash")
    parser.add_argument("--installed", action="store_true",
                        help="also check installed versions match")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    problems, notes, counts = verify(
        require_hashes=args.require_hashes, installed=args.installed)
    if args.json:
        print(json.dumps({"ok": not problems, "problems": problems,
                          "notes": notes, "counts": counts}, indent=2))
    else:
        for note in notes:
            print(f"[pins] {note}")
        for problem in problems:
            print(f"FAIL pins - {problem}")
        print(("FAIL" if problems else "PASS")
              + f" pins python={counts['python_pins']} "
              f"hashed={counts['python_hashed']}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
