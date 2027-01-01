#!/usr/bin/env python3
"""Regression checks for package-first fresh install and release guides."""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]

APT_PACKAGES = [
    "build-essential",
    "cargo",
    "fbterm",
    "fonts-dejavu-mono",
    "fonts-noto-cjk",
    "git",
    "i2c-tools",
    "jq",
    "python3-aiohttp",
    "python3-dbus-next",
    "python3-numpy",
    "python3-opencv",
    "python3-pil",
    "python3-pip",
    "rfkill",
    "rustc",
    "socat",
]


def main() -> None:
    setup_path = ROOT / "development/install/setup_fresh_rpi.sh"
    setup = setup_path.read_text(encoding="utf-8")
    wrapper = (ROOT / "setup_fresh_rpi.sh").read_text(encoding="utf-8")
    guide = (ROOT / "docs/ops/install/FRESH_INSTALL.md").read_text(encoding="utf-8")
    install = (ROOT / "docs/ops/install/INSTALL.md").read_text(encoding="utf-8")
    release = (ROOT / "docs/ops/RELEASE_CHECKLIST.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    touch_guide = (ROOT / "docs/hardware/raspberry-pi-4-touch-panel-package.md").read_text(
        encoding="utf-8"
    )
    zero2w_guide = (
        ROOT / "docs/hardware/raspberry-pi-zero-2-w-keyboard-release.md"
    ).read_text(encoding="utf-8")

    syntax = subprocess.run(
        ["bash", "-n", "development/install/setup_fresh_rpi.sh"],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    assert syntax.returncode == 0, syntax.stderr
    help_command = (
        ["bash", "setup_fresh_rpi.sh", "--help"]
        if os.name == "nt"
        else [str(ROOT / "setup_fresh_rpi.sh"), "--help"]
    )
    help_result = subprocess.run(
        help_command,
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    assert help_result.returncode == 0, help_result.stderr
    assert "--prepare-only" in help_result.stdout
    assert "split Debian" in help_result.stdout

    assert "development/install/setup_fresh_rpi.sh" in wrapper
    assert 'PREPARE_ONLY=0' in setup
    assert '--prepare-only)' in setup
    assert 'if [[ "$PREPARE_ONLY" -eq 0 ]]; then' in setup
    assert "Skipping project build, runtime initialization, and unit installation" in setup
    assert "platform preparation only" in setup
    assert "build split Debian packages on the x86_64 host" in setup
    assert "configure_late_service_policy" in setup
    assert "logicd.service logicd-companion.service" in setup
    assert 'logic_status_units="hidloom-uidd hidloom-outputd hidloom-logicd-core matrixd logicd-companion"' in setup
    assert 'logic_status_units="logicd"' in setup
    assert "i2cd logicd matrixd ledd" not in setup

    for package in APT_PACKAGES:
        assert package in setup, package

    for option in (
        "--no-reboot",
        "--no-bluetooth",
        "--no-matrixd",
        "--no-peripherals",
        "--touch-panel-only",
        "--touch-panel-profile",
        "--board-version",
        "--prototype",
    ):
        assert option in setup, option

    for contract in (
        "dtoverlay=dwc2,dr_mode=peripheral",
        "dtparam=i2c_arm=on",
        "i2c-dev",
        "libcomposite",
        "uinput",
        "NetworkManager available for Wi-Fi recovery",
        "RuntimeWatchdogSec=off",
        "Storage=persistent",
        "HIDLOOM_LATE_BLUETOOTH",
        "BTD_BACKEND=bluez",
        "BTD_GATT_SECURITY=encrypt",
        "LOGICD_OUTPUTS=auto",
    ):
        assert contract in setup, contract

    for phrase in (
        "x86_64 build host",
        "--prepare-only",
        "make core-deb-package",
        "make keyboard-ver1-profile-deb",
        "hidloom-core",
        "hidloom-profile-keyboard-ver1",
        "同じ apt transaction",
        "hidloom-profile keyboard-ver1 --apply --backup --restart",
        "/usr/lib/hidloom",
        "/mnt/p3/device_profile.json",
        "systemctl --failed",
        "/dev/hidg0",
        "/dev/hidg1",
        "/dev/hidg2",
        "/dev/hidg4",
        "input-ready",
        "legacy/recovery",
    ):
        assert phrase in guide, phrase

    assert "sudo ./setup_fresh_rpi.sh --prepare-only" in readme
    assert "hidloom-profile keyboard-ver1 --apply --backup --restart" in readme
    assert "Raspberry Pi OS Touch Panel" in readme
    assert "touch-waveshare-8.8" in readme
    assert "引数なしの checkout bootstrap" in readme
    assert "Raspberry Pi 実機では build" in readme
    assert "cd ~/hidloom/daemon/matrixd" not in readme

    for phrase in (
        "Raspberry Pi OS Keyboard",
        "Buildroot M6 image",
        "hidloom-core_<version>_arm64.deb",
        "hidloom-profile-keyboard-ver1_<version>_arm64.deb",
        "hidloom-profile-touch-waveshare-8.8_<version>_arm64.deb",
        "hidloom-<version>-buildroot-m6.img.zst",
        "SHA256SUMS",
        "同じ apt",
        "hidloom-profile keyboard-ver1 --apply --backup --restart",
        "Option A2: Raspberry Pi OS Touch Panel Package",
        "HIDLOOM_KEEP_DESKTOP=1",
        "--prepare-only --touch-panel-only",
        "hidloom-profile touch-waveshare-8.8 --apply --backup --restart",
        "/usr/lib/hidloom/script/start_touch_panel_browser.sh",
        "/usr/lib/hidloom/tools/touch_kiosk_health_probe.py --require-ready",
        "https://www.waveshare.com/8.8-dsi-touch-a.htm",
        "offline appliance",
        "Wi-Fi、SSH、httpd を含まない",
        "1920x1080",
    ):
        assert phrase in install, phrase

    for phrase in (
        "Raspberry Pi 4 Model B",
        "https://github.com/cqa02303/hidloom/releases",
        "release_channels.selected=stable-public",
        "hidloom-core_<version>_arm64.deb",
        "hidloom-profile-touch-waveshare-8.8_<version>_arm64.deb",
        "sha256sum -c SHA256SUMS",
        "--prepare-only --touch-panel-only",
        "hidloom-profile touch-waveshare-8.8 --apply --backup --restart",
        "/usr/lib/hidloom/script/start_touch_panel_browser.sh",
        "touch_kiosk_health_probe.py --require-ready",
        "https://www.waveshare.com/8.8-dsi-touch-a.htm",
    ):
        assert phrase in touch_guide, phrase

    for phrase in (
        "Raspberry Pi Zero 2 W",
        "https://github.com/cqa02303/hidloom/releases",
        "release_channels.selected=stable-public",
        "hidloom-core_<version>_arm64.deb",
        "hidloom-profile-keyboard-ver1_<version>_arm64.deb",
        "buildroot-m6.img.zst",
        "sha256sum -c SHA256SUMS",
        "sudo ./setup_fresh_rpi.sh --prepare-only",
        "hidloom-profile keyboard-ver1 --apply --backup --restart",
        "Use custom",
        "Wi-Fi、SSH、httpdは非搭載",
        "1920x1080",
        "F11",
        "`pi` / `pi`",
    ):
        assert phrase in zero2w_guide, phrase

    for phrase in (
        "make DEVICE_PROFILE=touch-waveshare-8.8 profile-deb-package",
        "HIDLOOM_KEEP_DESKTOP=1",
        "hidloom-profile touch-waveshare-8.8 --apply --backup --restart",
    ):
        assert phrase in guide, phrase

    for phrase in (
        "python3 development/tests/test_validation_suite.py",
        "development/packaging/release_candidate_check.sh --split-profile keyboard-ver1",
        "hidloom-logicd-core",
        "logicd-companion",
        "/run/hidloom/hidd-status.json",
        "/run/hidloom/logicd-core-status.json",
        "/run/hidloom/outputd-status.json",
        "spid.service` は PAW sensor 搭載前提ではない",
        "optional `/dev/hidg2`",
        "`/dev/hidg4` Windows IME",
        "hidloom-ctrl output auto",
        "make public-export-check",
        "make buildroot-compliance-verify",
        "--require-channel-ready internal-rc",
        "--require-channel-ready stable-public",
    ):
        assert phrase in release, phrase

    stale_patterns = (
        "http/httpd.py",
        "http/static/keyboard.js",
        "logicd/logicd.py",
        "logicd/macro.py",
        "/dev/hidg3",
        "admin` / `admin",
        "test_getkeymap.sh",
        "test_setkeycode.sh",
    )
    for name, text in {
        "docs/ops/install/FRESH_INSTALL.md": guide,
        "docs/ops/install/INSTALL.md": install,
        "docs/ops/RELEASE_CHECKLIST.md": release,
        "README.md": readme,
        "docs/hardware/raspberry-pi-4-touch-panel-package.md": touch_guide,
        "docs/hardware/raspberry-pi-zero-2-w-keyboard-release.md": zero2w_guide,
    }.items():
        for stale in stale_patterns:
            assert stale not in text, f"{name}: {stale}"
        assert "/home/" + "pi/" not in text, name
        assert "/home/" + "operator/" not in text, name
        assert not re.search(r"192\.168\.\d{1,3}\.\d{1,3}", text), name

    current_operational_docs = {
        "src/daemon/logicd/README.md": (ROOT / "src/daemon/logicd/README.md").read_text(encoding="utf-8"),
        "src/daemon/matrixd/README.md": (ROOT / "src/daemon/matrixd/README.md").read_text(encoding="utf-8"),
        "docs/bluetooth/implementation-plan.md": (
            ROOT / "docs/bluetooth/implementation-plan.md"
        ).read_text(encoding="utf-8"),
        "docs/ops/performance-tuning-plan.md": (
            ROOT / "docs/ops/performance-tuning-plan.md"
        ).read_text(encoding="utf-8"),
        "docs/policy/logging-status-policy.md": (
            ROOT / "docs/policy/logging-status-policy.md"
        ).read_text(encoding="utf-8"),
        "docs/daemon/specs/matrixd/real-device-stability-checklist.md": (
            ROOT / "docs/daemon/specs/matrixd/real-device-stability-checklist.md"
        ).read_text(encoding="utf-8"),
        "docs/ops/pty-terminal-mirror-smoke.md": (
            ROOT / "docs/ops/pty-terminal-mirror-smoke.md"
        ).read_text(encoding="utf-8"),
        "docs/ops/windows-ime-custom-hid-real-device-runbook.md": (
            ROOT / "docs/ops/windows-ime-custom-hid-real-device-runbook.md"
        ).read_text(encoding="utf-8"),
        "src/daemon/i2cd/README.md": (ROOT / "src/daemon/i2cd/README.md").read_text(encoding="utf-8"),
    }
    stale_logicd_unit = re.compile(
        r"(?:systemctl|journalctl)[^\n]*(?<![-\w])logicd(?:\.service)?(?=\s|$)"
    )
    for name, text in current_operational_docs.items():
        assert "hidloom-logicd-core" in text, name
        assert "logicd-companion" in text, name
        assert not stale_logicd_unit.search(text), name
        assert "/home/" + "operator/" not in text, name

    windows_ime = current_operational_docs[
        "docs/ops/windows-ime-custom-hid-real-device-runbook.md"
    ]
    assert "/dev/hidg3" not in windows_ime
    pty_smoke = current_operational_docs["docs/ops/pty-terminal-mirror-smoke.md"]
    assert "/usr/lib/hidloom" in pty_smoke
    assert "journalctl -u logicd-companion" in pty_smoke

    standard_runtime_docs = {
        "src/daemon/http/README.md": ROOT / "src/daemon/http/README.md",
        "docs/interaction/ui-plan.md": ROOT / "docs/interaction/ui-plan.md",
        "docs/ops/hidloom-hidd-deep-test-plan.md": ROOT / "docs/ops/hidloom-hidd-deep-test-plan.md",
        "docs/ops/buildroot-fast-boot-experiment.md": ROOT / "docs/ops/buildroot-fast-boot-experiment.md",
    }
    if (ROOT / "docs/CURRENT_STATUS.md").is_file():
        standard_runtime_docs["docs/ops/real-device-next-start.md"] = (
            ROOT / "docs/ops/real-device-next-start.md"
        )
    for name, path in standard_runtime_docs.items():
        text = path.read_text(encoding="utf-8")
        assert not stale_logicd_unit.search(text), name

    send_policy = (ROOT / "src/native/hidloom_send/POLICY.md").read_text(encoding="utf-8")
    assert "src/daemon/logicd/macro.py" in send_policy
    assert "`logicd/macro.py`" not in send_policy

    print("ok: package-first fresh install and release guides match current runtime")


if __name__ == "__main__":
    main()
