#!/usr/bin/env bash
# Let launchd start the server with the first request, now and after every login.
#
#   scripts/install.sh                install, or install again after a change
#   scripts/install.sh --uninstall    remove the agent and its copy of the program
#
# The SCUBA_TALK_ settings of this shell go into the agent. SCUBA_TALK_LABEL sets its name, also for --uninstall.
set -euo pipefail
unset PYTHONPATH PYTHONHOME

if [[ $# -gt 0 && "$*" != "--uninstall" ]]; then
  sed -n 's/^#   //p' "$0" >&2  # the two lines at the top
  exit 2
fi

repo="$(cd "$(dirname "$0")/.." && pwd)"
label="${SCUBA_TALK_LABEL:-local.scuba-talk}"
domain="gui/$(id -u)"
plist="$HOME/Library/LaunchAgents/$label.plist"
venv="${XDG_DATA_HOME:-$HOME/.local/share}/scuba-talk/venv-$label"
log="$HOME/Library/Logs/scuba-talk/server.log"

stop_agent() {
  launchctl bootout "$domain/$label" 2>/dev/null || true
  for _ in {1..50}; do launchctl print "$domain/$label" >/dev/null 2>&1 || return 0; sleep 0.2; done
}

if [[ "${1:-}" == "--uninstall" ]]; then
  [[ -e "$plist" ]] && result="Removed" || result="There was no agent"
  stop_agent
  rm -f "$plist"
  rm -rf "$venv"
  echo "$result $label. The model and the log are still there. SECURITY.md says where."
  exit 0
fi

# The agent runs its own copy, so a change in this folder does nothing until you install again.
UV_PROJECT_ENVIRONMENT="$venv" uv sync --project "$repo" --locked --no-dev --no-editable --reinstall-package scuba-talk --quiet

# This loads the model when it is not on this Mac yet, and stops when there is no such voice.
agent="$("$venv/bin/python" -m scuba_talk.launchd "$venv" "$log")"

stop_agent
if ! "$venv/bin/python" -c 'import sys; from scuba_talk import doctor; sys.exit(not doctor.port_is_free())'; then
  [[ ! -e "$plist" ]] || launchctl bootstrap "$domain" "$plist"  # the agent from before goes on
  echo "The port is taken. Stop the program that has it, or set SCUBA_TALK_PORT." >&2
  exit 1
fi
mkdir -p "$(dirname "$plist")" "$(dirname "$log")"
printf '%s\n' "$agent" > "$plist"
launchctl bootstrap "$domain" "$plist"
"$venv/bin/scuba-talk" doctor
