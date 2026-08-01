#!/usr/bin/env bash
#
# One-time toolchain setup: refresh the arduino-cli indexes, install the Zephyr
# core for the UNO Q, and install the two libraries the sketch needs.
#
# Run this once per machine (and again after `arduino-cli` upgrades):
#     ./scripts/setup.sh

# shellcheck source=./common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

require_cli

log "arduino-cli version: $(arduino-cli version)"

log "Updating core index"
arduino-cli core update-index

log "Updating library index"
arduino-cli lib update-index

log "Installing core: $PLATFORM"
# The Zephyr core is a large download (toolchain + SDK); first run takes a while.
arduino-cli core install "$PLATFORM"

log "Installing libraries"
arduino-cli lib install "Arduino_LED_Matrix"
arduino-cli lib install "Arduino_RouterBridge"

log "Installed cores:"
arduino-cli core list

log "Installed libraries:"
arduino-cli lib list | grep -Ei 'Arduino_LED_Matrix|Arduino_RouterBridge' || \
  warn "Neither library showed up in 'arduino-cli lib list' -- check the output above for install errors."

log "Setup complete. Next: ./scripts/build.sh"
