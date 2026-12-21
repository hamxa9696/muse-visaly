# Quality framework machinery (bit82, Framework v5 Phase 0–1 core)

What exists now, all deterministic and run by `scripts/quality_gate.py`
(in CI's lint job and `tests/test_bit82_framework.py`):

- **Journey Cards** — `quality/journey-cards/` (first-run set-up,
  documents, writer, extension pairing/Allow, form-fill + trust,
  jobs/apply), hash-locked in `quality/journey-cards.json`. Status is
  honestly **DRAFT**: Gate D cannot pass on a card until the product
  owner approves the visual walkthrough. Hash drift fails the gate.
- **Claims ledger** — `quality/claims.json` → generated
  `quality/claims-ledger.md` (`quality_gate.py --ledger`). A PROVEN
  claim needs its evidence artifacts present at its Framework v5
  level; everything else is listed UNPROVEN with a reason. The
  committed ledger must match regeneration exactly.
- **Universal sentinels with controls** — raw `[object Object]`, raw
  error codes, duplicate messages, unnamed buttons, wordless
  spinners. Each sentinel must catch its planted known-positive and
  pass its known-negative, or the gate fails. Wiring these into every
  L4 journey screen (not just controls) is the next Lego bit.
- **Bug Museum** — `quality/bug-museum.json`: every bug-to-gate
  registry entry has an exhibit; recall = exhibits whose gate exists
  (18/18 at bit82), plus selftest resurrected mutations. Held-out
  variants and false-alarm rates are UNPROVEN.
- **Banned-pattern ratchet** — raw async `onClick`, `onClick` calling
  `api(...)`, and silent `except: pass` are counted per file in
  `quality/banned-baseline.json` (14 / 13 / 78 at bit82). Counts may
  only fall; new occurrences fail CI. Zero is the target, reached by
  refactoring to a shared action helper, not by editing the baseline
  upward. `--update-baseline` is only for lowering it.
- **Mock-above-L1 demotion** — mock/route-fulfil counts in
  journey/render suites are recorded in `quality/mock-demotions.json`;
  those parts are demoted to L1 in the ledger, and any increase fails
  the gate until recorded with a reason.
- **Dependency pinning** — `requirements.lock` pins direct and
  transitive Python dependencies exactly; CI installs from it.
  Installer pinning and code signing/notarisation remain UNPROVEN.
- **Reality ladder** — `scripts/proof_gate.py` now uses Framework v5
  L0–L5 (static/unit/contract/integration/journey/platform); the old
  private L1–L7 ladder is retired.

## Still UNPROVEN (never claimed)

Product-owner Journey Card approval; non-owner human tester; Gate R
snapshots and upgrade/rollback rehearsal; real Chrome Allow click in
the user's profile; five live employer forms (Bits 11/12); writer
sign-in and tailored-document quality; user's own Mac/Windows
machines; museum held-out variants and false-alarm rates; installer
pinning/signing. See `quality/claims-ledger.md` for the live list.
