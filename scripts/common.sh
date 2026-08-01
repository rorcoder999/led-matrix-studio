#!/usr/bin/env bash
# Shared configuration for the arduino-cli dev workflow.
# Sourced by every other script in this directory -- not meant to be run.
#
# Override any of these per-shell:
#     export BOARD_IP=192.168.1.42
# or persistently by creating scripts/config.env (git-ignored):
#     BOARD_IP=192.168.1.42
#     BOARD_USER=arduino

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
PROJECT_NAME="$(basename "$PROJECT_DIR")"

# Optional local overrides, never committed.
if [[ -f "$SCRIPT_DIR/config.env" ]]; then
  # shellcheck disable=SC1091
  source "$SCRIPT_DIR/config.env"
fi

FQBN="${FQBN:-arduino:zephyr:unoq}"
PLATFORM="${PLATFORM:-arduino:zephyr}"

BOARD_USER="${BOARD_USER:-arduino}"
BOARD_IP="${BOARD_IP:-}"
# Where the project lives ON THE BOARD for the fast SSH iteration loop.
BOARD_DIR="${BOARD_DIR:-/home/$BOARD_USER/$PROJECT_NAME}"
APP_PORT="${APP_PORT:-7000}"

# ---------------------------------------------------------------------------

log()  { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m==>\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m==>\033[0m %s\n' "$*" >&2; exit 1; }

require_cli() {
  command -v arduino-cli >/dev/null 2>&1 || die \
"arduino-cli not found on PATH.
Install it from https://arduino.github.io/arduino-cli/latest/installation/
then re-run scripts/setup.sh."
}

require_board_ip() {
  [[ -n "$BOARD_IP" ]] || die \
"BOARD_IP is not set. Either:
    export BOARD_IP=<the board's IP>
or put it in scripts/config.env:
    echo 'BOARD_IP=192.168.1.42' > $SCRIPT_DIR/config.env"
}
