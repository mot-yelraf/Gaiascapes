#!/usr/bin/env bash
set -euo pipefail

RUNTIME_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
PYTHON_BIN="$RUNTIME_DIR/.venv/bin/python"

if [[ ! -x "$PYTHON_BIN" ]]; then
  printf 'Gaiascapes virtual environment is missing. Run %s/install.sh again.\n' "$RUNTIME_DIR" >&2
  exit 1
fi

export GAIA_SCAPE_DATA_DIR="$RUNTIME_DIR/data"
export GAIA_SCAPE_HTTP_HOST="${GAIA_SCAPE_HTTP_HOST:-0.0.0.0}"
cd "$RUNTIME_DIR"

supercollider_pid=""
desktop_pid=""
if ! pgrep -f "$RUNTIME_DIR/supercollider/gaia-scape.scd" >/dev/null 2>&1; then
  renderer_command=("$RUNTIME_DIR/scripts/run_supercollider.sh")
  follow_pipewire=""
  if [[ "$(uname -s)" == Linux ]] && command -v wpctl >/dev/null 2>&1 && wpctl status >/dev/null 2>&1; then
    if command -v pw-jack >/dev/null 2>&1; then
      printf 'Starting SuperCollider through PipeWire JACK.\n'
      renderer_command=(pw-jack "${renderer_command[@]}")
      follow_pipewire=yes
    else
      printf 'PipeWire is active but pw-jack is missing. Rerun the installer or install pipewire-jack for synthesized audio.\n' >&2
    fi
  fi
  GAIA_SCAPE_FOLLOW_PIPEWIRE="$follow_pipewire" "${renderer_command[@]}" &
  supercollider_pid=$!
  sleep 2
  if ! kill -0 "$supercollider_pid" >/dev/null 2>&1; then
    wait "$supercollider_pid" || true
    printf 'SuperCollider did not remain running; synthesized audio is unavailable. Capture, history, the web UI, and browser animal recordings remain available.\n' >&2
    supercollider_pid=""
  fi
fi

cleanup() {
  trap - EXIT INT TERM
  if [[ -n "$desktop_pid" ]]; then
    kill -TERM "$desktop_pid" >/dev/null 2>&1 || true
    wait "$desktop_pid" 2>/dev/null || true
    desktop_pid=""
  fi
  if [[ -n "$supercollider_pid" ]]; then
    supercollider_children="$(pgrep -P "$supercollider_pid" 2>/dev/null || true)"
    kill -TERM "$supercollider_pid" >/dev/null 2>&1 || true
    wait "$supercollider_pid" 2>/dev/null || true
    for child_pid in $supercollider_children; do
      kill -TERM "$child_pid" >/dev/null 2>&1 || true
    done
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

"$PYTHON_BIN" -m gaiascapes_host.desktop "$@" &
desktop_pid=$!
wait "$desktop_pid"
desktop_status=$?
desktop_pid=""
exit "$desktop_status"
