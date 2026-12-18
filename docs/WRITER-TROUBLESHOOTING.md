# Writer troubleshooting (Mac and Windows)

Visaly writes through your own Codex or Claude CLI. Profile building
now survives the common failure modes; when it cannot, it shows one
plain next step plus a diagnostic code you can send to support. The
code never contains your documents, prompts, or sign-in details.

| Code | Meaning | Next step |
|---|---|---|
| VIS-WRITER-AUTH | Writer not signed in / session expired | Sign in once (Writer section), retry |
| VIS-WRITER-LIMIT | Plan usage/rate limit | Wait for reset, or pick the other writer |
| VIS-WRITER-TIMEOUT | Writer did not finish in time | Retry; main CV is sent first |
| VIS-WRITER-BUDGET | Visaly token guard stopped the call | Fewer documents, or tomorrow |
| VIS-WRITER-MODEL | Writer rejected model/options (version drift) | Update the writer, or pick the other |
| VIS-WRITER-START | CLI not found / cannot start | Open Codex/Claude once, sign in, retry |
| VIS-WRITER-PERMISSION | OS refused to run the writer | Check the writer opens normally |
| VIS-WRITER-NETWORK | Service unreachable / overloaded | Check connection, retry |
| VIS-WRITER-SHAPE | Answer unreadable | Retry |
| VIS-WRITER-CANCELLED | You cancelled | Build again when ready |

What Visaly does by itself (Bits 70–73):

- Finds Codex/Claude installed via Homebrew, nvm, fnm, volta, mise,
  asdf, bun, pnpm, npm-global, the ChatGPT/Claude desktop apps, and
  Windows npm/WinGet/Scoop/Store locations — even when Visaly was
  opened from Finder/Dock with a minimal PATH.
- Runs npm-installed CLIs with the Node.js it finds, repairs
  PATH/HOME/LANG for writer calls.
- Prefers a signed-in writer; a signed-out choice never shadows a
  ready one. A profile build falls back to the other writer.
- If every writer is down, reads a draft profile straight from your
  documents (role lines + achievement bullets) and stages it for
  your review with a notice. Nothing is invented; you confirm it.
- `python -m ja.writer_check` probes each writer with `--version`
  (free, no tokens) and prints the exact install/sign-in step.
