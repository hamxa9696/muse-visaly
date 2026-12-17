#!/usr/bin/env python3
"""Build the packaged extension's generated files from the helper sources.

fill.js (with the walker's field reader and ledger collector inlined,
exactly as handoff.script() makes it), agent.js and the panel are copied
from src/ja/web/ so the extension can never drift from the helper that
runs in Visaly's own browser. No app imports: the two inlined constants
are read out of forms.py by AST, so this runs on a bare Python. Icons are
a simple generated mark (not a redrawn logo). build.json stamps source
hashes; tests fail when the committed copies are stale.
Usage: python3 extension/build.py [--zip]
"""
import ast
import hashlib
import json
import struct
import sys
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent


def _constant(name):
    tree = ast.parse((REPO / "src" / "ja" / "forms.py").read_text("utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == name:
            return ast.literal_eval(node.value)
    raise KeyError(name)


def generated():
    web = REPO / "src" / "ja" / "web"
    fill = (web / "fill.js").read_text("utf-8")
    squeezed = "\n".join(line for line in fill.splitlines()
                         if line.strip() and not line.lstrip().startswith("//"))
    script = (squeezed.replace("__INSPECT__", _constant("INSPECT"))
              .replace("__LEDGER__", _constant("LEDGER_JS")))
    return {
        "fill.js": "globalThis.visalyFill = " + script + ";\n",
        "agent.js": (web / "agent.js").read_text("utf-8"),
        "panel.html": (web / "panel.html").read_text("utf-8"),
        "panel.js": (web / "panel.js").read_text("utf-8"),
    }


def _png(size):
    """A simple generated mark: a white/mint V on deep teal, RGBA PNG."""
    rows = []
    for y in range(size):
        row = bytearray()
        for x in range(size):
            # distance to the two strokes of the V
            t = y / size
            left = abs(x / size - (0.24 + 0.26 * t)) if t <= 1 else 9
            right = abs(x / size - (0.76 - 0.26 * t))
            band = 0.055
            if 0.22 <= t <= 0.80 and left < band:
                pixel = (255, 255, 255, 255)
            elif 0.22 <= t <= 0.80 and right < band:
                pixel = (16, 185, 129, 255)
            else:
                pixel = (6, 40, 58, 255)
            row += bytes(pixel)
        rows.append(b"\x00" + bytes(row))
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows)))
            + chunk(b"IEND", b""))


def build():
    files = generated()
    for name, text in files.items():
        (ROOT / name).write_text(text, "utf-8")
    (ROOT / "icons").mkdir(exist_ok=True)
    for size in (16, 32, 48, 128):
        (ROOT / "icons" / f"icon{size}.png").write_bytes(_png(size))
    stamp = {
        "build": "bit35-1",
        "sources": {name: hashlib.sha256(text.encode("utf-8")).hexdigest()
                    for name, text in sorted(files.items())},
    }
    (ROOT / "build.json").write_text(json.dumps(stamp, indent=1) + "\n", "utf-8")
    return stamp


def pack():
    build()
    out = ROOT / "visaly-extension.zip"
    names = ["manifest.json", "service-worker.js", "core.js",
             "popup.html", "popup.js",
             "options.html", "options.js", "extension.css", "fill.js", "agent.js",
             "panel.html", "panel.js", "build.json", "README.md"] + \
            [f"icons/icon{s}.png" for s in (16, 32, 48, 128)]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name in names:
            bundle.write(ROOT / name, name)
    return out


if __name__ == "__main__":
    print(pack() if "--zip" in sys.argv else build())
