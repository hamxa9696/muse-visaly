# Security audit — Bit 27 (2026-12-17)

Scope: helper injection surface, localhost server (auth, origin, CSRF),
file paths, downloads, structure-pack import, CLI and writer subprocesses,
secrets in logs, dependency manifests, CI and update integrity. Findings
are severity-ordered; every fix has a regression test in
`tests/test_security.py` unless noted.

## Fixed

1. **High — plain Claude calls were tool-capable.** The structured writer
   path disabled tools, but the plain `hosts.command` Claude path did not.
   Prompts carry untrusted job/page text, so a crafted posting was a
   prompt-injection route to a tool-using CLI. Now `--tools ""`,
   `--strict-mcp-config`, `--no-session-persistence` on every Claude call
   except vision, which keeps only `Read` on its private crop folder.
   Codex already ran read-only sandboxed with shell features off.
2. **Medium — localhost API CSRF.** The origin check let requests with no
   `Origin` through, and GETs were unchecked. Every dashboard API call now
   requires the `x-visaly-app` custom header (a cross-site page cannot set
   it without a CORS preflight, which is never granted), `Sec-Fetch-Site:
   cross-site` is refused, bodies are capped at 32 MB, and responses carry
   CSP, `nosniff`, `Referrer-Policy: no-referrer`, frame denial and
   same-origin resource policy. Filler endpoints still authenticate with
   the helper pass; direct file links stay read-only GETs.
3. **Medium — helper relay was a general API bridge.** The extension
   loader relayed any path starting with `/` with the helper pass attached,
   so `/../settings/...` normalised into the dashboard API. The loader now
   allowlists filler paths (with application-id shape) and only accepts
   messages from its own extension contexts.
4. **Medium — SSRF from posting links.** Career-page and board fetches
   followed redirects anywhere, including local addresses. New
   `ja.netguard`: public https only, no URL credentials, hostnames resolved
   and refused when any address is non-global, every redirect re-checked,
   bodies capped. Platform ids that become URL path segments are validated
   (Greenhouse board/token, Recruitee tenant), and host suffix checks no
   longer accept lookalike domains.
5. **Medium — "local" model could leave the machine.** `OLLAMA_HOST` was
   honoured verbatim in the writer, local-model status and MLX unload
   paths. It is now localhost-only everywhere, matching the vision
   proposer's existing rule; candidate prompts cannot be redirected
   off-machine by an environment variable.
6. **Medium — XML/zip expansion.** Feed DTD refusal only scanned the first
   300 bytes; it now scans the whole payload and refuses entities. Sponsor
   spreadsheets, uploaded `.docx` files and document forms cap member
   count and total expanded size before parsing; PDFs cap pages and
   extracted text; document forms cap file size and park plainly.
7. **Low — path and symlink traversal.** The Documents library resolved
   `..` but not symlinks; a planted link could become a read path outside
   Documents. Library paths now resolve and must stay inside, symlinked
   files are refused, document downloads refuse symlinks, reveal validates
   the application id, and letter/feedback folder names are validated.
8. **Low — upload content checks.** Document upload accepted any base64
   (non-validating decode) under a supported extension. It now refuses
   oversize encodings before decoding, validates base64 strictly, and
   checks PDF/DOCX magic bytes and text decodability.
9. **Low — secrets in error text.** Writer/provider errors echoed up to 300
   characters into exceptions and logs. Credential-shaped values and known
   environment key values are redacted first.
10. **Low — helper token permissions.** The token folder/file modes are now
    tightened on every read, not only at creation.
11. **Low — dependency and CI hygiene.** Python dependency floors raised to
    maintained lines with major-version caps (including `cryptography`,
    previously unbounded); CI runs with `contents: read` and does not
    persist checkout credentials; Dependabot watches pip, npm and Actions
    weekly. The web lockfile was already committed and current.

## Checked and already sound

- Server binds `127.0.0.1` only; Host allowlist defeats DNS rebinding;
  API docs endpoints disabled; no CORS granted anywhere.
- Helper runs in an isolated world; the pass lives only in the loader
  (owner-only folder), never in page-visible code; structure-pack import
  was already size/entry capped, allowlisted and poison-tested (Bit 9).
- Downloads already type/magic/size checked, owner-only, never executed
  (Bit 24); SQL is parameterised (dynamic fragments are internal column
  names only); YAML is `safe_load`; no `eval`/`pickle`/`shell=True`;
  React escapes output and the helper builds DOM without `innerHTML`
  sinks for page data; the service worker never caches `/api`.
- Secrets live in the OS keychain/credential manager or environment, are
  read only when needed, and API-key variables are stripped from writer
  CLI environments unless API billing is chosen.

## Extension packaging (Bits 29-30)

The packaged extension (`extension/`) keeps the same relay allowlist and
pairing token, talks only to `127.0.0.1`, loads no remote code (the only
`importScripts` is the bundled `core.js`), and asks for minimal
permissions (`activeTab`, `scripting`, `storage`, `sidePanel`).
Employer-site access (`https://*/*`) and `tabs` are **optional grants
only** — Bit 30's onboarding presents granting them as the recommended
default so forms fill as they load in the candidate's own Chrome, but
Chrome requires the candidate to grant them; nothing is granted
silently and the manifest's only standing host permission remains
`http://127.0.0.1/*` (audit-tested). Granted/partial/declined/revoked
states are detected and shown; revoking stops auto-fill at once and
the activeTab per-click path remains. The pairing code lives in
extension storage on the candidate's computer; anyone with the
candidate's unlocked browser profile could read it, which is the same
boundary as the helper token file. `ja forms extension-pairing
--rotate` replaces the code server-side so a leaked/old code dies at
once. The extension's error log is local-only, capped at 100 entries,
with query strings, credential-shaped text and application ids
redacted and no answers recorded; there is no telemetry. Proof:
`tests/test_extension.py` + `tests/extension_harness.js`.

## Residual risks (documented, not hidden)

- **Any local process can still call the dashboard API** if it sets the
  custom header: there is no per-user password, by design for a
  single-candidate local app. The header stops web pages, not local
  programs or other OS accounts on a shared machine. Candidate data
  folders are owner-only; a shared-machine login remains the boundary.
- **DNS rebinding TOCTOU** on guarded fetches: the name is checked, then
  connected by name. Responses are read as capped text/JSON with no
  credentials, which bounds the impact; pinning the checked address is
  future work if a fetcher ever sends anything sensitive.
- **Installer/update integrity**: Bit 28 added verified
  backup-before-migration, atomic upgrades, a health gate, safe
  restore/downgrade and SHA-256 release manifests verified in CI
  (`docs/RELEASE.md`). Still residual: checksums prove consistency,
  not publisher origin (no signing keys); Python packages install
  from PyPI by version range without a hash lockfile; Playwright
  downloads its Chromium; the optional Claude Code install uses the
  vendor's `curl | bash` / `irm | iex` after an explicit prompt.
- **Parser risk remains** in pypdf/python-docx/Playwright/Chromium
  themselves; caps bound the blast radius, Dependabot keeps versions
  moving, and documents park instead of crashing on parse failure.
- **Prompt injection** can still influence answer *content* (that is what
  the trust check and candidate review are for); it can no longer reach
  tools, the filesystem, or the dashboard API.
