#!/usr/bin/env python3
"""CI unittest wrapper: same exit code, but a failure also becomes a
GitHub annotation naming the failing tests, so the reason is visible
from the checks API without downloading job logs (bit82: macOS 3.11
render gate failed three times with only "exit code 1" visible)."""
import subprocess
import sys


def main():
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", *sys.argv[1:]],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace")
    sys.stdout.write(proc.stdout)
    if proc.returncode:
        lines = proc.stdout.splitlines()
        named = [ln for ln in lines
                 if ln.startswith(("FAIL:", "ERROR:"))]
        blocks = []
        for i, ln in enumerate(lines):
            if ln.startswith(("FAIL:", "ERROR:")):
                blocks.extend(lines[i:i + 25])
        detail = "\n".join([*named, "--- detail ---", *blocks[:120]])
        escaped = (detail.replace("%", "%25")
                   .replace("\r", "%0D").replace("\n", "%0A"))
        print(f"::error title=unittest failures::{escaped}")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
