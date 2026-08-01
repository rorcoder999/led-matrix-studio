#!/usr/bin/env bash
#
# Run the Linux-side app directly on the board over SSH.
#
# This is the fast iteration loop: it completely bypasses App Lab's Docker
# container orchestration, so tracebacks land in your terminal immediately
# instead of disappearing into an opaque container log. Ctrl-C stops it.
#
#     BOARD_IP=192.168.1.42 ./scripts/run_python.sh
#     ./scripts/run_python.sh --no-sync     # skip the file copy, just run
#
# Requires the sketch to already be on the MCU (./scripts/upload.sh).

# shellcheck source=./common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

require_board_ip

DO_SYNC=1
if [[ "${1:-}" == "--no-sync" ]]; then
  DO_SYNC=0
fi

if [[ $DO_SYNC -eq 1 ]]; then
  "$SCRIPT_DIR/sync.sh"
fi

TARGET="$BOARD_USER@$BOARD_IP"

log "Starting app on $TARGET (Ctrl-C to stop)"
log "UI will be at:  http://$BOARD_IP:$APP_PORT"

# -t allocates a TTY so Ctrl-C is forwarded to the remote python process and
# it does not get orphaned on the board.
ssh -t "$TARGET" "cd '$BOARD_DIR' && LMS_PORT=$APP_PORT python3 '$BOARD_DIR/python/main.py'"
