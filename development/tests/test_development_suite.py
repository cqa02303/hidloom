#!/usr/bin/env python3
"""Run development-time smoke test suites that do not require hardware."""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "development" / "tests"))

from suite_runner import run_suite  # noqa: E402

SUITES = (
    "development/tests/test_action_validation_suite.py",
    "development/tests/test_btd_suite.py",
    "development/tests/test_spid_suite.py",
    "development/tests/test_logicd_ctrl_validation.py",
    "development/tests/test_logicd_bt_alert.py",
    "development/tests/test_logicd_bt_passkey.py",
    "development/tests/test_logicd_mouse_output_mode.py",
    "development/tests/test_output_router.py",
    "development/tests/test_output_router_force.py",
    "development/tests/test_output_switch_auto.py",
    "development/tests/test_vialrgb_ledd.py",
    "development/tests/test_http_system_status.py",
    "development/tests/test_http_bluetooth_api.py",
    "development/tests/test_http_interaction_ui_assets.py",
    "development/tests/test_bt_reconnect_watch_tool.py",
)


def main() -> None:
    run_suite("all development smoke suites", SUITES)


if __name__ == "__main__":
    main()
