#!/usr/bin/env python3
"""Build the packaged extension's generated files from the helper sources.

fill.js (with the walker's field reader and ledger collector inlined,
exactly as handoff.script() makes it), agent.js and the panel are copied
from src/ja/web/ so the extension can never drift from the helper that
runs in Visaly's own browser. No app imports: the two inlined constants
are read out of forms.py by AST, so this runs on a bare Python. Icons are
the app's actual logo (web/public/icon-512.png) resized in pure Python —
never a redrawn mark. build.json stamps source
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


LOGO = REPO / "web" / "public" / "icon-512.png"


def _decode_png(data):
    """Decode an 8-bit non-interlaced PNG to (width, height, RGBA rows).

    Pure Python on purpose: the build runs on a bare Python with no image
    library, and the logo must be the app's real artwork, not a redraw.
    """
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("logo is not a PNG")
    pos, idat, header = 8, b"", None
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", chunk)
        elif kind == b"IDAT":
            idat += chunk
        elif kind == b"IEND":
            break
    width, height, depth, colour, _comp, _filt, interlace = header
    channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(colour)
    if depth != 8 or interlace != 0 or channels is None:
        raise ValueError(f"unsupported logo PNG: depth={depth} "
                         f"colour={colour} interlace={interlace}")
    raw = zlib.decompress(idat)
    stride = width * channels
    rows, prior, at = [], bytearray(stride), 0
    for _y in range(height):
        kind = raw[at]
        line = bytearray(raw[at + 1:at + 1 + stride])
        at += 1 + stride
        for i in range(stride):
            left = line[i - channels] if i >= channels else 0
            up = prior[i]
            up_left = prior[i - channels] if i >= channels else 0
            if kind == 1:
                line[i] = (line[i] + left) & 0xFF
            elif kind == 2:
                line[i] = (line[i] + up) & 0xFF
            elif kind == 3:
                line[i] = (line[i] + (left + up) // 2) & 0xFF
            elif kind == 4:
                guess = left + up - up_left
                pa, pb, pc = abs(guess - left), abs(guess - up), abs(guess - up_left)
                near = left if pa <= pb and pa <= pc else up if pb <= pc else up_left
                line[i] = (line[i] + near) & 0xFF
            elif kind != 0:
                raise ValueError(f"unsupported PNG filter {kind}")
        rows.append(bytes(line))
        prior = line
    rgba = []
    for line in rows:
        row = bytearray()
        for x in range(width):
            px = line[x * channels:(x + 1) * channels]
            if channels == 4:
                row += px
            elif channels == 3:
                row += px + b"\xff"
            elif channels == 2:
                row += bytes((px[0], px[0], px[0], px[1]))
            else:
                row += bytes((px[0], px[0], px[0], 255))
        rgba.append(bytes(row))
    return width, height, rgba


def _resize(width, height, rows, size):
    """Box-average downscale to size x size, alpha-premultiplied so
    transparent edges do not darken the mark."""
    out = []
    for oy in range(size):
        y0, y1 = oy * height / size, (oy + 1) * height / size
        row = bytearray()
        for ox in range(size):
            x0, x1 = ox * width / size, (ox + 1) * width / size
            totals = [0.0, 0.0, 0.0, 0.0]
            area = 0.0
            for sy in range(int(y0), min(height, int(y1) + 1)):
                wy = min(y1, sy + 1) - max(y0, sy)
                if wy <= 0:
                    continue
                line = rows[sy]
                for sx in range(int(x0), min(width, int(x1) + 1)):
                    wx = min(x1, sx + 1) - max(x0, sx)
                    if wx <= 0:
                        continue
                    weight = wx * wy
                    area += weight
                    at = sx * 4
                    alpha = line[at + 3] / 255
                    totals[0] += line[at] * alpha * weight
                    totals[1] += line[at + 1] * alpha * weight
                    totals[2] += line[at + 2] * alpha * weight
                    totals[3] += line[at + 3] * weight
            alpha = totals[3] / area if area else 0
            if alpha > 0:
                scale = 255 / (alpha * area)
                row += bytes((min(255, round(totals[0] * scale)),
                              min(255, round(totals[1] * scale)),
                              min(255, round(totals[2] * scale)),
                              round(alpha)))
            else:
                row += b"\x00\x00\x00\x00"
        out.append(bytes(row))
    return out


def _encode_png(size, rows):
    """Encode RGBA rows as a PNG, choosing the smallest filter per row."""
    def filtered(kind, line, prior):
        out = bytearray()
        for i, value in enumerate(line):
            left = line[i - 4] if i >= 4 else 0
            up = prior[i]
            up_left = prior[i - 4] if i >= 4 else 0
            if kind == 0:
                guess = 0
            elif kind == 1:
                guess = left
            elif kind == 2:
                guess = up
            elif kind == 3:
                guess = (left + up) // 2
            else:
                guess = left + up - up_left
                pa = abs(guess - left)
                pb = abs(guess - up)
                pc = abs(guess - up_left)
                guess = left if pa <= pb and pa <= pc else up if pb <= pc else up_left
            out.append((value - guess) & 0xFF)
        return bytes((kind,)) + bytes(out)

    body, prior = b"", bytes(size * 4)
    for line in rows:
        options = [filtered(kind, line, prior) for kind in range(5)]
        body += min(options, key=lambda b: sum(min(v, 256 - v) for v in b[1:]))
        prior = line

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(body, 9))
            + chunk(b"IEND", b""))


def _icon(size, logo=None):
    """The app's actual logo at `size` px — resized, never redrawn."""
    width, height, rows = _decode_png(
        logo if logo is not None else LOGO.read_bytes())
    if (width, height) == (size, size):
        return _encode_png(size, rows)
    return _encode_png(size, _resize(width, height, rows, size))


def build():
    files = generated()
    for name, text in files.items():
        # Bytes, not write_text: on Windows write_text turns LF into
        # CRLF, and the file then no longer matches its own stamp.
        (ROOT / name).write_bytes(text.encode("utf-8"))
    (ROOT / "icons").mkdir(exist_ok=True)
    for size in (16, 32, 48, 128):
        (ROOT / "icons" / f"icon{size}.png").write_bytes(_icon(size))
    stamp = {
        "build": "bit81-1",
        "sources": {name: hashlib.sha256(text.encode("utf-8")).hexdigest()
                    for name, text in sorted(files.items())},
    }
    (ROOT / "build.json").write_bytes(
        (json.dumps(stamp, indent=1) + "\n").encode("utf-8"))
    return stamp


def pack():
    """Pack the store zip reproducibly: sorted names, fixed timestamps
    and permissions, so the same tree always gives the same bytes (and
    the same SHA-256 to record for the upload). README.md and the
    build.json stamp stay in the folder, out of the store zip."""
    build()
    out = ROOT / "visaly-extension.zip"
    names = sorted(["manifest.json", "service-worker.js", "core.js",
                    "popup.html", "popup.js",
                    "options.html", "options.js", "extension.css", "fill.js",
                    "agent.js", "panel.html", "panel.js"]
                   + [f"icons/icon{s}.png" for s in (16, 32, 48, 128)])
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name in names:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o644 << 16
            data = (ROOT / name).read_bytes()
            if not name.endswith(".png"):  # same zip from a CRLF checkout
                data = data.replace(b"\r\n", b"\n")
            bundle.writestr(info, data)
    return out


if __name__ == "__main__":
    print(pack() if "--zip" in sys.argv else build())
