# Gate R — real-machine plan (bit 84)

`quality/GATE-R.md` + `scripts/gate_r.py` rehearse Gate R on
synthetic temp data (L3). This plan is the L5 remainder: what runs
on real machines, in what order, with what evidence, and what stays
UNPROVEN until it does. Nothing here is claimed done; each row names
its observer and the artifact that closes it.

## Machines and order

1. **Owner Mac** (2021 M1, 8 GB — the constrained machine, first
   because it is where failures hurt): update to the candidate
   build, reload the extension, walk the six Journey Cards.
2. **Owner Windows PC**: same, after Mac passes or its failures are
   filed as museum exhibits.
3. **Non-owner human tester** (30 minutes, goals not steps, per
   Framework v5): fresh install on their own machine if possible;
   every stumble becomes a museum exhibit + UX rule.
4. **CI runners** (already L5 for compile/install): keep as the
   regression floor, never as a substitute for 1–3.

## Per-machine checklist (evidence in brackets)

- [ ] Fresh install from the repository at the named commit;
      installer output saved [log file + build pill screenshot].
- [ ] `visaly://` wake: close the app, press "Open Visaly for me"
      in the extension, app opens and pairing saves itself
      [screen recording or timed screenshots].
- [ ] Extension pairing + Allow in the real Chrome profile
      [options page screenshot showing build pill + Allow state].
- [ ] Straight to documents after pairing; mixed folder sorted
      [screenshot with sorted counts].
- [ ] Writer signed in; profile built; one tailored CV + cover
      letter generated [files + token count from budget ledger].
- [ ] One real complex employer form filled in real Chrome, never submitted: fill time, fields total/filled/parked, documents
      attached [metrics note + screenshot, no personal answers].
- [ ] Answer-here card for a parked work-authorisation question
      [screenshot before/after].
- [ ] Upgrade over existing data (N-1 → candidate) then rollback
      drill on a copy of the data folder [backup manifest hashes].
- [ ] Port conflict: foreign program on the dashboard port →
      plain refusal, foreign program untouched [screenshot].
- [ ] Low-resource pass on the 8 GB Mac with Chrome + writer open:
      no freeze, timers advance [timed note].
- [ ] One-tap bug report / diagnostics bundle captured once and
      inspected: no candidate data inside [bundle file list].

## Rules

- Synthetic or owner-consented data only; evidence never includes
  passwords, one-time codes, the data folder, or answer screenshots
  with personal data.
- First failure stops the walk: step, screenshot, diagnostic code.
  The failure becomes a Bug Museum exhibit + registry entry before
  the fix closes (Framework v5 Layer 4).
- A row closes only with its artifact attached to the claims
  ledger at L5; "it worked on my machine" without the artifact is
  UNPROVEN.
- Human tester is not the owner and not the Builder; their session
  is scored against the Journey Cards, not against instructions.

## Still UNPROVEN until this plan runs

- Real-machine install/pairing/wake/Allow on owner Mac + Windows.
- Writer sign-in and tailored-document quality on owner machines.
- Five live employer forms (Bits 11/12) and real-ATS hardening.
- Non-owner human tester session.
- Installer signing/notarisation (owner certificates) and
  installer consumption of the hash-pinned lock.
