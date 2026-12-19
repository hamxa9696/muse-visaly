# Autonomous quality system: maximum quality, minimum back-and-forth

Goal: the user should meet finished behaviour, not discover bugs.
Every layer either prevents a failure, self-heals it safely, or
names it plainly with a diagnostic code — never silent wrongness.

## Runtime invariants (self-heal, already partly shipped)

- **One server:** launch scans ports, adopts newest proven own
  server, retires stale own servers, never foreign/busy ones
  (Bit 77). UI/API build mismatch banner instead of lying defaults.
- **Version handshake everywhere:** server, web bundle, extension,
  installer and data schema carry stamps; mismatch warns with the
  older side named and the one click that fixes it. Build stamps
  must agree in-tree (`proof_gate.py`, extension stamp test).
- **Schema negotiation:** older code never opens newer data;
  backup-before-migrate, atomic migration, rollback (Bit 28).
- **No silent fallback:** native→browser, real Chrome→walker,
  writer→deterministic, auto-update failure→rollback: each named
  on screen with reason and diagnostic code.
- **Safe auto-repair only:** restage extension, restart stale own
  server, requeue vanished tasks, salvage verified profile facts.
  Never auto-repair by guessing candidate facts, signing, or
  submitting.

## Compatibility matrix (old/new must degrade plainly)

UI old + API new, UI new + API old, extension old/new vs server,
installer old vs data new, writer CLI versions, Chrome profiles.
Each pair: works, warns with fix click, or refuses plainly.
Frozen-timer class (missing fields defaulting to lies) is banned:
missing contract fields render "unknown — update/reload", never 0.

## Prevention layers

Proof-first classes and reality ladder (docs/PROOF-FIRST.md);
golden journeys in real Chromium in CI; form zoo recorded traces;
writer process-boundary fakes; property/fuzz/chaos suites
(test_chaos, form robustness); visual screenshots per journey
state (visual-regression diffing is roadmap); contract tests for
error shape, stamps, identity.

## Bug-to-gate rule

Every live failure becomes a permanent simulation before its fix
closes, recorded in `docs/quality-registry.json` with its gate
test and CI token; `test_quality_registry.py` fails if a gate
disappears. A fix without a gate is not done.

## Diagnostics without telemetry

`scripts/diagnostics_bundle.py`: local-only versions/stamps/OS,
redacted, no candidate data/codes/tokens. User sends it only if
they choose. Diagnostic codes (VIS-WRITER-…, VIS-PAIR-…) map to
one plain next step each.

## Release train

Push → CI platform jobs → auto-update canary on open → rollback
to exact previous commit on install/proof failure. Roadmap:
staged rollout rings, visual-regression diffs in CI, anonymised
trace replay from live-proof, property-based form fuzzing in CI,
signed/notarised Mac build, Chrome Web Store channel.
