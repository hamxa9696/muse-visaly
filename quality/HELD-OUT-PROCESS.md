# Bug Museum held-out variants — builder-blind process (Framework v5 §7.5)

Museum recall on exhibits the Builder has already seen proves the
gates exist; it does not prove they catch the *next* variant of the
same bug. Held-out variants close that gap: mutated replays of museum
exhibits (same bug class, different surface — different words, timer
values, layouts, error shapes) that the Builder never reads. If a
variant leaks into the repo, the Builder can memorise it and recall
becomes theatre, so the process below is the product, not paperwork.

## Roles (one model, separate chats — Framework v5)

- **Verifier / product owner** creates, holds and commits variants.
  Only this role touches the external directory.
- **Builder** never opens, lists or receives variant content — not in
  the repo, not in a handover, not pasted into chat. The Builder sees
  only: committed hashes, per-class recall, and missed variant *ids*.
- **Test Author / gate machinery** runs `scripts/museum_heldout.py
  recall`; it prints ids, classes and counts only.

## Where variants live

- Outside the repository, in a directory named by the
  `VISALY_HELDOUT_DIR` environment variable (Verifier's machine or a
  private store the Builder chat cannot read).
- `scripts/museum_heldout.py` refuses a `VISALY_HELDOUT_DIR` inside
  the repo, and `commit` refuses when `VISALY_ROLE=builder`.
- **Never store variants in the repo** — not as fixtures, not
  "temporarily", not encoded. The only in-repo artifact is
  `quality/heldout-commitment.json`: ids, bug classes, expected
  sentinel classes and SHA-256 hashes.

## Variant format (external dir, one JSON file per variant)

```json
{"id": "heldout-001", "bug_class": "frozen-timer",
 "expected_sentinel": "frozen-timer",
 "snapshot": { "...": "page snapshot, schema in scripts/sentinels.py" }}
```

Mutate the surface, keep the class: a frozen timer at 1:37 with
different words, a duplicate message reworded, raw text in a new
shape (`{"detail": ...}` instead of `[object Object]`), a dead button
that is named but points at `#`, and so on. Include near-miss clean
variants only in the sentinel controls, not here: held-out recall is
about catching bugs, false alarms are tracked separately in
`quality/sentinel-stats.json`.

## The run, in order

1. Verifier writes variants into `VISALY_HELDOUT_DIR`.
2. Verifier commits hashes **before** any Builder change aimed at
   them: `VISALY_HELDOUT_DIR=... python3 scripts/museum_heldout.py
   commit`, and lands the updated `quality/heldout-commitment.json`.
   The commitment is what stops the set being quietly swapped after
   results are known.
3. Gate machinery verifies the external set still matches the
   commitment, then measures recall:
   `museum_heldout.py verify` and `museum_heldout.py recall`
   (recall refuses to run on a set that fails verification).
   Recall = caught / total, reported overall and per bug class; a
   variant is caught when its expected sentinel class fires on its
   snapshot.
4. Builder receives per-class recall and missed ids only, and fixes
   the *class* (sentinel or product), never the variant.
5. Re-run recall on the same committed set. A variant that has been
   revealed to the Builder in any form (debug session, screenshot,
   pasted snapshot) is **burned**: retire it, write a fresh mutation,
   re-commit. Rotation is expected; a static held-out set decays
   into a second museum.

## Honest status

Until a Verifier commits a real external set, held-out recall is
**UNPROVEN**: `quality/heldout-commitment.json` is empty,
`museum_heldout.py status` says so, `scripts/quality_gate.py` prints
it, and the claims ledger keeps "Museum held-out variants +
false-alarm rate" UNPROVEN. Machinery existing is not recall
measured. The same applies to false-alarm rates: counters in
`quality/sentinel-stats.json` start at zero and only move when real
screens are recorded (`VISALY_SENTINEL_STATS=1` in the render
journey) and a human adjudicates a finding
(`scripts/sentinels.py --false-alarm <class> --note "..."`).
