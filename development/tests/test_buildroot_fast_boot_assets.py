#!/usr/bin/env python3
"""Static checks for Buildroot fast boot M1 assets."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BR = ROOT / "development" / "build" / "buildroot"
EXTERNAL = BR / "hidloom-external"
BOARD = EXTERNAL / "board" / "hidloom"
OVERLAY = BOARD / "rootfs_overlay"
M2_OVERLAY = BOARD / "rootfs_overlay_m2"
M4_OVERLAY = BOARD / "rootfs_overlay_m4"
M6_OVERLAY = BOARD / "rootfs_overlay_m6"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def assert_executable(path: Path) -> None:
    assert path.exists(), path
    assert os.access(path, os.X_OK), f"{path.relative_to(ROOT)} should be executable"


def assert_m6_post_build_normalizes_getty(post_build: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="hidloom-m6-post-build-") as directory:
        temporary = Path(directory)
        target = temporary / "target"
        native = temporary / "native"
        (target / "etc/sudoers.d").mkdir(parents=True)
        native.mkdir()
        (target / "etc/sudoers.d/pi").write_text("%wheel ALL=(ALL:ALL) ALL\n", encoding="utf-8")
        inittab = target / "etc/inittab"
        inittab.write_text(
            "# /etc/inittab\n"
            "#ttyS0::respawn:/sbin/getty -L ttyS0 115200 vt100 # GENERIC_SERIAL\n"
            "console::respawn:/sbin/getty -L console 0 vt100 # stale console\n"
            "tty1::respawn:/sbin/getty -L tty1 0 vt100 # stale HDMI\n",
            encoding="utf-8",
        )
        for binary in ("hidloom-hidd", "hidloom-logicd-core", "hidloom-outputd", "hidloom-uidd"):
            path = native / binary
            path.write_text("#!/bin/sh\n", encoding="utf-8")
            path.chmod(0o755)
        environment = os.environ.copy()
        environment["HIDLOOM_M6_NATIVE_DIR"] = str(native)
        for _iteration in range(2):
            subprocess.run([str(post_build), str(target)], check=True, env=environment)
            active = [
                line
                for line in inittab.read_text(encoding="utf-8").splitlines()
                if line and not line.startswith("#") and "/sbin/getty " in line
            ]
            assert active == [
                "tty1::respawn:/sbin/getty -L tty1 0 vt100 # HIDloom M6 HDMI console"
            ]
        environment["HIDLOOM_M6_USB_PROFILE"] = "public_formal"
        subprocess.run([str(post_build), str(target)], check=True, env=environment)
        sys.path.insert(0, str(ROOT / "development" / "tools"))
        from buildroot_m6_identity import verify as verify_identity
        verify_identity(ROOT, target, "public_formal")
        gadget = target / "usr/bin/hidloom-hid-gadget-m4"
        gadget.write_text(gadget.read_text().replace("0x484c", "0x0105"))
        try:
            verify_identity(ROOT, target, "public_formal")
        except ValueError as exc:
            assert "gadget identity differs" in str(exc)
        else:
            raise AssertionError("M6 formal identity drift was accepted")
        subprocess.run([str(post_build), str(target)], check=True, env=environment)
        seed = target / "mnt/p3/vial.json"
        payload = json.loads(seed.read_text())
        payload["uid"] += 1
        seed.write_text(json.dumps(payload))
        try:
            verify_identity(ROOT, target, "public_formal")
        except ValueError as exc:
            assert "Vial identity mismatch" in str(exc)
        else:
            raise AssertionError("M6 Vial UID drift was accepted")
        environment["HIDLOOM_M6_USB_PROFILE"] = "development_compatibility"
        subprocess.run([str(post_build), str(target)], check=True, env=environment)
        verify_identity(ROOT, target, "development_compatibility")
        assert json.loads((target / "mnt/p3/config.json").read_text())["device"]["vendor_id"] == "0x1d6b"
        from test_public_usb_identity import copy_fixture
        from buildroot_m6_identity import plan_for
        candidate_root = temporary / "candidate"
        copy_fixture(candidate_root)
        candidate_path = candidate_root / "config/policies/public-usb-identity.json"
        candidate = json.loads(candidate_path.read_text())
        candidate["assignment"].update(status="candidate-unassigned", allocation_evidence=None)
        candidate["profiles"]["public_formal"].update(status="blocked-until-pid-codes-merge", public_release_allowed=False)
        candidate_path.write_text(json.dumps(candidate))
        try:
            plan_for(candidate_root, "public_formal")
        except ValueError as exc:
            assert "activation blocked" in str(exc)
        else:
            raise AssertionError("M6 unassigned identity was accepted")
        modules = ("delegate_protocol", "input_session", "keymap_coordinator", "runtime_json")
        staged_root = target / "usr/share/hidloom"
        for module in modules:
            relative = Path("src/daemon/logicd") / (module + ".py")
            assert (staged_root / relative).read_bytes() == (ROOT / relative).read_bytes()
        environment["PYTHONPATH"] = os.pathsep.join(
            str(staged_root / path) for path in ("src/daemon", "src", ".")
        )
        assert (staged_root / "daemon").samefile(staged_root / "src/daemon")
        assert (staged_root / "config/default").samefile(staged_root / "config/defaults")
        assert not (staged_root / "config/drivers").exists()
        assert not (staged_root / "config/systemd").exists()
        environment["PYTHONNOUSERSITE"] = "1"
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        subprocess.run([sys.executable, "-c", "; ".join(f"import logicd.{module}" for module in modules)],
                       cwd=temporary, env=environment, check=True)


def assert_m6_embedded_partition_hash_guard() -> None:
    verifier_path = ROOT / "development" / "tools" / "buildroot_m6_verify.py"
    spec = importlib.util.spec_from_file_location("buildroot_m6_verify", verifier_path)
    assert spec is not None and spec.loader is not None
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    payload = b"hidloom-rootfs-payload"
    image = bytearray(4 * 512)
    image[510:512] = b"\x55\xaa"
    entry_offset = 446 + 16
    image[entry_offset + 8 : entry_offset + 12] = (2).to_bytes(4, "little")
    image[entry_offset + 12 : entry_offset + 16] = (1).to_bytes(4, "little")
    image[2 * 512 : 2 * 512 + len(payload)] = payload
    with tempfile.TemporaryDirectory(prefix="hidloom-m6-mbr-") as directory:
        path = Path(directory) / "sdcard.img"
        path.write_bytes(image)
        assert verifier.embedded_partition_sha256(path, 1, len(payload)) == hashlib.sha256(
            payload
        ).hexdigest()
        image[2 * 512] ^= 0xFF
        path.write_bytes(image)
        assert verifier.embedded_partition_sha256(path, 1, len(payload)) != hashlib.sha256(
            payload
        ).hexdigest()


def main() -> None:
    assert_m6_embedded_partition_hash_guard()
    assert (BR / "README.md").exists()
    assert "name: HIDLOOM" in read(EXTERNAL / "external.desc")
    assert "package/hidloom-matrixd/Config.in" in read(EXTERNAL / "Config.in")
    assert "package/hidloom-m3-router/Config.in" in read(EXTERNAL / "Config.in")
    assert "package/python-luma-core/Config.in" in read(EXTERNAL / "Config.in")
    assert "package/python-luma-oled/Config.in" in read(EXTERNAL / "Config.in")
    assert "package/*/*.mk" in read(EXTERNAL / "external.mk")

    for milestone_defconfig in sorted((EXTERNAL / "configs").glob("hidloom_m*_defconfig")):
        for relative in re.findall(
            r"\$\(BR2_EXTERNAL_HIDLOOM_PATH\)/([^\" ]+)", read(milestone_defconfig)
        ):
            assert (EXTERNAL / relative).exists(), f"dangling reference in {milestone_defconfig}: {relative}"

    defconfig = read(EXTERNAL / "configs" / "hidloom_m1_defconfig")
    assert "BR2_ROOTFS_OVERLAY=\"$(BR2_EXTERNAL_HIDLOOM_PATH)/board/hidloom/rootfs_overlay\"" in defconfig
    assert "BR2_LINUX_KERNEL_CONFIG_FRAGMENT_FILES=\"$(BR2_EXTERNAL_HIDLOOM_PATH)/board/hidloom/linux-m1-usb-gadget.fragment\"" in defconfig
    assert "BR2_PACKAGE_RPI_FIRMWARE_CONFIG_FILE=\"$(BR2_EXTERNAL_HIDLOOM_PATH)/board/hidloom/config_zero2w_m1.txt\"" in defconfig
    assert "BR2_PACKAGE_RPI_FIRMWARE_CMDLINE_FILE=\"$(BR2_EXTERNAL_HIDLOOM_PATH)/board/hidloom/cmdline_m1.txt\"" in defconfig

    m2_defconfig = read(EXTERNAL / "configs" / "hidloom_m2_defconfig")
    assert "rootfs_overlay_m2" in m2_defconfig
    assert "hidloom_m1_defconfig" not in m2_defconfig

    kernel_fragment = read(BOARD / "linux-m1-usb-gadget.fragment")
    assert "CONFIG_USB_DWC2_PERIPHERAL=y" in kernel_fragment
    assert "CONFIG_USB_CONFIGFS_HID=y" in kernel_fragment
    assert "CONFIG_USB_F_HID=y" in kernel_fragment

    firmware_config = read(BOARD / "config_zero2w_m1.txt")
    assert "dtoverlay=dwc2,dr_mode=peripheral" in firmware_config
    assert "enable_uart=1" in firmware_config

    cmdline = read(BOARD / "cmdline_m1.txt")
    assert "modules-load=dwc2,libcomposite" in cmdline

    init_script = OVERLAY / "etc" / "init.d" / "S20hidloom-hid-gadget"
    gadget_script = OVERLAY / "usr" / "bin" / "hidloom-hid-gadget-m1"
    tap_script = OVERLAY / "usr" / "bin" / "hidloom-hid-key-tap-m1"
    for path in [init_script, gadget_script, tap_script]:
        assert_executable(path)
        assert read(path).startswith("#!/bin/sh"), path

    init_text = read(init_script)
    assert "/usr/bin/hidloom-hid-gadget-m1 start" in init_text
    assert "hidloom-hid-key-tap-m1" not in init_text, "M1 boot must not send keys automatically"

    gadget_text = read(gadget_script)
    assert "Minimal Buildroot M1 USB HID keyboard gadget" in gadget_text
    assert "functions/hid.usb0" in gadget_text
    assert "printf '1\\n' > protocol" in gadget_text
    assert "printf '1\\n' > subclass" in gadget_text
    assert "printf '8\\n' > report_length" in gadget_text
    assert "hidg_ready" in gadget_text
    assert "m1_udc_bound" in gadget_text
    assert "hid.usb1" not in gadget_text, "M1 must not add Raw HID / Vial"
    assert "logicd" not in gadget_text
    assert "python" not in gadget_text

    tap_text = read(tap_script)
    assert "Manual M2 smoke helper" in tap_text
    assert "printf '\\000\\000\\000\\000\\000\\000\\000\\000'" in tap_text
    assert "sleep \"$HOLD_SEC\"" in tap_text

    m2_init = M2_OVERLAY / "etc" / "init.d" / "S30hidloom-hid-one-shot"
    m2_gadget_init = M2_OVERLAY / "etc" / "init.d" / "S20hidloom-hid-gadget"
    m2_one_shot = M2_OVERLAY / "usr" / "bin" / "hidloom-hid-one-shot-m2"
    for path in [m2_init, m2_gadget_init, m2_one_shot]:
        assert_executable(path)
        assert read(path).startswith("#!/bin/sh"), path

    assert "CQA02303v5 M2 One-shot Keyboard" in read(m2_gadget_init)
    m2_one_shot_text = read(m2_one_shot)
    assert 'DELAY_SEC="${HIDLOOM_M2_DELAY_SEC:-10}"' in m2_one_shot_text
    assert 'marker "m2_wait_start"' in m2_one_shot_text
    assert 'marker "m2_tap_start"' in m2_one_shot_text
    assert 'marker "m2_tap_done"' in m2_one_shot_text
    assert '/usr/bin/hidloom-hid-key-tap-m1 "$DEVICE" 04 0.08' in m2_one_shot_text
    assert "hidloom-hid-one-shot-m2" not in init_text, "M1 must not run the M2 one-shot helper"

    m3_defconfig = read(EXTERNAL / "configs" / "hidloom_m3_defconfig")
    assert "BR2_PACKAGE_HIDLOOM_MATRIXD=y" in m3_defconfig
    assert "BR2_PACKAGE_HIDLOOM_M3_ROUTER=y" in m3_defconfig
    assert "rootfs_overlay_m3" in m3_defconfig
    assert "linux-m3-matrix.fragment" in m3_defconfig
    assert "CONFIG_RASPBERRYPI_GPIOMEM=y" in read(BOARD / "linux-m3-matrix.fragment")
    m3_router = read(EXTERNAL / "package" / "hidloom-m3-router" / "src" / "hidloom-m3-router.c")
    matrixd_package = read(EXTERNAL / "package" / "hidloom-matrixd" / "hidloom-matrixd.mk")
    site = re.search(r"^HIDLOOM_MATRIXD_SITE = (.+)$", matrixd_package, re.MULTILINE)
    assert site is not None
    source = Path(site[1].replace("$(BR2_EXTERNAL_HIDLOOM_PATH)", str(EXTERNAL)))
    assert source.samefile(ROOT / "src/daemon/matrixd")
    m3_router_package = read(EXTERNAL / "package" / "hidloom-m3-router" / "hidloom-m3-router.mk")
    for package in (matrixd_package, m3_router_package):
        assert "_LICENSE = GPL-3.0-or-later" in package
        assert "_LICENSE_FILES = COPYING" in package
    assert (ROOT / "src" / "daemon" / "matrixd" / "COPYING").read_bytes() == (ROOT / "LICENSE").read_bytes()
    assert (
        EXTERNAL / "package" / "hidloom-m3-router" / "src" / "COPYING"
    ).read_bytes() == (ROOT / "LICENSE").read_bytes()
    license_sha256 = "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986"
    assert license_sha256 in read(EXTERNAL / "package" / "hidloom-matrixd" / "hidloom-matrixd.hash")
    assert license_sha256 in read(
        EXTERNAL / "package" / "hidloom-m3-router" / "hidloom-m3-router.hash"
    )
    assert 'marker("m3_router_ready")' in m3_router
    assert 'marker("m3_physical_press")' in m3_router
    assert 'report(hid, 0x04)' in m3_router
    assert "rootfs_overlay_m2" not in m3_defconfig

    m4_gadget = M4_OVERLAY / "usr" / "bin" / "hidloom-hid-gadget-m4"
    m4_init = M4_OVERLAY / "etc" / "init.d" / "S20hidloom-hid-gadget"
    for path in [m4_gadget, m4_init]:
        assert_executable(path)
        assert read(path).startswith("#!/bin/sh"), path
    m4_gadget_text = read(m4_gadget)
    assert "printf '9\\n' > report_length" in m4_gadget_text
    assert "\\x85\\x01" in m4_gadget_text
    assert "functions/hid.usb1" in m4_gadget_text
    assert "printf '32\\n' > report_length" in m4_gadget_text
    assert "functions/hid.usb2" in m4_gadget_text
    assert "printf '8\\n' > report_length" in m4_gadget_text
    assert "ln -s functions/hid.usb2 configs/c.1/" in m4_gadget_text
    assert "printf 'vial:f64c2b3c\\n' > strings/0x409/serialnumber" in m4_gadget_text
    assert "m4-native-split" not in m4_gadget_text
    hidd_source = read(ROOT / "src" / "native" / "hidloom_hidd" / "src" / "main.rs")
    assert 'env_u32("USBD_KEYBOARD_STARTUP_RELEASE", 1, 0, 1)' in hidd_source
    assert '"USBD_KEYBOARD_STARTUP_RELEASE_RETRY_SEC"' in hidd_source
    assert "hidd_startup_keyboard_release" in hidd_source
    assert "send_startup_keyboard_releases(&cfg, &mut endpoints, &mut counters);" in hidd_source
    assert 'b"USBD_KEYBOARD_STARTUP_RELEASE" not in hidd_binary' in read(
        ROOT / "development" / "tools" / "buildroot_m6_verify.py"
    )
    assert "smoke_hidd_startup_release(qemu, target, temporary)" in read(
        ROOT / "development" / "tools" / "buildroot_m6_runtime_smoke.py"
    )

    m6_defconfig = read(EXTERNAL / "configs" / "hidloom_m6_defconfig")
    assert "rootfs_overlay_m6" in m6_defconfig
    assert "post-build-m6.sh" in m6_defconfig
    assert "users_m6.txt" in m6_defconfig
    assert "BR2_PACKAGE_PYTHON3_XZ=y" in m6_defconfig
    assert "BR2_PACKAGE_SUDO=y" in m6_defconfig
    assert "BR2_PACKAGE_PYTHON_LUMA_OLED=y" in m6_defconfig
    assert "BR2_PACKAGE_HIDLOOM_M3_ROUTER" not in m6_defconfig
    m6_firmware_config = read(BOARD / "config_zero2w_m6.txt")
    assert "dtparam=i2c_arm=on" in m6_firmware_config
    assert "dtparam=i2c_arm=on" not in firmware_config
    assert "config_zero2w_m6.txt" in m6_defconfig
    assert "cmdline_m6.txt" in m6_defconfig
    assert "linux-m6-fastboot.fragment" in m6_defconfig
    assert "$5$hidloomm6$E544iRmfDdnA5yk7y2r97myRckfbFeUmbai8M3Mx.K." in read(
        BOARD / "users_m6.txt"
    )

    m6_cmdline = read(BOARD / "cmdline_m6.txt")
    assert "console=tty1" in m6_cmdline
    assert "console=ttyAMA" not in m6_cmdline
    assert "root=/dev/mmcblk0p2" in m6_cmdline
    assert "rootfstype=ext4" in m6_cmdline
    assert "logo.nologo" in m6_cmdline
    assert "quiet" in m6_cmdline
    assert "modules-load=dwc2,libcomposite" in m6_cmdline
    for setting in [
        "boot_delay=0",
        "disable_splash=1",
        "enable_uart=0",
        "hdmi_force_hotplug=1",
        "hdmi_ignore_edid=0xa5000080",
        "hdmi_group=2",
        "hdmi_mode=82",
        "framebuffer_width=1920",
        "framebuffer_height=1080",
    ]:
        assert setting in m6_firmware_config
    m6_kernel_fragment = read(BOARD / "linux-m6-fastboot.fragment")
    for disabled in [
        "CONFIG_BLK_DEV_INITRD",
        "CONFIG_USB_STORAGE",
        "CONFIG_LOGO",
        "CONFIG_SERIAL_8250_CONSOLE",
        "CONFIG_SERIAL_AMBA_PL011_CONSOLE",
    ]:
        assert f"# {disabled} is not set" in m6_kernel_fragment

    m6_services = {
        "S19viald": "VIALD_LAYER_COUNT=3",
        "S21hidloom-hidd": "HIDD_RAW_HID_BRIDGE_ENABLED=1",
        "S22hidloom-outputd": "OUTPUTD_TARGET=usb",
        "S23hidloom-uidd": "UIDD_UINPUT_PATH=/dev/uinput",
        "S25hidloom-logicd-core": "LOGICD_CORE_OUTPUT_ENABLED=1",
        "S26logicd-companion": "LOGICD_NATIVE_OUTPUTD_CTRL=1",
        "S27hidloom-i2c-modules": "modprobe i2c-dev",
        "S31i2cd": "-m i2cd.i2cd",
        "S32ledd": "-m ledd.ledd",
    }
    for name, marker in m6_services.items():
        service = M6_OVERLAY / "etc" / "init.d" / name
        assert_executable(service)
        assert marker in read(service)
        if "PYTHONPATH=" in read(service):
            assert "PYTHONPATH=/usr/share/hidloom/src/daemon:/usr/share/hidloom/src:/usr/share/hidloom " in read(service)
    sudoers = M6_OVERLAY / "etc" / "sudoers.d" / "pi"
    assert "%wheel ALL=(ALL:ALL) ALL" in read(sudoers)
    m6_verify_text = read(ROOT / "development" / "tools" / "buildroot_m6_verify.py")
    assert 'filesystem_file(debugfs, rootfs, "/etc/passwd")' in m6_verify_text
    assert 'filesystem_file(debugfs, rootfs, "/etc/shadow")' in m6_verify_text
    assert 'filesystem_file(debugfs, rootfs, "/etc/group")' in m6_verify_text
    assert 'filesystem_file(debugfs, rootfs, "/etc/inittab")' in m6_verify_text
    assert 'filesystem_bytes(debugfs, rootfs, "/usr/bin/hidloom-hidd")' in m6_verify_text
    assert 'filesystem_bytes(debugfs, rootfs, "/usr/bin/hidloom-hid-gadget-m4")' in m6_verify_text
    assert "embedded_partition_sha256(image, 1, rootfs.stat().st_size)" in m6_verify_text
    assert '"rootfs_partition_embedded": True' in m6_verify_text
    assert '"console_getty": "tty1-single"' in m6_verify_text
    assert 'BR2_TARGET_GENERIC_GETTY_PORT="tty1"' in read(
        EXTERNAL / "configs" / "hidloom_m6_defconfig"
    )

    post_build = BOARD / "post-build-m6.sh"
    m6_build = ROOT / "development" / "tools" / "buildroot_m6_build.sh"
    m6_verify = ROOT / "development" / "tools" / "buildroot_m6_verify.py"
    m6_import_smoke = ROOT / "development" / "tools" / "buildroot_m6_import_smoke.py"
    m6_runtime_smoke = ROOT / "development" / "tools" / "buildroot_m6_runtime_smoke.py"
    for path in [post_build, m6_build, m6_verify, m6_import_smoke, m6_runtime_smoke]:
        assert_executable(path)
    post_build_text = read(post_build)
    for binary in ["hidloom-hidd", "hidloom-logicd-core", "hidloom-outputd", "hidloom-uidd"]:
        assert binary in post_build_text
    assert "src/daemon/http" not in post_build_text
    assert "src/daemon/btd" not in post_build_text
    assert 'chmod 0440 "$TARGET_DIR/etc/sudoers.d/pi"' in post_build_text
    assert "HIDloom M6 HDMI console" in post_build_text
    assert "'/^[^#].*\\/sbin\\/getty /d'" in post_build_text
    assert_m6_post_build_normalizes_getty(post_build)
    assert '"$ROOT/src/daemon/shared/hidloom_paths.py"' in post_build_text
    assert '"$ROOT/src/daemon/oled_text.py"' in post_build_text
    assert "logicd viald i2cd ledd usbd" in post_build_text
    assert 'rm -f "$TARGET_DIR/etc/init.d/S25hidloom-m3-router"' in post_build_text
    native_build = read(ROOT / "development" / "tools" / "buildroot_m4_native_build.sh")
    assert "hidloom_uidd" in native_build
    assert "cargo build --locked" in native_build
    assert "HIDLOOM_M6_CARGO_TARGET_DIR" in native_build
    assert 'export CARGO_TARGET_DIR' in native_build
    assert '"$CARGO_TARGET_DIR/$TARGET/release/hidloom-hidd"' in native_build
    rehearsal = read(ROOT / "development" / "tools" / "public_build_rehearsal.sh")
    assert 'BUILDROOT_WORK_DIR=$(dirname -- "$BUILDROOT_OUTPUT")' in rehearsal
    assert 'HIDLOOM_M6_NATIVE_DIR="$M6_NATIVE_DIR"' in rehearsal
    assert 'HIDLOOM_BUILD_HOSTBIN="$BUILD_HOSTBIN"' in rehearsal
    assert "--profile ID" in rehearsal
    assert 'PROFILE=${HIDLOOM_DEVICE_PROFILE:-keyboard-ver1}' in rehearsal
    assert '--profile "$PROFILE"' in rehearsal
    m6_build_text = read(m6_build)
    assert "buildroot_m6_verify.py" in m6_build_text
    assert "buildroot_legal_info.py" in m6_build_text
    assert '--buildroot "$BUILDROOT"' in m6_build_text
    assert "repair_python_target_cache" in m6_build_text
    for package in ["python3", "python-cbor2", "python-pillow", "python-rpi-ws281x", "python-smbus2", "python-luma-core", "python-luma-oled"]:
        assert f"{package}-reinstall" in m6_build_text
    assert "summarize_buildroot_legal_info.py" in read(ROOT / "development" / "tools" / "buildroot_legal_info.py")
    assert "buildroot_m6_import_smoke.py" in m6_build_text
    assert "buildroot_m6_runtime_smoke.py" in m6_build_text
    assert "--legal-info" in m6_build_text
    assert "EXPECTED_RELEASE_SHA256" in read(m6_verify)
    assert 'target / "usr/share/hidloom/config/defaults/oled-layout.json"' in read(m6_verify)
    assert 'target / "usr/share/hidloom/src/daemon/oled_text.py"' in read(m6_verify)
    assert 'target / "usr/share/hidloom/src/daemon/i2cd/connectivity_icon_bitmaps.txt"' in read(m6_verify)
    assert 'target / "usr/share/hidloom/src/daemon/i2cd/oled_customization.py"' in read(m6_verify)
    assert "microsd-uart-off-hdmi-1080p" in read(m6_verify)
    assert "vial_serial_magic" in read(m6_verify)
    assert "src/daemon/shared/hidloom_paths.py" in read(m6_verify)
    vial_host_smoke = read(ROOT / "development" / "tests" / "test_vial_raw_hid_host.py")
    assert 'VIAL_SERIAL_MAGIC = "vial:f64c2b3c"' in vial_host_smoke
    assert "raw HID interface MI_01 has no Vial serial magic" in vial_host_smoke
    import_smoke_text = read(m6_import_smoke)
    assert 'environment["PYTHONNOUSERSITE"] = "1"' in import_smoke_text
    assert 'environment.pop("PYTHONHOME", None)' in import_smoke_text
    for module in ["daemon.shared.hidloom_paths", "luma.core", "luma.oled", "viald.viald", "logicd.logicd", "logicd.config_runtime", "usbd.hid_report_broker", "i2cd.i2cd", "ledd.ledd"]:
        assert f'"{module}"' in import_smoke_text
    runtime_smoke_text = read(m6_runtime_smoke)
    assert "KC_RO" in runtime_smoke_text
    assert "KC_A" in runtime_smoke_text
    assert "USB/uinput console login route round trip" in runtime_smoke_text
    assert "logicd companion remained active" in runtime_smoke_text

    luma_core = read(EXTERNAL / "package" / "python-luma-core" / "python-luma-core.mk")
    luma_oled = read(EXTERNAL / "package" / "python-luma-oled" / "python-luma-oled.mk")
    assert "PYTHON_LUMA_CORE_VERSION = 2.5.3" in luma_core
    assert "PYTHON_LUMA_OLED_VERSION = 3.15.0" in luma_oled
    assert "PYTHON_LUMA_CORE_LICENSE = MIT" in luma_core
    assert "PYTHON_LUMA_OLED_LICENSE = MIT" in luma_oled
    assert "select BR2_PACKAGE_PYTHON_LUMA_CORE" in read(
        EXTERNAL / "package" / "python-luma-oled" / "Config.in"
    )

    plan = read(ROOT / "docs" / "ops" / "buildroot-fast-boot-experiment.md")
    assert "hidloom_m1_defconfig" in plan
    assert "development/build/buildroot/hidloom-external" in plan
    assert "hidloom-hid-gadget-m1" in plan
    assert "hidloom-hid-key-tap-m1" in plan

    build_readme = read(ROOT / "development" / "build" / "README.md")
    assert "[`buildroot/`](buildroot/README.md)" in build_readme

    print("ok: Buildroot fast boot M1 assets are coherent")


if __name__ == "__main__":
    main()
