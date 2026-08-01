#!/usr/bin/env bash
#
# Upload the compiled sketch to the board over USB.
#
#     ./scripts/upload.sh                  # auto-detect the serial port
#     ./scripts/upload.sh /dev/ttyACM0     # or name it explicitly
#     ./scripts/upload.sh COM7             # (Windows)
#
# The port can also come from the environment:  export PORT=/dev/ttyACM0

# shellcheck source=./common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

require_cli

PORT="${1:-${PORT:-}}"

if [[ -z "$PORT" ]]; then
  log "No port given, auto-detecting a board matching '$FQBN'"
  # `board list` prints a table; pull the Port column of the row whose FQBN
  # matches the UNO Q.
  PORT="$(arduino-cli board list | awk -v fqbn="$FQBN" '$0 ~ fqbn {print $1; exit}')"
fi

if [[ -z "$PORT" ]]; then
  warn "Could not auto-detect the board. Connected boards:"
  arduino-cli board list >&2
  die "Pass the port explicitly:  ./scripts/upload.sh /dev/ttyACM0"
fi

log "Uploading to $PORT"

arduino-cli upload \
  --profile default \
  -p "$PORT" \
  "$PROJECT_DIR/sketch"

log "Upload complete."
log "Watch MCU output with:  arduino-cli monitor -p $PORT"
log "Next: ./scripts/run_python.sh"
