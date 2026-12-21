# Gate R — machine snapshots, upgrade/rollback, fault rehearsal

Framework v5 Gate R is the "not the developer's clean checkout" gate:
fresh machines, dirty data, taken ports, locked-down computers,
upgrades over real data, writers offline, and a human who is not the
owner. `scripts/gate_r.py` rehearses everything that can be
rehearsed honestly on synthetic temp data and names the rest
UNPROVEN. A temp rehearsal is **L3 integration evidence**; it never
promotes itself to L5, and the claims ledger keeps the real-data /
real-machine / human-tester claims UNPROVEN until they happen.

Run it: `python3 scripts/gate_r.py` (`--json`, `--only NAME ...`).
Exit 0 means no scenario failed; skips are printed by name with the
reason, never silently dropped. All state lives in a fresh temp
directory per scenario; nothing touches real candidate data.

## Snapshots

| Snapshot | Machine state | What must happen | How the harness proves it |
|---|---|---|---|
| `fresh` | Empty data home, first run | Candidate folder + database created at current schema, healthy | `db.candidate_root` + `db.transaction(create=True)` under a temp `JA_DATA_HOME`; schema version, expected tables, `release.healthy` |
| `dirty-stale` | Old schema (N-2), seeded rows, stale server registry, half-written state file, old pairing record | Upgrades in place, data kept, verified backup taken first, stale files not silently deleted | Wound-back real database + stale files; migration, row check, backup at old version |
| `port-conflict` | A foreign program already holds the dashboard port | Plain-words refusal, nothing started, foreign program untouched (never killed, never adopted) | Real foreign HTTP server on an ephemeral port; `probe_server` says `other`, `_ensure_current_server_one` refuses and its starter is never called |
| `locked-down` | Managed/synced machine: data path is a symlink, data read-only | Symlinked candidate paths refused; read-only data refused with nothing written, where permission bits bind | Symlink refusal always; read-only sub-check runs only when `os.access` says bits are effective — as root (this VM) or where Windows ignores them it is printed UNPROVEN, not faked |
| `upgrade-rollback` | Existing data at N-1 and N-2; also data newer than the code | Upgrade migrates with a hash-verified backup; rollback restores version + rows and keeps a pre-restore copy; re-upgrade works; newer-than-code data refused plainly, bytes unchanged | Full cycle per version through `db.transaction` + `release.restore`, manifest SHA-256 verified |
| `offline-writer` | No writer installed/signed in; broken writer binaries | Plain next step ("None is ready yet…"), exit 3, no traceback | `ja.writer_check` subprocess with empty HOME/PATH plus fake failing `claude`/`codex`; if a real writer is found anyway the scenario skips by name |

## Design rules

- **Synthetic only.** Seeded rows are probe strings in a table
  migrations do not touch; no candidate data, no network beyond a
  loopback foreign server the harness itself starts and stops.
- **Refusals are assertions.** Port conflict, symlink, read-only and
  newer-data scenarios pass only when the product refuses *plainly*
  and leaves the other party / the bytes exactly as found.
- **Skip is a status, not a pass.** A scenario that cannot simulate
  its machine here (root ignoring permission bits, a real writer
  that cannot be hidden) says so in its detail line.
- **No silent substitution.** The harness calls the product's own
  `db`, `release`, `desktop_launch` and `writer_check` paths — the
  same code a user's machine runs — not reimplementations.

## Still UNPROVEN (Gate R does not pass on rehearsal alone)

- Upgrade/rollback N-1/N-2 over **real user data** on the user's
  own Mac and Windows machines (L5).
- A **non-owner human tester** walking the Journey Cards.
- Installer dependency pinning and signing/notarisation.
- Locked-down behaviour where permission bits bind, until run as a
  non-root user on Mac/Windows (CI runners are non-root; the
  sub-check activates there automatically).

`scripts/quality_gate.py` checks this harness and document are
present with all six scenarios named; `tests/test_bit83_sentinels_gate_r.py`
runs the harness end to end.
