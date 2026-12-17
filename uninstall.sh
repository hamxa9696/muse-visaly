#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"

# Schedule first, while everything needed to remove it still exists.
# A leftover schedule would keep trying to run a deleted Visaly.
if [[ "$(uname -s)" == "Darwin" ]]; then
  for plist in "$HOME"/Library/LaunchAgents/com.rolecraft.*.plist; do
    [[ -e "$plist" ]] || continue
    launchctl bootout "gui/$(id -u)" "$plist" >/dev/null 2>&1 || true
    rm -- "$plist"
    printf 'Removed the daily schedule (%s).\n' "$plist"
  done
elif command -v crontab >/dev/null 2>&1; then
  if crontab -l 2>/dev/null | grep -q '# rolecraft:'; then
    crontab -l 2>/dev/null | grep -v '# rolecraft:' | crontab -
    printf 'Removed the daily schedule from crontab.\n'
  fi
fi

for path in "${CODEX_HOME:-$HOME/.codex}/skills/rolecraft" "$HOME/.agents/skills/rolecraft" "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/rolecraft"; do
  if [[ -L "$path" && "$(readlink "$path")" == "$root/skill" ]]; then
    rm -- "$path"
  fi
done
for name in ja visaly; do
  wrapper="${JA_BIN_DIR:-$HOME/.local/bin}/$name"
  if [[ -L "$wrapper" && "$(readlink "$wrapper")" == "$root/.venv/bin/$name" ]]; then
    rm -- "$wrapper"
  fi
done

# The Mac app, only when it is this copy's app: its config names
# this folder, or it carries Visaly's bundle id. A foreign app that
# happens to share the name is left alone and named.
visaly_app="$HOME/Applications/Visaly.app"
if [[ -d "$visaly_app" ]]; then
  config="$visaly_app/Contents/Resources/visaly-config.json"
  ours=0
  if [[ -f "$config" ]] && grep -Fq "\"$root\"" "$config"; then ours=1; fi
  if [[ -f "$visaly_app/Contents/Info.plist" ]] && grep -q 'local.visaly.app' "$visaly_app/Contents/Info.plist"; then ours=1; fi
  if [[ "$ours" == 1 ]]; then
    rm -rf -- "$visaly_app"
    printf 'Removed %s.\n' "$visaly_app"
  else
    printf 'Left %s alone: it does not look like this copy of Visaly.\n' "$visaly_app" >&2
  fi
fi

venv="$root/.venv"
if [[ -d "$venv" && ! -L "$venv" && -f "$venv/.rolecraft-managed" ]]; then
  rm -rf -- "$venv"
fi
printf 'Visaly is removed. Your candidate data in job-apply-data was kept.\n'
