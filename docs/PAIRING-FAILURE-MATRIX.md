# Pairing failure matrix (Bit 52)

Live failure: `VIS-PAIR-PROBE-404-P8765-Ebit51-1-A-` after a complete
fresh install. The extension was current; whatever answered on 8765
gave identity 404, and pairing refused **before** trying the hello —
the one authoritative question: does Visaly accept this code?

## Rules now

1. **Hello is authoritative; identity is advisory.** Any service that
   shows itself to be Visaly (identity answer, or its own front-page
   title) always gets the hello. Identity 404/403 never blocks.
2. **Build mismatch is a warning, never a failure.** Older app, newer
   app, older extension: if hello accepts, pairing saves and the
   banner names the older side to update when convenient. The pairing
   protocol is backward compatible.
3. **Only three things fail pairing:** wrong code (Visaly refused),
   foreign service on every candidate number (code never sent there),
   or no Visaly answering anywhere (code never sent).
4. **Spare numbers:** if 8765 is held by a stale Visaly that cannot be
   proven safe to restart, or a foreign program, the launcher starts
   the current build on 8767–8776, proves it by identity, and opens
   the dashboard there. The extension scans 8765–8776 and handshakes;
   the number that accepts is saved.
5. **Provenance proof:** installer/launcher print build, URL/number,
   and the copy + Python that answered. `--self-test` scans all
   numbers and proves the handshake without reading/sending the code.
6. **Loopback never proxies:** identity probes bypass proxy env vars.

## Matrix

| Case | Detection | Outcome |
|---|---|---|
| Fresh install, current app | identity 200, build match | hello → saved |
| Upgrade, stale own process restartable | identity 404/old build, own pid | stop own, restart, identity proof |
| Upgrade, stale process unverifiable | identity 404, pid unknown/foreign-looking | current build on spare number; extension discovers |
| Old app, hello works | identity 404, Visaly title | hello → saved + update warning |
| New app, old extension | identity build > extension | hello → saved + reload warning |
| Old app build, new extension | identity build < extension | hello → saved + update warning |
| Foreign program on 8765 | no identity, no Visaly title | code never sent; spare number used |
| Wrong code | hello 401/403/404 from Visaly | wrong-code, saved code kept |
| App down | all numbers refuse | not-found, code never sent |
| Alternate port | current identity on 8767–8776 | saved with that number |
| IPv6-only confusion | server binds 127.0.0.1; probes use 127.0.0.1 | no ::1 dependency |
| Proxy env set | probe opener has no proxy handler | loopback stays local |
| Profile absent | token issued pre-profile | identity pairing_ready true, hello works |
| Token unreadable | identity pairing_ready false | named server-error, other numbers scanned |
| Multiple installs | each number handshakes independently | first accepting copy wins; number saved |
| Multiple Chrome profiles | extension storage is per-profile | pair each profile once; app proof is global |
| Stale staged extension folder | build pill + identity build compare | warning on success; repair restages all folders |
| Server busy/starting | hello timeout | one retry, then timeout state; saved-unverified if accept preceded stall |
