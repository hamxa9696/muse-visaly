#!/usr/bin/env python3
"""One-click local diagnostics bundle. No telemetry, no secrets:
versions, build stamps, OS/Python, server registry shape only.
Candidate documents, answers, codes and tokens are never read."""
import json, platform, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
SECRET = re.compile(r"(token|password|secret|code|key)\s*[:=]\s*\S+", re.I)
def redact(text):
    return SECRET.sub(r"\1=[redacted]", text)
def bundle():
    stamps = {}
    for rel in ("web/src/build.ts", "extension/build.json"):
        found = re.findall(r"bit\d+-\d+", (ROOT/rel).read_text("utf-8","ignore"))
        stamps[rel] = found[0] if found else "unknown"
    return {"os": platform.system(), "os_release": platform.release(),
            "python": platform.python_version(), "build_stamps": stamps,
            "stamps_agree": len(set(stamps.values())) == 1,
            "note": "local only; no candidate data, codes or tokens included"}
if __name__ == "__main__":
    print(redact(json.dumps(bundle(), indent=2)))
