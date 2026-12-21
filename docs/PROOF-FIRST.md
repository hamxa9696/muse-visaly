# Proof-first: how bugs are caught before the user meets them

## Why the Mac Swift bug survived small bits

Bits were small and edge cases were listed, but proof ran against
mocks of the very thing that was broken: desktop tests mocked
`swiftc`, so a property that does not exist compiled "fine" in every
test. No CI job compiled Swift, the installer silently substituted a
browser fallback, and "done" meant unit tests green — not the native
window existing. The same shape caused earlier live failures:
pieces tested, journey not; state with several truths; fixture proof
presented where live proof was the gate.

Rule: **a mock can cover branches; only the real thing closes a
claim.** Compiler claims need the compiler. Browser claims need a
browser. Installer claims need the installer, on that platform.

## The mechanism

1. **Classify the change** (`scripts/proof_gate.py --changed ...`):
   mac-native, windows, web-ui, extension, api-contract, writer,
   server-lifecycle, form-fill. Each class names its required proof.
2. **Unproven is a state, not a pass.** A proof that cannot run on
   this machine is printed UNPROVEN and must be covered by its CI
   platform job before the bit closes. Never claim it locally.
3. **CI required checks** (`.github/workflows/checks.yml`, every push):
   ruff; tsc + bundle-drift; unit suite on Windows and Mac, Python
   3.11/3.12; form zoo + bench + extension/filler render; **journey
   and extension-journey render**; writer check; fresh-user smoke;
   **real swiftc both arches**; **real installers both platforms**
   (Mac bundle must be native); release manifest/health; proof gate.
4. **Contract gates:** UI/API error shape, build stamps agreeing
   across server/web/extension, identity/version handshake, stale
   server simulation — the classes behind the frozen-timer and
   [object Object] failures.
5. **Writer mock matrix** is correct here (auth, limit, timeout,
   malformed, slow, signed-out shadowing) because the real writer
   is the candidate's own account; live sign-in stays live-only.
6. **No silent fallback.** Any substitution (browser for native,
   walker for real Chrome, deterministic for writer) is named on
   screen and in the installer output, with the reason.

## Bit closure criteria

A bit closes only with: root cause named; reproduction before fix
(screenshot, failing test, or compiler error); fix; the class proofs
above green or explicitly UNPROVEN with the CI job that covers them;
build stamp bumped everywhere; pushed and read-back verified; plain
retest clicks; honest live-only list. "Tests pass" alone never
closes a platform, journey, or installer claim.

## Residual live-only proof

Real Mac WKWebView dialogs/downloads/Gatekeeper, real Windows
installer/shortcut/winget, real Chrome permission prompts, the
candidate's signed-in writer, live employer forms and block rates.
These are stated per bit, never implied done.

## Reality ladder (maximum reality-based simulation)

Framework v5 levels (bit82 remap; the old private L1-L7 ladder is
retired): L0 static < L1 unit (mocks only here) < L2 contract <
L3 integration (real server/database/filesystem) < L4 journey
(real Chromium + real extension + observers) < L5 platform (real
Mac/Windows compiler, installer, OS). `proof_gate.py` prints a
reality score per bit; unproven proof caps the score at L3 until
its CI job covers it. Fresh-install, recorded traces and the
user's own machine are evidence strengths within L4/L5, and stay
UNPROVEN in quality/claims-ledger.md until actually run.

Scenario matrix simulated at the highest feasible level, with
synthetic candidate/data only: network latency, offline, 429/
Retry-After, stale server/extension/build mismatch, permission
granted/declined/revoked, GUI-launch PATH (no Homebrew/nvm),
multiple Chrome profiles and profile mismatch, writer CLI fakes at
the process boundary (auth/limit/timeout/malformed/slow/cancel)
plus opt-in real-CLI smoke on the candidate's own sign-in, visual
screenshots of every journey state, mixed/duplicate/unreadable
documents, wedged queues and vanished tasks.

Cannot be simulated honestly: the candidate's real sign-in state
and rate limits, Gatekeeper/TCC and Windows SmartScreen prompts,
real Chrome permission prompts, live employer anti-bot behaviour,
and hardware (8 GB memory pressure). Those stay UNPROVEN live items,
named per bit with the diagnostic code to send back.
