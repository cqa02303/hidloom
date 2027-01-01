#!/bin/sh
set -eu

TARGET_DIR=$1
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/../../../../../.." && pwd)
NATIVE_DIR=${HIDLOOM_M6_NATIVE_DIR:-$ROOT/development/artifacts/buildroot-m4-native/bin}
HIDLOOM_DIR=$TARGET_DIR/usr/share/hidloom

for binary in hidloom-hidd hidloom-logicd-core hidloom-outputd hidloom-uidd; do
    test -x "$NATIVE_DIR/$binary" || {
        echo "M6 native binary missing: $NATIVE_DIR/$binary" >&2
        exit 1
    }
    install -D -m 0755 "$NATIVE_DIR/$binary" "$TARGET_DIR/usr/bin/$binary"
done

rm -rf "$HIDLOOM_DIR"
install -d "$HIDLOOM_DIR/src/daemon/shared" "$HIDLOOM_DIR/config"
for module in logicd viald i2cd ledd usbd; do
    cp -a "$ROOT/src/daemon/$module" "$HIDLOOM_DIR/src/daemon/"
done
install -m 0644 "$ROOT/src/daemon/oled_text.py" "$HIDLOOM_DIR/src/daemon/oled_text.py"
# Keep the appliance free of host drivers and systemd templates.
for tree in boards defaults device-profiles policies profiles; do
    cp -a "$ROOT/config/$tree" "$HIDLOOM_DIR/config/"
done
# The target is recreated above. Retain paths used by existing M6 local scripts.
ln -s src/daemon "$HIDLOOM_DIR/daemon"
ln -s defaults "$HIDLOOM_DIR/config/default"
install -m 0644 "$ROOT/src/daemon/shared/hidloom_paths.py" "$HIDLOOM_DIR/src/daemon/shared/hidloom_paths.py"
install -m 0644 "$ROOT/src/daemon/shared/vialrgb_effects.py" "$HIDLOOM_DIR/src/daemon/shared/vialrgb_effects.py"
find "$HIDLOOM_DIR" -type d -name __pycache__ -prune -exec rm -rf {} +
find "$HIDLOOM_DIR" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete
chmod 0440 "$TARGET_DIR/etc/sudoers.d/pi"
rm -f "$TARGET_DIR/etc/init.d/S25hidloom-m3-router"

if [ -f "$TARGET_DIR/etc/inittab" ]; then
    sed -i '/^[^#].*\/sbin\/getty /d' "$TARGET_DIR/etc/inittab"
    printf '%s\n' \
        'tty1::respawn:/sbin/getty -L tty1 0 vt100 # HIDloom M6 HDMI console' \
        >> "$TARGET_DIR/etc/inittab"
fi

install -d "$TARGET_DIR/mnt/p3"
for name in config keymap vial; do
    install -m 0644 "$ROOT/config/defaults/$name.json" "$TARGET_DIR/mnt/p3/$name.json"
done

python3 "$ROOT/development/tools/buildroot_m6_identity.py" --target "$TARGET_DIR" \
    --profile "${HIDLOOM_M6_USB_PROFILE:-development_compatibility}"
