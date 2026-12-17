#!/usr/bin/env python3
"""Build and verify the Chrome Web Store submission zip.

Preparation only: this never publishes anything, creates no account
and pays nothing. It rebuilds the extension bundle, packs
extension/visaly-extension.zip, then verifies the zip the way the
store will see it: manifest at the root, MV3, name/version present,
every referenced file inside, icons present, no remote-code URLs in
the manifest, and no stray files. The listing copy, privacy policy
draft, reviewer notes and screenshot checklist live in
extension/store/; the owner steps are in docs/CHROME-WEB-STORE-PACK.md.

Usage: python3 scripts/package_store_extension.py
"""
import hashlib
import importlib.util
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXTENSION = ROOT / "extension"
EXPECTED = ["manifest.json", "service-worker.js", "core.js",
            "popup.html", "popup.js", "options.html", "options.js",
            "extension.css", "fill.js", "agent.js", "panel.html",
            "panel.js", "build.json", "README.md"] + \
           [f"icons/icon{s}.png" for s in (16, 32, 48, 128)]


def verify(zip_path):
    """Return a list of problems; empty means store-ready."""
    problems = []
    with zipfile.ZipFile(zip_path) as bundle:
        names = bundle.namelist()
        if "manifest.json" not in names:
            return ["manifest.json is not at the zip root"]
        manifest = json.loads(bundle.read("manifest.json").decode("utf-8"))
        for name in EXPECTED:
            if name not in names:
                problems.append(f"missing from zip: {name}")
        for name in names:
            if name not in EXPECTED:
                problems.append(f"unexpected file in zip: {name}")
            if name.startswith("/") or ".." in Path(name).parts:
                problems.append(f"unsafe path in zip: {name}")
    if manifest.get("manifest_version") != 3:
        problems.append("manifest_version is not 3")
    if not manifest.get("name") or not manifest.get("version"):
        problems.append("manifest needs a name and a version")
    if not manifest.get("description"):
        problems.append("manifest needs a description")
    text = json.dumps(manifest)
    for marker in ("http://", "https://"):
        # Host permissions are patterns, not remote code; anything that
        # looks like a downloadable script/style URL is a problem.
        if marker in text.replace("http://127.0.0.1/*", "") \
                .replace("https://*/*", "").replace("http://*/*", ""):
            problems.append(f"manifest references a remote URL ({marker}…)")
    if manifest.get("host_permissions") != ["http://127.0.0.1/*"]:
        problems.append("standing host access must stay localhost-only")
    return problems


def main():
    spec = importlib.util.spec_from_file_location(
        "visaly_extension_build", EXTENSION / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    out = build.pack()
    problems = verify(out)
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    manifest = json.loads((EXTENSION / "manifest.json").read_text("utf-8"))
    print(f"Extension: {manifest['name']} {manifest['version']}")
    print(f"Zip: {out} ({out.stat().st_size} bytes)")
    print(f"SHA-256: {digest}")
    if problems:
        print("NOT store-ready:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print("Verified: manifest at root, MV3, all files present, "
          "localhost-only standing access, no remote code.")
    print("Next (owner only): docs/CHROME-WEB-STORE-PACK.md — "
          "developer account, one-time fee, upload this zip as "
          "Unlisted, paste the copy from extension/store/.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
