#!/usr/bin/env python3
"""Run the bounded validation gate required for public pull requests."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

from suite_runner import rerun_in_clean_snapshot, run_suite  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


TESTS = [
    "development/tests/test_hidloom_identity.py",
    "development/tests/test_pid_codes_allocation.py",
    "development/tests/test_public_usb_identity.py",
    "development/tests/test_hidloom_runtime_environment.py",
    "development/tests/test_hidloom_name_audit.py",
    "development/tests/test_repository_hygiene.py",
    "development/tests/test_source_syntax_hygiene.py",
    "development/tests/test_development_residue_hygiene.py",
    "development/tests/test_generated_binary_hygiene.py",
    "development/tests/test_rust_lockfile_policy.py",
    "development/tests/test_public_export.py",
    "development/tests/test_public_privacy_audit.py",
    "development/tests/test_public_asset_inventory.py",
    "development/tests/test_public_documentation_audit.py",
    "development/tests/test_public_community_health.py",
    "development/tests/test_public_reference_audit.py",
    "development/tests/test_public_ci_workflow.py",
    "development/tests/test_github_workflow_security.py",
    "development/tests/test_public_repository_policy.py",
    "development/tests/test_license_evidence_tools.py",
    "development/tests/test_third_party_inventory.py",
    "development/tests/test_basic_hid_keycode_runtime.py",
    "development/tests/test_vial_protocol_local.py",
    "development/tests/test_usbd_validation.py",
    "development/tests/test_usb_gadget_descriptor.py",
    "development/tests/test_jis_zenkaku_hankaku_routing.py",
    "development/tests/test_oled_alert_ascii.py",
    "development/tests/test_fresh_install_docs.py",
]


def main() -> None:
    rerun_in_clean_snapshot(
        ROOT,
        "development/tests/public_pr_gate.py",
        "HIDLOOM_PUBLIC_PR_GATE_SNAPSHOT",
    )
    # Public clones carry an active export contract; fresh-export tests alone
    # cannot detect stale committed receipts after source or action updates.
    if (ROOT / "metadata/PUBLIC_EXPORT_MANIFEST.json").exists():
        subprocess.run(
            [sys.executable, str(ROOT / "development/tools/public_export_manifest.py"), "verify", str(ROOT)],
            cwd=ROOT,
            check=True,
        )
    duplicates = sorted({test for test in TESTS if TESTS.count(test) > 1})
    if duplicates:
        raise SystemExit(f"duplicate public PR gate entries: {duplicates}")
    run_suite("public PR gate passed", TESTS, stop_on_failure=True)


if __name__ == "__main__":
    main()
