#!/usr/bin/env bash
#
# Compile the MCU sketch using the build profile in sketch/sketch.yaml.
#
#     ./scripts/build.sh           # normal build
#     ./scripts/build.sh -v        # verbose (full compiler command lines)
#
# Any extra arguments are passed straight through to arduino-cli.

# shellcheck source=./common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

require_cli

# Build artifacts go to a local build/ dir (git-ignored) instead of a temp
# path, so you can inspect the .elf/.bin and so rebuilds are incremental.
BUILD_DIR="$PROJECT_DIR/build"
mkdir -p "$BUILD_DIR"

log "Compiling sketch/ with profile 'default' (fqbn $FQBN)"

# --profile makes arduino-cli read fqbn, platform and libraries from
# sketch/sketch.yaml -- do not also pass --fqbn or --libraries, they conflict.
arduino-cli compile \
  --profile default \
  --build-path "$BUILD_DIR" \
  "$@" \
  "$PROJECT_DIR/sketch"

log "Build OK. Artifacts in: $BUILD_DIR"
log "Next: ./scripts/upload.sh"
