#!/usr/bin/env python3
"""Regression checks for remote fresh install helper."""
from __future__ import annotations

from pathlib import Path
import sys
import tarfile
import tempfile

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "development" / "tools"))

import remote_fresh_install as remote  # noqa: E402


def main() -> None:
    remote_target = "pi" + "@" + "keyboard.test"
    assert remote.safe_name(remote_target) == "pi_keyboard.test"
    assert remote.should_exclude(".git/config")
    assert remote.should_exclude(".venv/bin/python")
    assert remote.should_exclude(".tmp-test/file", is_dir=True)
    assert remote.should_exclude("development/artifacts", is_dir=True)
    excluded_files = (
        "development/artifacts/example.txt",
        "development/artifacts/local/vial/gui/README.md",
        "build/artifacts/legacy.txt",
        "build/deb-work/legacy.txt",
        "development/build/deb-work/package/data",
        "development/build/rpi-rust/bin/example",
        "src/native/example/target/release/example",
        "src/native/example/.build/example",
        "system/windows/package/example.inf",
        "daemon/matrixd/matrixd",
        ".tmp-vial-gui/lib/example.py",
        "conf/http_basic_auth.local.json",
        "config/default/http_basic_auth.local.json",
        "config/defaults/http_basic_auth.local.json",
    )
    with tempfile.TemporaryDirectory() as fixture:
        original = remote.ROOT
        try:
            remote.ROOT = Path(fixture)
            for rel in (*excluded_files, "src/daemon/example.py"):
                path = remote.ROOT / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            assert [remote.posix_rel(p) for p in remote.iter_archive_files()] == ["src/daemon/example.py"]
        finally:
            remote.ROOT = original
    assert remote.should_exclude("windows-driver/package/example.inf")
    assert remote.should_exclude("config/drivers/windows/package/example.inf")
    assert remote.should_exclude("kicad/local-backup/example.kicad_pcb")
    assert not remote.should_exclude("hardware/pcb/board/board.kicad_pcb")
    assert remote.should_exclude("src/daemon/matrixd/matrixd")
    assert not remote.should_exclude("development/install/setup_fresh_rpi.sh")
    assert remote.should_normalize_lf("setup_fresh_rpi.sh", b"#!/bin/bash\r\n")
    assert remote.should_normalize_lf("config/systemd/logicd.service", b"[Unit]\r\n")
    assert remote.should_normalize_lf("development/build/buildroot/example", b"text\r\n")
    assert not remote.should_normalize_lf("README.md", b"# Title\r\n")

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        archive = remote.create_archive(out, "test")
        assert archive.exists()
        with tarfile.open(archive, "r:gz") as tar:
            names = set(tar.getnames())
            assert "setup_fresh_rpi.sh" in names
            assert "development/install/setup_fresh_rpi.sh" in names
            assert "src/daemon/matrixd/matrixd" not in names
            setup_member = tar.extractfile("setup_fresh_rpi.sh")
            assert setup_member is not None
            setup = setup_member.read()
            assert b"\r\n" not in setup

    readme = (ROOT / "development" / "tools" / "README.md").read_text(encoding="utf-8")
    assert "remote_fresh_install.py" in readme
    assert "--run-setup" in readme
    assert not any((ROOT / "development" / "tools").rglob("*.pyc"))

    print("ok: remote fresh install helper")


if __name__ == "__main__":
    main()
