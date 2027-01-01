#!/usr/bin/env python3
"""Build regression test for matrixd C sources."""
from __future__ import annotations

import shutil
import subprocess
import sysconfig
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    if shutil.which("gcc") is None:
        raise SystemExit("gcc is required for matrixd build test")

    source = (ROOT / "src" / "daemon" / "matrixd" / "matrixd.c").read_text(encoding="utf-8")
    assert "MATRIXD_EVENT_LOG_PATH" in source
    assert "matrixd_trace_dispatch" in source
    assert "matrixd_trace_debounce" in source
    assert "matrixd_debounce" in source
    assert "matrixd.trace.v1" in source
    assert "queue_dropped" in source
    assert "send_failures" in source
    assert "sock_peer_closed" in source
    assert "sock_send_matrix_snapshot" in source
    assert "state_sync_pending" in source
    assert "key_active_seen" in source
    assert "tap_socket_path" in source
    assert "TAP_CONNECT_RETRY_MS" in source
    assert "matrix tap" in source
    assert "startup_quiet_ms" in source
    assert "startup_quiet_until_us" in source
    assert 'getenv("MATRIXD_STATUS_PATH")' in source
    assert "matrixd.status.v1" in source
    assert "write_runtime_status(status_path, &cfg, 1, cfg.gpio_enabled, 1, &trace" in source
    assert "write_runtime_status(status_path, &cfg, 0, 0, 0, &trace" in source

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / f"matrixd{sysconfig.get_config_var('EXE') or ''}"
        subprocess.run(
            [
                "gcc",
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-O2",
                "-D_POSIX_C_SOURCE=200809L",
                "-I",
                str(ROOT / "src" / "daemon" / "matrixd"),
                str(ROOT / "src" / "daemon" / "matrixd" / "matrixd.c"),
                str(ROOT / "src" / "daemon" / "matrixd" / "debounce.c"),
                str(ROOT / "src" / "daemon" / "matrixd" / "trace.c"),
                "-o",
                str(out),
            ],
            check=True,
        )
        assert out.exists()

    print("ok: matrixd C sources build")


if __name__ == "__main__":
    main()
