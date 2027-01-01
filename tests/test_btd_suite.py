#!/usr/bin/env python3
"""Run all btd-related smoke tests."""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from suite_runner import run_suite  # noqa: E402

TESTS = (
    "tests/test_btd_protocol.py",
    "tests/test_btd_backend.py",
    "tests/test_btd_bluez_backend.py",
    "tests/test_btd_bluez_dbus_plan.py",
    "tests/test_btd_backend_selection.py",
    "tests/test_btd_gatt_hid.py",
    "tests/test_btd_gatt_app.py",
    "tests/test_btd_gatt_adapter.py",
    "tests/test_btd_advertising.py",
    "tests/test_btd_pairing.py",
    "tests/test_btd_pairing_window_tool.py",
    "tests/test_btd_service_file.py",
    "tests/test_btd_socket_boundary.py",
)


def main() -> None:
    run_suite("all btd tests", TESTS)


if __name__ == "__main__":
    main()
