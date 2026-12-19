# Self-testing: Muse attacks Visaly before the user meets it

`python scripts/selftest.py` (also a unit gate and a CI step) runs,
deterministically and with synthetic data only:

1. **Hostile API fuzz** — malformed bodies to real endpoints; every
   error must be a plain detail string, never a raw object or 5xx.
2. **Autonomous route explorer** — every GET route; no 5xx, no
   `[object Object]` leak.
3. **Hostile state personas** — corrupt, unicode, huge, empty and
   mixed documents through content classification; never crash.
4. **Invariants** — build stamps agree everywhere, every
   bug-to-gate registry gate exists, installers name silent-fallback
   refusal in words.
5. **Seeded-bug mutation score** — known bug classes (stale stamp,
   missing gate, raw-object detail, silent fallback, raw 422 list)
   are injected into invariant inputs; the harness must detect all.
   A miss means the gate is blind, not that the product is fine.
6. **Release rehearsal** — the mutation layer doubles as old/new
   mismatch rehearsal before a push can ship it.

Reality score: L2 contract + L3-adjacent route exploration locally;
platform proof (real swiftc/installers/Chrome prompts) remains
L4/L7 and is UNPROVEN while CI billing blocks Actions execution.
New live failures must add a persona/mutation case here plus a
bug-to-gate registry entry before their fix closes.
