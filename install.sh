#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
python_bin="${JA_PYTHON:-python3}"
codex_dir="${CODEX_HOME:-$HOME/.codex}"
claude_dir="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
bin_dir="${JA_BIN_DIR:-$HOME/.local/bin}"

"$python_bin" -c 'import sys; sys.exit("Visaly requires Python 3.11 or later.") if sys.version_info < (3, 11) else None'

targets=()
if command -v codex >/dev/null 2>&1 || [[ -d "$codex_dir" ]]; then
  targets+=("$codex_dir/skills/rolecraft")
fi
if command -v codex >/dev/null 2>&1 || [[ -d "$HOME/.agents" ]]; then
  targets+=("$HOME/.agents/skills/rolecraft")
fi
if command -v claude >/dev/null 2>&1 || [[ -d "$claude_dir" ]]; then
  targets+=("$claude_dir/skills/rolecraft")
fi
for path in "$bin_dir/ja" "$bin_dir/visaly" ${targets[@]+"${targets[@]}"}; do
  expected="$root/skill"
  if [[ "$path" == "$bin_dir/ja" ]]; then expected="$root/.venv/bin/ja"; fi
  if [[ "$path" == "$bin_dir/visaly" ]]; then expected="$root/.venv/bin/visaly"; fi
  if [[ -e "$path" || -L "$path" ]]; then
    if [[ ! -L "$path" || "$(readlink "$path")" != "$expected" ]]; then
      printf 'Existing path needs to be moved before installation: %s\n' "$path" >&2
      exit 2
    fi
  fi
done

printf 'Installing Visaly in %s ...\n' "$root"
venv="$root/.venv"
if [[ -e "$venv" || -L "$venv" ]]; then
  if [[ -L "$venv" || ! -f "$venv/.rolecraft-managed" ]]; then
    printf 'Existing virtual environment is outside this installer’s ownership: %s\n' "$venv" >&2
    exit 2
  fi
fi
printf 'Step 1 of 4: making the Python folder Visaly uses...\n'
# Ownership marker first: an interrupt during venv creation used to
# leave a markerless .venv the next run refused as foreign, for ever.
mkdir -p "$venv"
touch "$venv/.rolecraft-managed"
"$python_bin" -m venv "$venv"
touch "$venv/.rolecraft-managed"
"$venv/bin/python" -m pip install --quiet --upgrade pip
# the engine and the `ja` command, PDF printing, and the Visaly app
printf 'Step 2 of 4: installing Visaly and its parts (a few minutes)...\n'
"$venv/bin/python" -m pip install --require-hashes -r "$root/requirements.lock"
"$venv/bin/python" -m pip install --no-deps -e "$root"
if [[ -n "${JA_CHROMIUM:-}" ]]; then
  if ! JA_CHROMIUM="$(command -v "$JA_CHROMIUM")"; then
    printf 'JA_CHROMIUM names a browser that is not on this computer. Fix it or unset it, then run this again.\n' >&2
    exit 2
  fi
  export JA_CHROMIUM
fi
# Visaly's own form window needs Playwright's Chromium (Google Chrome no longer loads a helper
# from a folder), so it is installed even when JA_CHROMIUM names another browser for PDFs.
printf 'Step 3 of 4: installing the browser part Visaly fills forms with...\n'
"$venv/bin/python" -m playwright install chromium
printf 'Step 4 of 4: checking everything works...\n'
"$venv/bin/ja" doctor --render
if [[ -n "${JA_CHROMIUM:-}" ]]; then
  printf '%s\n' "$JA_CHROMIUM" > "$venv/rolecraft-chromium"
fi
(
  umask 077
  mkdir -p "${JA_DATA_HOME:-$HOME/job-apply-data}/candidates"
)
mkdir -p "$bin_dir"
if [[ ! -L "$bin_dir/ja" ]]; then ln -s "$root/.venv/bin/ja" "$bin_dir/ja"; fi
if [[ ! -L "$bin_dir/visaly" ]]; then ln -s "$root/.venv/bin/visaly" "$bin_dir/visaly"; fi
for path in ${targets[@]+"${targets[@]}"}; do
  mkdir -p "$(dirname -- "$path")"
  if [[ ! -L "$path" ]]; then ln -s "$root/skill" "$path"; fi
done
# Mac: build/update ~/Applications/Visaly.app, Visaly's own window (not a browser
# tab). Only the bundle is replaced; your Visaly data folder is never touched, so
# re-running this installer to update preserves everything. Without swiftc the
# app still builds with a fallback launcher and says so plainly.
visaly_app=""
partial=0
if [[ "$(uname -s)" == "Darwin" ]]; then
  visaly_app="$HOME/Applications/Visaly.app"
  # Never overwrite a foreign app that shares the name.
  if [[ -d "$visaly_app" && ! -f "$visaly_app/Contents/Resources/visaly-config.json" ]] \
      && ! grep -q 'local.visaly.app' "$visaly_app/Contents/Info.plist" 2>/dev/null; then
    printf '%s already exists and is not Visaly. Move it, then run this again.\n' "$visaly_app" >&2
    exit 2
  fi
  app_rc=0
  "$venv/bin/python" -m ja.desktop_app build-mac \
      --app "$visaly_app" --repo "$root" --python "$venv/bin/python" \
      --port "${VISALY_PORT:-8765}" || app_rc=$?
  if [[ "$app_rc" == 3 ]]; then
    # Bundle built but NOT native: say so plainly, never silently
    # pass a browser fallback off as the desktop app.
    printf 'Visaly is installed, but the native Mac window was NOT built (see the compiler error above); Visaly.app will open in a browser window until install.sh succeeds natively.\n' >&2
    partial=1
  elif [[ "$app_rc" != 0 ]]; then
    printf 'Visaly.app could not be built; Visaly itself is installed. Start it with: %s/visaly\n' "$bin_dir" >&2
    visaly_app=""
    partial=1
  fi
fi
case ":$PATH:" in
  *":$bin_dir:"*) ;;
  *) printf 'Add %s to PATH to run ja and visaly by name (or use the full path below).\n' "$bin_dir" ;;
esac
printf '\n'
# the writer: Claude Code or Codex on the candidate's own plan (installed and signed in once)
writers=0
"$venv/bin/python" -m ja.writer_check || writers=$?
if [[ "$writers" != 0 && "$writers" != 3 ]]; then
  printf 'The writing-helper check did not finish (exit %s). the Writer step in Visaly will check again.\n' "$writers" >&2
  partial=1
fi
if [[ "$writers" == 3 && -t 0 && -z "${CI:-}" ]]; then
  read -r -p 'Install Claude Code now with the official installer from claude.ai? [y/N] ' answer
  if [[ "$answer" =~ ^([yY]|yes)$ ]]; then
    curl -fsSL https://claude.ai/install.sh | bash
    printf 'Claude Code is installed. Open a new terminal, run: claude   then type /login to sign in.\n'
  else
    printf "Skipped. Visaly's Writer step shows how to install Codex or Claude when you are ready.\n"
  fi
fi
# Bit 51: an old Visaly server still running from before this update
# must not keep the port. Refresh restarts only a verifiably-own stale
# server and proves the new build by identity; if nothing is running
# it starts nothing. A foreign program on the port is never closed.
if ! PYTHONPATH="$root/src" "$venv/bin/python" -m ja.desktop_launch --refresh-server; then
  printf 'Visaly is installed, but the old copy still running could not be restarted for you. Close Visaly completely, then open it again.\n' >&2
  partial=1
fi
if [[ "$partial" == 1 ]]; then
  printf '\nVisaly is installed, with the problem named above still to fix.\n'
else
  printf '\nVisaly is installed.\n'
fi
if [[ -n "$visaly_app" ]]; then
  printf '  Start Visaly:   open "%s"   (Visaly in its own window, not a browser tab)\n' "$visaly_app"
  printf '                  or double-click Visaly.app in your Applications folder.\n'
else
  printf '  Start Visaly:   "%s/visaly"   (opens Visaly in its own window at http://127.0.0.1:%s)\n' "$bin_dir" "${VISALY_PORT:-8765}"
fi
exit "$partial"
