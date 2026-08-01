#!/usr/bin/env bash
#
# Copy the Linux-side files (python/ and Assets/) to the board over SSH.
#
#     BOARD_IP=192.168.1.42 ./scripts/sync.sh
#
# Only the MPU-side files are copied -- the sketch gets to the MCU over USB via
# scripts/upload.sh, not over the network.

# shellcheck source=./common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

require_board_ip

TARGET="$BOARD_USER@$BOARD_IP"

log "Syncing to $TARGET:$BOARD_DIR"

ssh "$TARGET" "mkdir -p '$BOARD_DIR'"

if command -v rsync >/dev/null 2>&1; then
  rsync -az --delete \
    --exclude '__pycache__' \
    --exclude '*.pyc' \
    "$PROJECT_DIR/python" "$PROJECT_DIR/Assets" "$PROJECT_DIR/app.yaml" \
    "$TARGET:$BOARD_DIR/"
else
  # rsync is not always present on a stock image; scp is good enough.
  warn "rsync not found, falling back to scp (no --delete)"
  scp -r "$PROJECT_DIR/python" "$PROJECT_DIR/Assets" "$PROJECT_DIR/app.yaml" \
    "$TARGET:$BOARD_DIR/"
fi

log "Sync complete."
