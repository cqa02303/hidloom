#!/usr/bin/env python3
"""Run development-time smoke test suites that do not require hardware."""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from suite_runner import run_suite  # noqa: E402

SUITES = (
    "tests/test_action_validation_suite.py",
    "tests/test_btd_suite.py",
    "tests/test_spid_suite.py",
    "tests/test_logicd_ctrl_validation.py",
    "tests/test_logicd_bt_alert.py",
    "tests/test_logicd_bt_passkey.py",
    "tests/test_logicd_mouse_output_mode.py",
    "tests/test_output_router.py",
    "tests/test_output_router_force.py",
    "tests/test_output_switch_auto.py",
    "tests/test_vialrgb_ledd.py",
    "tests/test_http_system_status.py",
    "tests/test_http_bluetooth_api.py",
    "tests/test_http_interaction_ui_assets.py",
    "tests/test_bt_reconnect_watch_tool.py",
)


def main() -> None:
    run_suite("all development smoke suites", SUITES)


if __name__ == "__main__":
    main()
