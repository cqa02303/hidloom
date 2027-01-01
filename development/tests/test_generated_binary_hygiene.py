#!/usr/bin/env python3
"""Regression tests for retired generated-binary cleanup and deploy isolation."""
from __future__ import annotations

from pathlib import Path
import os
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "development/tools/generated_binary_hygiene.py"
RETIRED_PREFIX = "c" + "qa-"


def run(*args: str, check: bool) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(TOOL), *args],
        capture_output=True,
        text=True,
        check=check,
    )


def touch_executable(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("fixture\n", encoding="utf-8")
    path.chmod(0o755)


def write_command(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nset -eu\n" + content, encoding="utf-8")
    path.chmod(0o755)


def main() -> None:
    current = run("--root", str(ROOT), check=True)
    assert "no retired software names" in current.stdout

    with tempfile.TemporaryDirectory() as temporary:
        fixture = Path(temporary) / "repository"
        external = Path(temporary) / "external-bin"
        retired_paths = (
            fixture / "development" / "artifacts" / "bin" / f"{RETIRED_PREFIX}key",
            fixture
            / "development/build/rpi-rust/aarch64-unknown-linux-musl/bin"
            / f"{RETIRED_PREFIX}hidd",
            fixture
            / "development/build/rpi-hidloom-send/aarch64-static/bin"
            / f"{RETIRED_PREFIX}notify",
            fixture
            / "development/build/rpi-usb-gadget-fast/aarch64-static/bin"
            / f"{RETIRED_PREFIX}usb-gadget-fast",
            external / f"{RETIRED_PREFIX}outputd",
        )
        for path in retired_paths:
            touch_executable(path)
        canonical = fixture / "development/artifacts/bin/hidloom-key"
        unrelated = external / "operator-helper"
        touch_executable(canonical)
        touch_executable(unrelated)

        failed = run(
            "--root",
            str(fixture),
            "--extra-bin-dir",
            str(external),
            check=False,
        )
        assert failed.returncode == 1
        for path in retired_paths:
            assert path.name in failed.stderr

        cleaned = run(
            "--root",
            str(fixture),
            "--extra-bin-dir",
            str(external),
            "--clean",
            check=True,
        )
        assert cleaned.stdout.count("removed:") == len(retired_paths)
        assert all(not path.exists() for path in retired_paths)
        assert canonical.is_file()
        assert unrelated.is_file()
        assert not any(fixture.rglob("__pycache__"))

        retired_directory = fixture / "development" / "artifacts" / "bin" / f"{RETIRED_PREFIX}directory"
        retired_directory.mkdir()
        refused = run("--root", str(fixture), "--clean", check=False)
        assert refused.returncode == 1
        assert "retired_generated_directory" in refused.stderr
        assert retired_directory.is_dir()

    wrappers = (
        "development/tools/build_rpi_rust.sh",
        "development/tools/deploy_rpi_rust.sh",
        "src/native/hidloom_hidd/build.sh",
        "src/native/hidloom_uidd/build.sh",
        "src/native/hidloom_outputd/build.sh",
        "src/native/hidloom_logicd_core/build.sh",
        "src/native/hidloom_send/build.sh",
        "src/native/hidloom_usb_gadget_fast/build.sh",
    )
    for relative in wrappers:
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "generated_binary_hygiene.py" in text, relative
        assert "--clean" in text, relative

    deploy = (ROOT / "development/tools/deploy_rpi_rust.sh").read_text(encoding="utf-8")
    assert 'rsync -az --info=stats1 "$BIN_DIR"/' not in deploy
    assert 'set -- "$@" "$BIN_DIR/$bin"' in deploy
    assert 'rsync -az --info=stats1 -- "$@"' in deploy

    if os.name == "nt":
        print(
            "ok: generated binary hygiene removes retired outputs and bounds deploy "
            "(POSIX deploy integration deferred to POSIX validation)"
        )
        return

    with tempfile.TemporaryDirectory() as temporary:
        fixture = Path(temporary)
        bin_dir = fixture / "rust-bin"
        command_dir = fixture / "commands"
        rsync_trace = fixture / "rsync-args.txt"
        ssh_trace = fixture / "ssh-args.txt"
        canonical_names = (
            "hidloom-hidd",
            "hidloom-uidd",
            "hidloom-outputd",
            "hidloom-logicd-core",
        )
        for name in canonical_names:
            touch_executable(bin_dir / name)
        retired = bin_dir / f"{RETIRED_PREFIX}hidd"
        unrelated = bin_dir / "operator-helper"
        touch_executable(retired)
        touch_executable(unrelated)
        write_command(
            command_dir / "rsync",
            'printf "%s\\n" "$@" >"$RSYNC_TRACE"\n',
        )
        write_command(
            command_dir / "ssh",
            'printf "%s\\n" "$*" >>"$SSH_TRACE"\n'
            'case "$*" in *config/systemd/hidloom-hidd.service*) echo "$CHECKOUT_LAYOUT" ;; esac\n',
        )
        environment = os.environ.copy()
        environment.update(
            {
                "PATH": f"{command_dir}:{environment['PATH']}",
                "RSYNC_TRACE": str(rsync_trace),
                "SSH_TRACE": str(ssh_trace),
            }
        )
        for layout, destination, scripts, tools in (
            ("", "bin", "script", "tools"),
            ("source-v2", "development/artifacts/bin", "src/scripts", "development/tools"),
            ("bundle-v2", "bin", "src/scripts", "development/tools"),
        ):
            ssh_trace.write_text("", encoding="utf-8")
            deployed = subprocess.run(
                [
                    str(ROOT / "development/tools/deploy_rpi_rust.sh"),
                    "--no-build",
                    "--smoke",
                    "--host",
                    "operator@keyboard",
                    "--repo",
                    "/srv/hidloom",
                    "--bin-dir",
                    str(bin_dir),
                ],
                capture_output=True,
                text=True,
                check=True,
                env={**environment, "CHECKOUT_LAYOUT": layout},
            )
            assert "deploy complete" in deployed.stdout
            assert not retired.exists()
            assert unrelated.exists()
            rsync_arguments = rsync_trace.read_text(encoding="utf-8").splitlines()
            assert rsync_arguments[:3] == ["-az", "--info=stats1", "--"]
            assert rsync_arguments[3:-1] == [str(bin_dir / name) for name in canonical_names]
            assert rsync_arguments[-1] == f"operator@keyboard:/srv/hidloom/{destination}/"
            assert str(unrelated) not in rsync_arguments
            commands = ssh_trace.read_text(encoding="utf-8")
            assert "build/package-manifest.json" in commands
            assert f"python3 {scripts}/hidloom_hidd_live_smoke.py " in commands
            assert f"python3 {tools}/logicd_core_native_owner_live_smoke.py " in commands

    print("ok: generated binary hygiene removes retired outputs and bounds deploy")


if __name__ == "__main__":
    main()
