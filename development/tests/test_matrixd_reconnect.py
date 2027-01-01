#!/usr/bin/env python3
"""Exercise matrixd reconnect synchronization with synthetic scan and socket peers."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
MATRIXD = ROOT / "src" / "daemon" / "matrixd"
SYNC_START = b"\xffSYN"
SYNC_END = b"\xffEND"

TEST_SCAN = r'''
static void matrixd_test_scan(uint8_t raw[MAX_ROWS][MAX_COLS])
{
    memset(raw, 0, MAX_ROWS * MAX_COLS);
    const char *path = getenv("MATRIXD_TEST_RAW_PATH");
    if (!path || !path[0]) return;
    FILE *file = fopen(path, "r");
    if (!file) return;
    int row = -1, col = -1;
    while (fscanf(file, "%d,%d", &row, &col) == 2) {
        if (row >= 0 && row < MAX_ROWS && col >= 0 && col < MAX_COLS)
            raw[row][col] = 1;
    }
    fclose(file);
}
'''


def compile_instrumented_matrixd(temp: Path) -> Path:
    source_dir = temp / "src"
    source_dir.mkdir()
    source = (MATRIXD / "matrixd.c").read_text(encoding="utf-8")
    main_marker = "int main(int argc, char *argv[])\n"
    scan_call = "        if (cfg.gpio_enabled)\n            matrix_scan_once(&cfg, raw);"
    if source.count(main_marker) != 1 or source.count(scan_call) != 1:
        raise AssertionError("matrixd instrumentation points changed")
    source = source.replace(main_marker, TEST_SCAN + "\n" + main_marker, 1)
    source = source.replace(
        scan_call,
        "        if (cfg.gpio_enabled)\n            matrix_scan_once(&cfg, raw);\n        else\n            matrixd_test_scan(raw);",
        1,
    )
    (source_dir / "matrixd.c").write_text(source, encoding="utf-8")
    for name in ("debounce.c", "debounce.h", "trace.c", "trace.h"):
        shutil.copy2(MATRIXD / name, source_dir / name)
    binary = temp / "matrixd-test"
    subprocess.run(
        [
            "gcc",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-O2",
            "-D_POSIX_C_SOURCE=200809L",
            "-I",
            str(source_dir),
            str(source_dir / "matrixd.c"),
            str(source_dir / "debounce.c"),
            str(source_dir / "trace.c"),
            "-o",
            str(binary),
        ],
        cwd=ROOT,
        check=True,
    )
    return binary


def write_raw(path: Path, positions: tuple[str, ...]) -> None:
    staged = path.with_suffix(".next")
    staged.write_text(" ".join(positions), encoding="ascii")
    os.replace(staged, path)


def receive_exact(conn: socket.socket, size: int, timeout: float, label: str) -> bytes:
    conn.settimeout(timeout)
    data = bytearray()
    while len(data) < size:
        chunk = conn.recv(size - len(data))
        if not chunk:
            raise AssertionError(f"{label}: peer closed after {bytes(data)!r}")
        data.extend(chunk)
    return bytes(data)


def receive_snapshot(conn: socket.socket, timeout: float, label: str) -> list[tuple[int, int]]:
    if receive_exact(conn, 4, timeout, f"{label} header") != SYNC_START:
        raise AssertionError(f"{label}: missing snapshot header")
    keys: list[tuple[int, int]] = []
    while True:
        block = receive_exact(conn, 4, timeout, f"{label} block")
        if block == SYNC_END:
            return keys
        if block[0] != 0xFF or block[3] != 0:
            raise AssertionError(f"{label}: invalid snapshot block {block!r}")
        keys.append((block[1], block[2]))


def accept(listener: socket.socket, timeout: float, label: str) -> socket.socket:
    listener.settimeout(timeout)
    try:
        conn, _ = listener.accept()
        return conn
    except socket.timeout as exc:
        raise AssertionError(f"{label}: no Unix connection within {timeout}s") from exc


def new_listener(path: Path) -> socket.socket:
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(path))
    listener.listen(4)
    return listener


def start_matrixd(temp: Path, binary: Path, socket_path: Path, raw_path: Path) -> subprocess.Popen[str]:
    config = json.loads((ROOT / "config/defaults/matrixd.json").read_text(encoding="utf-8"))
    config["matrix"].update(
        {
            "rows": 1,
            "cols": 2,
            "row_gpios": [2],
            "col_gpios": [3, 4],
            "gpio_enabled": False,
            "skip_same_index": False,
        }
    )
    config["scan"].update(
        {
            "interval_us": 1000,
            "idle_interval_us": 0,
            "deep_idle_interval_us": 0,
            "debounce_mode": "time",
            "debounce_ms": 6,
            "press_debounce_ms": 5,
            "repress_guard_ms": 16,
            "startup_quiet_ms": 0,
        }
    )
    config["ipc"]["socket_path"] = str(socket_path)
    config["ipc"]["tap_socket_path"] = "none"
    config_path = temp / "matrixd.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    env = os.environ.copy()
    env.update(
        {
            "MATRIXD_TEST_RAW_PATH": str(raw_path),
            "MATRIXD_STATUS_PATH": str(temp / "matrixd-status.json"),
            "MATRIXD_EVENT_LOG_PATH": str(temp / "matrixd-trace.jsonl"),
            "MATRIXD_EVENT_LOG_MAX_BYTES": str(1024 * 1024),
        }
    )
    return subprocess.Popen(
        [str(binary), str(config_path)],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def assert_no_packet(conn: socket.socket, timeout: float, label: str) -> None:
    conn.settimeout(timeout)
    try:
        unexpected = conn.recv(4)
    except socket.timeout:
        return
    if unexpected:
        raise AssertionError(f"{label}: unexpected bytes {unexpected!r}")


def test_held_key_reconnects_without_another_edge(binary: Path, temp: Path) -> None:
    temp.mkdir()
    socket_path = temp / "logicd-held.sock"
    raw_path = temp / "raw-held"
    write_raw(raw_path, ("0,0",))
    listener = new_listener(socket_path)
    proc = start_matrixd(temp, binary, socket_path, raw_path)
    try:
        old = accept(listener, 2.0, "initial matrixd connection")
        if receive_exact(old, 4, 2.0, "initial legacy event") != b"P00\n":
            raise AssertionError("initial connection did not retain the legacy press event")
        if receive_snapshot(old, 2.0, "initial snapshot") != [(0, 0)]:
            raise AssertionError("initial snapshot omitted the held key")
        old.close()

        new = accept(listener, 2.0, "automatic reconnect with held key")
        if receive_snapshot(new, 2.0, "reconnect snapshot") != [(0, 0)]:
            raise AssertionError("reconnect snapshot omitted the held key")
        assert_no_packet(new, 0.08, "held key with no transition")

        write_raw(raw_path, ("0,0", "0,1"))
        if receive_exact(new, 4, 1.0, "new key after reconnect") != b"P01\n":
            raise AssertionError("post-reconnect key edge was not sent once")
        write_raw(raw_path, ("0,1",))
        if receive_exact(new, 4, 1.0, "held key release") != b"R00\n":
            raise AssertionError("held key release did not follow the snapshot")
        write_raw(raw_path, ())
        if receive_exact(new, 4, 1.0, "second key release") != b"R01\n":
            raise AssertionError("second key release did not arrive")
        new.close()
    finally:
        if proc.poll() is None:
            proc.terminate()
        stdout, stderr = proc.communicate(timeout=3.0)
        listener.close()
    if stdout or proc.returncode not in (0, -15):
        raise AssertionError(f"matrixd exited {proc.returncode}: stdout={stdout!r} stderr={stderr!r}")


def test_release_while_disconnected_is_not_repressed(binary: Path, temp: Path) -> None:
    temp.mkdir()
    socket_path = temp / "logicd-release.sock"
    raw_path = temp / "raw-release"
    write_raw(raw_path, ("0,0",))
    listener = new_listener(socket_path)
    proc = start_matrixd(temp, binary, socket_path, raw_path)
    try:
        old = accept(listener, 2.0, "initial release-case connection")
        if receive_exact(old, 4, 2.0, "release-case initial event") != b"P00\n":
            raise AssertionError("initial press did not arrive")
        if receive_snapshot(old, 2.0, "release-case initial snapshot") != [(0, 0)]:
            raise AssertionError("initial snapshot omitted the held key")
        old.close()
        listener.close()
        socket_path.unlink()
        write_raw(raw_path, ())
        time.sleep(0.08)
        listener = new_listener(socket_path)

        new = accept(listener, 2.0, "reconnect after held key release")
        if receive_exact(new, 4, 1.0, "release after empty snapshot") != b"R00\n":
            raise AssertionError("release event was lost after reconnect")
        if receive_snapshot(new, 2.0, "empty reconnect snapshot") != []:
            raise AssertionError("released key was incorrectly restored by the snapshot")
        assert_no_packet(new, 0.08, "released key")
        new.close()
    finally:
        if proc.poll() is None:
            proc.terminate()
        stdout, stderr = proc.communicate(timeout=3.0)
        listener.close()
    if stdout or proc.returncode not in (0, -15):
        raise AssertionError(f"matrixd exited {proc.returncode}: stdout={stdout!r} stderr={stderr!r}")


def test_outage_transitions_are_not_replayed_over_final_snapshot(binary: Path, temp: Path) -> None:
    temp.mkdir()
    socket_path = temp / "logicd-repress.sock"
    raw_path = temp / "raw-repress"
    write_raw(raw_path, ("0,0",))
    listener = new_listener(socket_path)
    proc = start_matrixd(temp, binary, socket_path, raw_path)
    try:
        old = accept(listener, 2.0, "initial repress-case connection")
        if receive_exact(old, 4, 2.0, "initial press event") != b"P00\n":
            raise AssertionError("initial press did not arrive")
        if receive_snapshot(old, 2.0, "initial repress-case snapshot") != [(0, 0)]:
            raise AssertionError("initial snapshot omitted the held key")
        old.close()
        listener.close()
        socket_path.unlink()

        write_raw(raw_path, ())
        time.sleep(0.08)
        write_raw(raw_path, ("0,0",))
        time.sleep(0.08)
        listener = new_listener(socket_path)

        new = accept(listener, 2.0, "reconnect after release and repress")
        if receive_snapshot(new, 2.0, "final held-state snapshot") != [(0, 0)]:
            raise AssertionError("final snapshot did not preserve the re-pressed key")
        assert_no_packet(new, 0.08, "outage transitions after final snapshot")
        new.close()
    finally:
        if proc.poll() is None:
            proc.terminate()
        stdout, stderr = proc.communicate(timeout=3.0)
        listener.close()
    if stdout or proc.returncode not in (0, -15):
        raise AssertionError(f"matrixd exited {proc.returncode}: stdout={stdout!r} stderr={stderr!r}")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="hidloom-matrixd-reconnect-") as raw_tmp:
        temp = Path(raw_tmp)
        binary = compile_instrumented_matrixd(temp)
        test_held_key_reconnects_without_another_edge(binary, temp / "held")
        test_release_while_disconnected_is_not_repressed(binary, temp / "release")
        test_outage_transitions_are_not_replayed_over_final_snapshot(binary, temp / "repress")
    print("ok: matrixd reconnect state snapshot (synthetic scan and Unix socket peers)")


if __name__ == "__main__":
    main()
