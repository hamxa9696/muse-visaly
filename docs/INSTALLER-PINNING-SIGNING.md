# Installer pinning and signing — the path, and what is UNPROVEN

Status (bit85): **hash-lock landed and installers consume it (--require-hashes then --no-deps); signing UNPROVEN.**
Step 1 below is done in-repo: `requirements.lock` carries sha256
hashes for every published file of every pin (30/30 pins, 957
hashes, all platforms), `quality_gate.py` requires them, and CI
installs with `--require-hashes`. Proof is this bit's CI run on
Mac + Windows; until it is green the claim stays UNPROVEN.
Negative control done locally bit84: a scratch lock with every
hash tampered is refused by `pip download --require-hashes`
(exit 1, hash mismatch named). Nothing in this document is a claim
that Visaly's installers are hash-locked, signed, or notarised
today. It is the concrete path to get there, what already exists,
and the exact proof each step needs before the claim in
`quality/claims.json` ("Installer dependency pinning +
signing/notarisation", L5) may move. Signing and notarisation stay
UNPROVEN until the product owner holds the certificates named
below and a signed build has been verified on a real Mac and a
real Windows PC — CI alone cannot close an L5 claim about the
owner's machines, and no certificate may ever be committed to this
repository or pasted into a chat.

## Where things stand today (checked, not assumed)

| Piece | Today | Evidence |
|---|---|---|
| Python versions | Exact pins in `requirements.lock` (30 packages, direct + transitive) | `scripts/verify_pins.py` |
| Python hashes | sha256 for every published file of every pin (957 hashes) | `verify_pins.py --require-hashes` |
| Web dependencies | `web/package-lock.json`, 166 packages with npm integrity hashes; CI uses `npm ci` | `verify_pins.py` |
| CI test install | `pip install --require-hashes -r requirements.lock` then `pip install -e . --no-deps` on Mac + Windows | `.github/workflows/checks.yml` |
| Person's installer | `install.sh` / `install.ps1` still resolve version **ranges**: `pip install -e "$root[render,web]"`, plus an unpinned `pip install --upgrade pip` and `playwright install chromium` | `install.sh`, `install.ps1` |
| Mac app | Built on the person's own Mac with `swiftc`, ad-hoc signed at best; no Developer ID, no notarisation | `docs/DESKTOP-APP.md` |
| Windows | A shortcut into the Visaly folder; no signed `.exe`/installer, no Authenticode signature | `docs/DESKTOP-APP.md` |
| Release provenance | No build provenance attestation; updates are git fast-forward from the repository | `docs/RELEASE.md`, `docs/AUTO-UPDATE.md` |

`scripts/verify_pins.py` is the gate for the pinning half:
stdlib-only, no network. It fails on an unpinned or duplicate lock
line, a direct dependency missing from the lock, a web dependency
locked without an integrity hash, and (with `--installed`) an
installed version that differs from the lock. `scripts/quality_gate.py`
runs it on every gate pass. `--require-hashes` exists for the day
hashes land: it fails while any Python pin lacks a `--hash`, so the
hash claim can never be made by accident before it is true.

## Step 1 — hash-lock the Python lock (done bit84, CI proof pending)

Goal: `pip install --require-hashes -r requirements.lock` succeeds
on Mac (arm64 + x86_64) and Windows, Python 3.11 and 3.12.

1. Regenerate the lock with hashes for **all** target platforms,
   not just the machine generating it. A lock carrying only Linux
   wheel hashes fails `--require-hashes` on a Mac. Use a resolver
   that emits universal hashes (for example `uv pip compile
   --generate-hashes --universal` or `pip-compile
   --generate-hashes` run per platform and merged), keeping the
   exact versions already pinned unless a version bump is its own
   reviewed change with the full suite + CI.
2. Keep environment markers where they are true (`tzdata` is
   Windows-only; `truststore` is pinned unconditionally because
   httpcore2 requires it on every platform — a Windows-only marker
   broke `--require-hashes` on Mac CI, bit84 first run)
   so one lock serves both systems.
3. Flip the gate: quality_gate calls `verify_pins.py
   --require-hashes` (one line), and CI installs with
   `pip install --require-hashes -r requirements.lock`.
4. Proof: CI green on Mac + Windows for both Pythons with
   `--require-hashes`, plus one deliberate negative control — a
   tampered hash in a scratch copy must fail the install. Until
   then this step is UNPROVEN; do not hand-write hashes.

Also pin the two unpinned installer fetches or remove them:
`pip install --upgrade pip` becomes a pinned pip (or is dropped —
the venv's bundled pip is enough), and the Playwright Chromium
download is already version-bound by the pinned `playwright`
package; record its browser revision in the release notes so a
changed browser is visible.

## Step 2 — installers consume the lock

Goal: the thing a person runs installs exactly what CI tested.

1. `install.sh` and `install.ps1` replace
   `pip install -e "$root[render,web]"` with
   `pip install --require-hashes -r "$root/requirements.lock"`
   followed by `pip install -e "$root" --no-deps` (the same two
   lines CI already runs).
2. Both installers run `scripts/verify_pins.py --installed` at the
   end and fail in plain words if the installed set differs from
   the lock — no silent fallback to ranges, ever.
3. Proof: the real-installer CI jobs on Mac and Windows, then a
   fresh install on the owner's Mac and Windows PC. An installer
   change proven only by reading it is UNPROVEN (docs/PROOF-FIRST.md).

## Step 3 — CI provenance

Goal: anyone can check that a released artifact came from this
repository's CI, from a named commit.

1. Pin every GitHub Action by full commit SHA (today they are
   version tags: `actions/checkout@v4` and friends), and keep
   `permissions: contents: read` as the default, widening only the
   release job.
2. On a release tag, build the artifacts in CI and attach a
   provenance attestation (`actions/attest-build-provenance`, which
   needs `id-token: write` + `attestations: write` on that job
   only), plus a `SHA256SUMS` file for every artifact.
3. Publish the verification command beside the download
   (`gh attestation verify <file> --repo <owner>/<repo>`), and
   record the commit, lock hash, and browser revision in the
   release notes.
4. Proof: verify one real release artifact from a clean machine
   with the published command. A workflow file that has never
   produced a verified artifact is UNPROVEN.

## Step 4 — Mac signing and notarisation (owner certificate)

Needs the owner: a paid Apple Developer Program membership and a
**Developer ID Application** certificate. The certificate and its
password live only in the owner's keychain / CI secrets
(`MACOS_CERT_P12`, `MACOS_CERT_PASSWORD`, notarisation credentials
as an App Store Connect API key) — never in the repo, never in chat.

1. Build `Visaly.app` in CI on macOS (both architectures, as the
   swiftc job already proves compilation), with the hardened
   runtime and an entitlements file that asks for nothing the app
   does not use.
2. Sign: `codesign --force --options runtime --timestamp
   --sign "Developer ID Application: <owner> (<team id>)" Visaly.app`,
   then verify: `codesign --verify --deep --strict Visaly.app`.
3. Notarise: `xcrun notarytool submit Visaly.zip --key … --wait`,
   then staple: `xcrun stapler staple Visaly.app`, and verify with
   `spctl --assess --type execute Visaly.app` on a Mac that did not
   build it.
4. Until then the honest words stay as they are in
   docs/DESKTOP-APP.md: built on your own Mac, ad-hoc signed, not
   notarised, not for redistribution. UNPROVEN until a notarised
   build passes Gatekeeper on the owner's Mac.

## Step 5 — Windows Authenticode signing (owner certificate)

Needs the owner: a code-signing certificate (OV or EV; EV or an
Azure Trusted Signing identity avoids the SmartScreen reputation
warm-up). The key lives in the owner's token/HSM or CI secrets —
never in the repo, never in chat.

1. Ship a real signed installer or launcher `.exe` (today Windows
   gets an unsigned shortcut; shortcuts cannot carry a signature).
2. Sign with timestamping so signatures outlive the certificate:
   `signtool sign /fd SHA256 /tr http://timestamp.digicert.com
   /td SHA256 /a VisalySetup.exe`, then verify:
   `signtool verify /pa /v VisalySetup.exe`.
3. Proof: install on the owner's Windows PC and confirm the
   publisher name shows in the UAC/SmartScreen prompt with no
   "unknown publisher" warning. UNPROVEN until then.

## What closes the claim

The `quality/claims.json` installer claim moves only when all of
these are on record: hash-locked lock installed with
`--require-hashes` in CI and by both installers (Steps 1–2), one
provenance-verified release artifact (Step 3), a notarised Mac
build passing Gatekeeper on the owner's Mac (Step 4), and a signed
Windows installer showing the owner's publisher name on the
owner's PC (Step 5). Partial progress is reported as exactly that
— which steps are proven, which are UNPROVEN, and why.
