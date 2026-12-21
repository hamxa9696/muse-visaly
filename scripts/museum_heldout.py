#!/usr/bin/env python3
"""Bug Museum held-out variants (bit83, Framework v5 section 7.5).

Held-out variants are mutated replays of museum exhibits that the
Builder must never see: if the Builder can read them, recall on them
proves memorisation, not detection. So the variants themselves live
*outside* this repository, in a directory only the Verifier / product
owner controls, named by the VISALY_HELDOUT_DIR environment variable.
The repository carries only a hash commitment
(quality/heldout-commitment.json): ids, bug classes and SHA-256
hashes, committed *before* a run, so the set cannot be quietly
swapped after seeing results. Variant content is never copied,
printed or written into the repo by this script; recall output is
ids, classes and counts only.

Variant file format (one JSON file per variant, external dir only):

    {"id": "heldout-001", "bug_class": "frozen-timer",
     "expected_sentinel": "frozen-timer",
     "snapshot": { ...page snapshot, see scripts/sentinels.py... }}

A variant is "caught" when its expected sentinel class fires on its
snapshot. Recall = caught / total, overall and per class.

Commands:
  museum_heldout.py status    # commitment + UNPROVEN when empty
  museum_heldout.py commit    # Verifier only: hash external variants
                              # into quality/heldout-commitment.json
  museum_heldout.py verify    # external files still match hashes
  museum_heldout.py recall    # run sentinels, print recall (ids only)
Exit codes: 0 ok, 1 mismatch/failure, 2 UNPROVEN under --strict.
Builder-blind guard: `commit` refuses when VISALY_ROLE=builder, and
every command refuses a VISALY_HELDOUT_DIR inside this repository.
Full process: quality/HELD-OUT-PROCESS.md.
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMMITMENT_PATH = ROOT / "quality" / "heldout-commitment.json"
ENV_DIR = "VISALY_HELDOUT_DIR"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sentinels  # noqa: E402


def external_dir(env=None):
    """The held-out directory, or None. Refuses anything in-repo:
    a variant the Builder can read from the checkout is not held out."""
    raw = (env or os.environ).get(ENV_DIR, "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser().resolve()
    if path == ROOT or ROOT in path.parents:
        raise ValueError(
            f"{ENV_DIR} points inside the repository ({path}); held-out "
            "variants must live outside Builder reach, never in the repo")
    return path


def load_commitment(path=COMMITMENT_PATH):
    if Path(path).is_file():
        return json.loads(Path(path).read_text("utf-8"))
    return {"status": "UNPROVEN", "committed": []}


def _variant_files(directory):
    return sorted(Path(directory).glob("*.json"))


def _read_variant(path):
    data = json.loads(Path(path).read_text("utf-8"))
    for key in ("id", "bug_class", "snapshot"):
        if key not in data:
            raise ValueError(f"{path.name}: variant missing {key!r}")
    data.setdefault("expected_sentinel", data["bug_class"])
    return data


def commitment_entries(directory):
    """Hash-only manifest entries; no variant content leaves the dir."""
    entries = []
    for path in _variant_files(directory):
        variant = _read_variant(path)
        entries.append({
            "id": variant["id"],
            "bug_class": variant["bug_class"],
            "expected_sentinel": variant["expected_sentinel"],
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        })
    return entries


def commit(directory, path=COMMITMENT_PATH, env=None):
    if (env or os.environ).get("VISALY_ROLE", "").lower() == "builder":
        raise ValueError(
            "Builder-blind: the Builder may not commit held-out variants; "
            "the Verifier/product owner commits hashes before the run")
    entries = commitment_entries(directory)
    manifest = {
        "status": "COMMITTED" if entries else "UNPROVEN",
        "rule": "Hashes only. Variant content lives outside the repo "
                f"({ENV_DIR}); never copy variants into the repository. "
                "Process: quality/HELD-OUT-PROCESS.md.",
        "committed_at": datetime.now(timezone.utc).isoformat(
            timespec="seconds") if entries else None,
        "committed": entries,
    }
    Path(path).write_text(json.dumps(manifest, indent=2) + "\n", "utf-8")
    return manifest


def verify(directory, path=COMMITMENT_PATH):
    """(ok, problems): external set still matches the commitment."""
    manifest = load_commitment(path)
    committed = {e["id"]: e for e in manifest.get("committed") or []}
    if not committed:
        return False, ["no variants committed (UNPROVEN)"]
    current = {e["id"]: e for e in commitment_entries(directory)}
    problems = []
    for vid, entry in committed.items():
        if vid not in current:
            problems.append(f"{vid}: committed but missing externally")
        elif current[vid]["sha256"] != entry["sha256"]:
            problems.append(f"{vid}: hash drift since commitment")
    for vid in current:
        if vid not in committed:
            problems.append(f"{vid}: present externally, never committed")
    return not problems, problems


def recall(directory):
    """Run sentinels over external variants; ids/classes/counts only."""
    per_class = {}
    caught, total, missed = 0, 0, []
    for path in _variant_files(directory):
        variant = _read_variant(path)
        findings = sentinels.run_all(variant["snapshot"])
        hit = any(f["sentinel"] == variant["expected_sentinel"]
                  for f in findings)
        total += 1
        caught += bool(hit)
        bucket = per_class.setdefault(
            variant["bug_class"], {"caught": 0, "total": 0})
        bucket["total"] += 1
        bucket["caught"] += bool(hit)
        if not hit:
            missed.append(variant["id"])
    return {"caught": caught, "total": total,
            "recall": round(caught / total, 4) if total else None,
            "per_class": per_class, "missed_ids": missed}


def status(env=None, path=COMMITMENT_PATH):
    manifest = load_commitment(path)
    committed = manifest.get("committed") or []
    directory = external_dir(env)
    return {
        "status": "COMMITTED" if committed else "UNPROVEN",
        "committed_variants": len(committed),
        "external_dir_set": directory is not None,
        "external_dir_exists": bool(directory and directory.is_dir()),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command",
                        choices=("status", "commit", "verify", "recall"))
    parser.add_argument("--strict", action="store_true",
                        help="exit 2 while held-out recall is UNPROVEN")
    args = parser.parse_args(argv)
    try:
        directory = external_dir()
        if args.command == "status":
            info = status()
            print(f"[heldout] status={info['status']} "
                  f"committed={info['committed_variants']} "
                  f"{ENV_DIR}={'set' if info['external_dir_set'] else 'unset'}")
            if info["status"] == "UNPROVEN":
                print("[heldout] UNPROVEN: no held-out variants committed; "
                      "museum recall on unseen variants is unmeasured "
                      "(quality/HELD-OUT-PROCESS.md)")
                return 2 if args.strict else 0
            return 0
        if directory is None or not directory.is_dir():
            print(f"[heldout] UNPROVEN: {ENV_DIR} is not set to an "
                  "existing external directory; nothing to "
                  f"{args.command} (variants never live in the repo)")
            return 2 if args.strict else 0
        if args.command == "commit":
            manifest = commit(directory)
            print(f"[heldout] committed {len(manifest['committed'])} "
                  "variant hash(es); content stayed outside the repo")
            return 0
        if args.command == "verify":
            ok, problems = verify(directory)
            for problem in problems:
                print(f"[heldout] {problem}")
            print("[heldout] verify " + ("PASS" if ok else "FAIL"))
            return 0 if ok else 1
        # recall: commitment must match first, or the number is theatre.
        ok, problems = verify(directory)
        if not ok:
            for problem in problems:
                print(f"[heldout] {problem}")
            print("[heldout] recall refused: set does not match its "
                  "hash commitment")
            return 1
        result = recall(directory)
        print(f"[heldout] recall {result['caught']}/{result['total']} "
              f"= {result['recall']} per-class {result['per_class']} "
              f"missed {result['missed_ids']}")
        return 0
    except (ValueError, json.JSONDecodeError) as error:
        print(f"[heldout] FAIL: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
