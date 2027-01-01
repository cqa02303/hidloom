#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd "$SCRIPT_DIR/../../.." && pwd)
BIN_DIR=${BIN_DIR:-"$REPO_ROOT/development/artifacts/bin"}
MAKE=${MAKE:-make}

python3 "$REPO_ROOT/development/tools/generated_binary_hygiene.py" \
    --root "$REPO_ROOT" --extra-bin-dir "$BIN_DIR" --clean
"$MAKE" -C "$SCRIPT_DIR" clean all install BIN_DIR="$BIN_DIR"

printf 'installed: %s/hidloom-usb-gadget-fast\n' "$BIN_DIR"
