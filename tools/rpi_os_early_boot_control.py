#!/usr/bin/env python3
"""Build, verify, activate, and roll back a pinned HIDloom early-boot artifact."""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from typing import Any


SCHEMA = "hidloom.rpi-os-early-boot-package.v1"
UPDATE_SCHEMA = "hidloom.early-boot-update.v1"
STATE_SCHEMA = "hidloom.rpi-os-early-boot-control-state.v1"
RECEIPT_SCHEMA = "hidloom.rpi-os-early-tryboot-install.v1"
DEFAULT_ARTIFACT_ROOT = Path("/usr/lib/hidloom-early-boot/artifact")
DEFAULT_BOOT_ROOT = Path("/boot/firmware")
DEFAULT_ACCEPTED_ROOT = Path("/var/lib/hidloom/early-boot")
DEFAULT_STATE_ROOT = Path("/var/lib/hidloom/early-boot-control")
DEFAULT_BACKUP_ROOT = Path("/var/backups/hidloom/early-boot-control")
DEFAULT_MODEL_PATH = Path("/sys/firmware/devicetree/base/model")
DEFAULT_KERNEL_RELEASE_PATH = Path("/proc/sys/kernel/osrelease")
MANIFEST_NAME = "manifest.json"
STATE_NAME = "state.json"
ACCEPTED_NAME = "early-image.accepted.json"
TRYBOOT_NAME = "tryboot.txt"
CONFIG_NAME = "config.txt"
SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")
MINIMUM_FREE_BYTES = 32 * 1024 * 1024


class ControlError(RuntimeError):
    """The requested operation violates the pinned boot contract."""


@dataclass(frozen=True)
class Paths:
    artifact_root: Path = DEFAULT_ARTIFACT_ROOT
    boot_root: Path = DEFAULT_BOOT_ROOT
    accepted_root: Path = DEFAULT_ACCEPTED_ROOT
    state_root: Path = DEFAULT_STATE_ROOT
    backup_root: Path = DEFAULT_BACKUP_ROOT
    model_path: Path = DEFAULT_MODEL_PATH
    kernel_release_path: Path = DEFAULT_KERNEL_RELEASE_PATH
    update_root: Path = Path("/run/hidloom-early-update")
    boot_id_path: Path = Path("/proc/sys/kernel/random/boot_id")


def canonical_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode("utf-8")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def safe_name(value: Any, label: str) -> str:
    if not isinstance(value, str) or not SAFE_NAME_RE.fullmatch(value):
        raise ControlError(f"invalid {label}: {value!r}")
    if Path(value).name != value:
        raise ControlError(f"{label} must be a basename")
    return value


def read_json(path: Path, label: str, max_bytes: int = 2 * 1024 * 1024) -> dict[str, Any]:
    try:
        details = path.lstat()
    except OSError as exc:
        raise ControlError(f"cannot inspect {label}: {path}: {exc}") from exc
    if not stat.S_ISREG(details.st_mode) or details.st_size > max_bytes:
        raise ControlError(f"{label} is not a bounded regular file: {path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ControlError(f"cannot read {label}: {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ControlError(f"{label} root must be an object")
    return value


def file_record(path: Path, name: str, role: str) -> dict[str, Any]:
    details = path.stat()
    if not stat.S_ISREG(details.st_mode):
        raise ControlError(f"artifact input is not regular: {path}")
    return {
        "path": safe_name(name, "artifact filename"),
        "role": role,
        "size": details.st_size,
        "sha256": sha256_file(path),
    }


def require_record(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != {"path", "role", "size", "sha256"}:
        raise ControlError(f"invalid {label} record")
    safe_name(value.get("path"), f"{label} path")
    if not isinstance(value.get("role"), str) or not value["role"]:
        raise ControlError(f"invalid {label} role")
    if not isinstance(value.get("size"), int) or value["size"] < 0:
        raise ControlError(f"invalid {label} size")
    if not isinstance(value.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", value["sha256"]):
        raise ControlError(f"invalid {label} SHA-256")
    return value


def verify_record(path: Path, record: dict[str, Any], label: str) -> None:
    try:
        details = path.lstat()
    except OSError as exc:
        raise ControlError(f"cannot inspect {label}: {path}: {exc}") from exc
    if not stat.S_ISREG(details.st_mode):
        raise ControlError(f"{label} is not a regular file: {path}")
    if details.st_size != record["size"] or sha256_file(path) != record["sha256"]:
        raise ControlError(f"{label} differs from the pinned artifact: {path}")


def build_manifest(payload_root: Path, output: Path) -> dict[str, Any]:
    receipt = read_json(payload_root / "receipt.json", "placement receipt")
    if receipt.get("schema") != RECEIPT_SCHEMA or receipt.get("status") != "installed-disabled":
        raise ControlError("placement receipt is not installed-disabled v1")
    activation = receipt.get("activation")
    if activation != {
        "default_boot_modified": False,
        "one_shot_requested": False,
        "reboot_requested": False,
        "tryboot_published_last": True,
    }:
        raise ControlError("placement receipt activation boundary is not disabled")
    boot_values = receipt.get("installed", {}).get("boot_files")
    normal_values = receipt.get("normal_boot_inputs")
    if not isinstance(boot_values, list) or not isinstance(normal_values, dict):
        raise ControlError("placement receipt lacks boot or normal input records")
    boot_records = []
    for index, value in enumerate(boot_values):
        pinned = require_record(value, f"receipt boot file {index}")
        source = payload_root / "boot" / pinned["path"]
        actual = file_record(source, pinned["path"], pinned["role"])
        if actual != pinned:
            raise ControlError(f"payload differs from receipt: {pinned['path']}")
        boot_records.append(actual)
    accepted_receipt = require_record(
        receipt.get("installed", {}).get("accepted_manifest"), "accepted manifest"
    )
    accepted_source = payload_root / "accepted" / ACCEPTED_NAME
    accepted_record = file_record(accepted_source, ACCEPTED_NAME, accepted_receipt["role"])
    if accepted_record != accepted_receipt:
        raise ControlError("accepted manifest differs from receipt")
    normal_records = {}
    for key in ("config", "cmdline", "kernel", "initramfs"):
        normal_records[key] = require_record(normal_values.get(key), f"normal {key}")
    manifest = {
        "schema": SCHEMA,
        "source": receipt.get("source"),
        "profile": "keyboard-ver1",
        "model": receipt.get("model"),
        "kernel_release": receipt.get("kernel_release"),
        "placement_sha256": receipt.get("placement_sha256"),
        "boot_files": sorted(boot_records, key=lambda item: item["path"]),
        "accepted_manifest": accepted_record,
        "normal_boot_inputs": normal_records,
        "receipt": file_record(payload_root / "receipt.json", "receipt.json", "placement_receipt"),
        "policy": {
            "install_disabled": True,
            "postinst_modifies_boot": False,
            "kernel_mismatch": "disable-or-refuse",
            "persistent_enable_requires_explicit_command": True,
        },
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(canonical_bytes(manifest))
    return manifest


def load_manifest(paths: Paths) -> dict[str, Any]:
    manifest = read_json(paths.artifact_root / MANIFEST_NAME, "artifact manifest")
    required = {
        "schema", "source", "profile", "model", "kernel_release",
        "placement_sha256", "boot_files", "accepted_manifest",
        "normal_boot_inputs", "receipt", "policy",
    }
    if set(manifest) != required or manifest.get("schema") != SCHEMA:
        raise ControlError("artifact manifest schema or fields are invalid")
    if manifest.get("profile") != "keyboard-ver1":
        raise ControlError("artifact profile is not keyboard-ver1")
    if not isinstance(manifest.get("source"), str) or not re.fullmatch(r"[0-9a-f]{40}", manifest["source"]):
        raise ControlError("artifact source is not a full Git SHA")
    if not isinstance(manifest.get("kernel_release"), str) or not manifest["kernel_release"]:
        raise ControlError("artifact kernel release is invalid")
    if not isinstance(manifest.get("model"), str) or not manifest["model"]:
        raise ControlError("artifact model is invalid")
    if not isinstance(manifest.get("placement_sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", manifest["placement_sha256"]):
        raise ControlError("artifact placement SHA-256 is invalid")
    policy = manifest.get("policy")
    if policy != {
        "install_disabled": True,
        "postinst_modifies_boot": False,
        "kernel_mismatch": "disable-or-refuse",
        "persistent_enable_requires_explicit_command": True,
    }:
        raise ControlError("artifact policy is invalid")
    boot_values = manifest.get("boot_files")
    if not isinstance(boot_values, list) or not boot_values:
        raise ControlError("artifact boot inventory is empty")
    names = []
    for index, value in enumerate(boot_values):
        record = require_record(value, f"boot file {index}")
        names.append(record["path"])
        verify_record(paths.artifact_root / "boot" / record["path"], record, f"artifact {record['path']}")
    if names != sorted(names) or len(names) != len(set(names)) or TRYBOOT_NAME not in names:
        raise ControlError("artifact boot inventory is unsorted, duplicated, or lacks tryboot.txt")
    accepted = require_record(manifest.get("accepted_manifest"), "accepted manifest")
    verify_record(paths.artifact_root / "accepted" / accepted["path"], accepted, "artifact accepted manifest")
    receipt = require_record(manifest.get("receipt"), "receipt")
    verify_record(paths.artifact_root / receipt["path"], receipt, "artifact placement receipt")
    normal = manifest.get("normal_boot_inputs")
    if not isinstance(normal, dict) or set(normal) != {"config", "cmdline", "kernel", "initramfs"}:
        raise ControlError("normal boot input inventory is invalid")
    for key, value in normal.items():
        require_record(value, f"normal {key}")
    return manifest


def read_identity(path: Path, label: str) -> str:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ControlError(f"cannot read {label}: {path}: {exc}") from exc
    return raw.rstrip(b"\x00\r\n").decode("utf-8")


def verify_identity(paths: Paths, manifest: dict[str, Any]) -> None:
    model = read_identity(paths.model_path, "device model")
    release = read_identity(paths.kernel_release_path, "kernel release")
    if model != manifest["model"]:
        raise ControlError(f"device model mismatch: {model!r}")
    if release != manifest["kernel_release"]:
        raise ControlError(
            f"kernel release mismatch: running={release!r} pinned={manifest['kernel_release']!r}"
        )


def verify_normal_inputs(paths: Paths, manifest: dict[str, Any], *, include_config: bool) -> None:
    for key, record in manifest["normal_boot_inputs"].items():
        if key == "config" and not include_config:
            continue
        verify_record(paths.boot_root / record["path"], record, f"live normal {key}")


def state_path(paths: Paths) -> Path:
    return paths.state_root / STATE_NAME


def load_state(paths: Paths) -> dict[str, Any] | None:
    path = state_path(paths)
    if not path.exists():
        return None
    state = read_json(path, "control state")
    if state.get("schema") != STATE_SCHEMA:
        raise ControlError("control state schema is invalid")
    return state


def fsync_directory(path: Path) -> None:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError:
        return
    try:
        try:
            os.fsync(descriptor)
        except OSError:
            pass
    finally:
        os.close(descriptor)


def atomic_write(path: Path, data: bytes, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.hidloom-", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        fchmod = getattr(os, "fchmod", None)
        if fchmod is not None:
            fchmod(descriptor, mode)
        with os.fdopen(descriptor, "wb", closefd=True) as handle:
            descriptor = -1
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if fchmod is None:
            os.chmod(temporary, mode)
        os.replace(temporary, path)
        fsync_directory(path.parent)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def save_state(paths: Paths, state: dict[str, Any]) -> None:
    paths.state_root.mkdir(parents=True, exist_ok=True)
    atomic_write(state_path(paths), canonical_bytes(state), 0o600)


def require_root() -> None:
    geteuid = getattr(os, "geteuid", lambda: 1)
    if geteuid() != 0 and os.environ.get("HIDLOOM_EARLY_BOOT_TEST_ROOT") != "1":
        raise ControlError("this operation requires root")


def prepare_payload(paths: Paths, manifest: dict[str, Any]) -> dict[str, bool]:
    require_root()
    created: dict[str, bool] = {}
    paths.boot_root.mkdir(parents=True, exist_ok=True)
    paths.accepted_root.mkdir(parents=True, exist_ok=True)
    copies: list[tuple[Path, Path, dict[str, Any], str, int]] = []
    for record in manifest["boot_files"]:
        source = paths.artifact_root / "boot" / record["path"]
        target = paths.boot_root / record["path"]
        if target.exists():
            verify_record(target, record, f"existing boot payload {record['path']}")
            created[f"boot/{record['path']}"] = False
        else:
            created[f"boot/{record['path']}"] = True
            copies.append((source, target, record, f"boot payload {record['path']}", 0o644))
    accepted = manifest["accepted_manifest"]
    accepted_source = paths.artifact_root / "accepted" / accepted["path"]
    accepted_target = paths.accepted_root / accepted["path"]
    if accepted_target.exists():
        verify_record(accepted_target, accepted, "existing accepted manifest")
        created[f"accepted/{accepted['path']}"] = False
    else:
        created[f"accepted/{accepted['path']}"] = True
        copies.append((accepted_source, accepted_target, accepted, "accepted manifest", 0o600))

    boot_device = paths.boot_root.stat().st_dev
    requirements: dict[int, dict[str, Any]] = {
        boot_device: {"root": paths.boot_root, "payload_bytes": 0}
    }
    for _, target, record, _, _ in copies:
        device = target.parent.stat().st_dev
        requirement = requirements.setdefault(
            device, {"root": target.parent, "payload_bytes": 0}
        )
        requirement["payload_bytes"] += record["size"]
    for requirement in requirements.values():
        required = requirement["payload_bytes"] + MINIMUM_FREE_BYTES
        free = shutil.disk_usage(requirement["root"]).free
        if free < required:
            raise ControlError(
                f"insufficient free space at {requirement['root']}: "
                f"need {required} bytes including {MINIMUM_FREE_BYTES} reserve, have {free}"
            )

    for source, target, record, label, mode in copies:
        atomic_write(target, source.read_bytes(), mode)
        verify_record(target, record, f"installed {label}")
    return created


def enabled_config(paths: Paths, manifest: dict[str, Any]) -> bytes:
    record = next(item for item in manifest["boot_files"] if item["path"] == TRYBOOT_NAME)
    source = paths.artifact_root / "boot" / TRYBOOT_NAME
    verify_record(source, record, "enabled config source")
    return source.read_bytes()


def new_state(paths: Paths, manifest: dict[str, Any], created: dict[str, bool]) -> dict[str, Any]:
    paths.backup_root.mkdir(parents=True, exist_ok=True)
    backup_dir = Path(tempfile.mkdtemp(prefix="enable-", dir=paths.backup_root))
    os.chmod(backup_dir, 0o700)
    normal_config = manifest["normal_boot_inputs"]["config"]
    live_config = paths.boot_root / normal_config["path"]
    verify_record(live_config, normal_config, "normal config before enable")
    backup_path = backup_dir / CONFIG_NAME
    atomic_write(backup_path, live_config.read_bytes(), 0o600)
    state = {
        "schema": STATE_SCHEMA,
        "status": "prepared-disabled",
        "source": manifest["source"],
        "kernel_release": manifest["kernel_release"],
        "placement_sha256": manifest["placement_sha256"],
        "backup": {
            "directory": str(backup_dir),
            "config": file_record(backup_path, CONFIG_NAME, "normal_config_backup"),
        },
        "created": created,
        "one_shot_requested": False,
        "reboot_requested": False,
        "last_action": "prepare",
    }
    save_state(paths, state)
    return state


def ensure_state(paths: Paths, manifest: dict[str, Any]) -> dict[str, Any]:
    state = load_state(paths)
    if state is not None:
        for key in ("source", "kernel_release", "placement_sha256"):
            if state.get(key) != manifest[key]:
                raise ControlError(f"control state {key} differs from artifact")
        return state
    created = prepare_payload(paths, manifest)
    return new_state(paths, manifest, created)


def restore_normal(paths: Paths, manifest: dict[str, Any], state: dict[str, Any]) -> bool:
    backup = state.get("backup", {})
    record = require_record(backup.get("config"), "backup config")
    backup_path = Path(str(backup.get("directory", ""))) / record["path"]
    verify_record(backup_path, record, "normal config backup")
    config_path = paths.boot_root / manifest["normal_boot_inputs"]["config"]["path"]
    current = config_path.read_bytes()
    normal = backup_path.read_bytes()
    enabled = enabled_config(paths, manifest)
    if current == normal:
        return False
    if current != enabled:
        raise ControlError("live config is neither pinned enabled config nor saved normal config")
    atomic_write(config_path, normal, 0o644)
    verify_record(config_path, manifest["normal_boot_inputs"]["config"], "restored normal config")
    return True


def command_verify(paths: Paths, live: bool) -> dict[str, Any]:
    manifest = load_manifest(paths)
    result = {
        "schema": SCHEMA,
        "status": "pass",
        "source": manifest["source"],
        "profile": manifest["profile"],
        "kernel_release": manifest["kernel_release"],
        "artifact_files": len(manifest["boot_files"]) + 2,
        "live_verified": False,
    }
    if live:
        verify_identity(paths, manifest)
        state = load_state(paths)
        include_config = state is None or state.get("status") != "enabled"
        verify_normal_inputs(paths, manifest, include_config=include_config)
        result["live_verified"] = True
    return result


def command_status(paths: Paths) -> dict[str, Any]:
    manifest = load_manifest(paths)
    state = load_state(paths)
    running_release = read_identity(paths.kernel_release_path, "kernel release")
    config_path = paths.boot_root / manifest["normal_boot_inputs"]["config"]["path"]
    config_raw = config_path.read_bytes()
    normal_record = manifest["normal_boot_inputs"]["config"]
    normal = config_path.stat().st_size == normal_record["size"] and sha256_file(config_path) == normal_record["sha256"]
    enabled = config_raw == enabled_config(paths, manifest)
    if enabled:
        mode = "enabled"
    elif normal:
        mode = "disabled"
    else:
        mode = "drift"
    return {
        "schema": STATE_SCHEMA,
        "status": "pass" if mode != "drift" else "unsafe",
        "mode": mode,
        "source": manifest["source"],
        "profile": manifest["profile"],
        "pinned_kernel_release": manifest["kernel_release"],
        "running_kernel_release": running_release,
        "kernel_match": running_release == manifest["kernel_release"],
        "state_present": state is not None,
        "state_status": state.get("status") if state else "package-installed-disabled",
        "one_shot_requested": bool(state and state.get("one_shot_requested")),
        "reboot_requested": bool(state and state.get("reboot_requested")),
    }


def command_enable(paths: Paths, confirm_source: str) -> dict[str, Any]:
    require_root()
    manifest = load_manifest(paths)
    if confirm_source != manifest["source"]:
        raise ControlError("--confirm-source must equal the full pinned source SHA")
    verify_identity(paths, manifest)
    if load_state(paths) is None:
        verify_normal_inputs(paths, manifest, include_config=True)
    state = ensure_state(paths, manifest)
    config_path = paths.boot_root / manifest["normal_boot_inputs"]["config"]["path"]
    enabled = enabled_config(paths, manifest)
    if config_path.read_bytes() != enabled:
        verify_normal_inputs(paths, manifest, include_config=True)
        state["status"] = "enabling"
        state["last_action"] = "enable-prepare"
        save_state(paths, state)
        atomic_write(config_path, enabled, 0o644)
    if config_path.read_bytes() != enabled:
        raise ControlError("enabled config publication failed")
    state["status"] = "enabled"
    state["last_action"] = "enable"
    state["one_shot_requested"] = False
    state["reboot_requested"] = False
    save_state(paths, state)
    return command_status(paths)


def command_disable(paths: Paths, reason: str) -> dict[str, Any]:
    require_root()
    with update_lock(paths):
        # A deployment may retire the old package state or have none yet.
        # Keep the operator's veto with the pending update in either case.
        pending = paths.update_root / "pending.json"
        if pending.exists():
            saved = read_json(pending, "pending update")
            saved["restore_cancelled"] = True
            atomic_write(pending, canonical_bytes(saved), 0o600)
        return disable_locked(paths, reason)


def disable_locked(paths: Paths, reason: str) -> dict[str, Any]:
    manifest = load_manifest(paths)
    state = load_state(paths)
    if state is None:
        verify_normal_inputs(paths, manifest, include_config=True)
        return command_status(paths)
    restored = restore_normal(paths, manifest, state)
    state["status"] = "disabled"
    state["last_action"] = f"disable:{reason}"
    state["one_shot_requested"] = False
    state["reboot_requested"] = False
    save_state(paths, state)
    result = command_status(paths)
    result["restored"] = restored
    return result


def command_try_once(paths: Paths, confirm_source: str, reboot: bool) -> dict[str, Any]:
    require_root()
    manifest = load_manifest(paths)
    if confirm_source != manifest["source"]:
        raise ControlError("--confirm-source must equal the full pinned source SHA")
    verify_identity(paths, manifest)
    verify_normal_inputs(paths, manifest, include_config=True)
    state = ensure_state(paths, manifest)
    if command_status(paths)["mode"] != "disabled":
        raise ControlError("try-once requires disabled normal config")
    state["one_shot_requested"] = True
    state["reboot_requested"] = reboot
    state["last_action"] = "try-once"
    save_state(paths, state)
    result = command_status(paths)
    if reboot:
        os.sync()
        subprocess.run(["/usr/sbin/reboot", "0 tryboot"], check=True)
    return result


def command_rollback(paths: Paths) -> dict[str, Any]:
    require_root()
    manifest = load_manifest(paths)
    state = load_state(paths)
    if state is None:
        verify_normal_inputs(paths, manifest, include_config=True)
        return {"schema": STATE_SCHEMA, "status": "pass", "mode": "disabled", "removed": []}
    restore_normal(paths, manifest, state)
    removed = []
    created = state.get("created")
    if not isinstance(created, dict):
        raise ControlError("control state created-file inventory is invalid")
    records = {f"boot/{item['path']}": item for item in manifest["boot_files"]}
    accepted = manifest["accepted_manifest"]
    records[f"accepted/{accepted['path']}"] = accepted
    for key in sorted(created, reverse=True):
        if created[key] is not True:
            continue
        record = records.get(key)
        if record is None:
            raise ControlError(f"unknown created-file record: {key}")
        group, name = key.split("/", 1)
        target = (paths.boot_root if group == "boot" else paths.accepted_root) / name
        verify_record(target, record, f"rollback target {key}")
        target.unlink()
        removed.append(key)
    state["status"] = "rolled-back"
    state["last_action"] = "rollback"
    state["one_shot_requested"] = False
    state["reboot_requested"] = False
    save_state(paths, state)
    return {
        "schema": STATE_SCHEMA,
        "status": "pass",
        "mode": "disabled",
        "removed": sorted(removed),
        "retained_preexisting": sorted(key for key, value in created.items() if value is False),
    }


def command_kernel_guard(paths: Paths, new_release: str) -> dict[str, Any]:
    require_root()
    manifest = load_manifest(paths)
    if new_release == manifest["kernel_release"]:
        return {"schema": STATE_SCHEMA, "status": "pass", "action": "none", "kernel_match": True}
    status = command_status(paths)
    action = "already-disabled"
    if status["mode"] == "enabled":
        command_disable(paths, f"kernel-mismatch:{new_release}")
        action = "disabled"
    elif status["mode"] == "drift":
        raise ControlError("kernel mismatch found with unknown config drift")
    return {
        "schema": STATE_SCHEMA,
        "status": "pass",
        "action": action,
        "kernel_match": False,
        "new_release": new_release,
        "pinned_release": manifest["kernel_release"],
    }


def verify_update_packages(manifest: dict[str, Any]) -> None:
    packages = ("hidloom-core", "hidloom-profile-keyboard-ver1", "hidloom-early-boot")
    rows = subprocess.check_output(
        ["dpkg-query", "-W", "-f=${Package} ${db:Status-Status} ${Architecture} ${Version}\\n", *packages],
        text=True,
    ).splitlines()
    versions = set()
    for row in rows:
        name, status, arch, version = row.split()
        if name not in packages or status != "installed" or arch != "arm64":
            raise ControlError("expected installed arm64 core, profile and early-boot")
        versions.add(version)
    if len(rows) != len(packages) or {row.split()[0] for row in rows} != set(packages) or len(versions) != 1:
        raise ControlError("early-boot, profile and core versions must match")
    if read_json(Path("/mnt/p3/device_profile.json"), "active profile").get("id") != manifest["profile"]:
        raise ControlError("active profile mismatch")
    bundle = read_json(Path("/var/lib/hidloom/package-manifest.json"), "core manifest")
    sha = bundle.get("git_sha")
    if (not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{7,40}", sha)
            or not manifest["source"].startswith(sha) or not next(iter(versions)).endswith(f"+git{sha}")
            or bundle.get("dirty_worktree_ignored") is not False):
        raise ControlError("installed core does not match the pinned clean source")


def verify_update_health() -> None:
    if subprocess.check_output(["dpkg", "--audit"]).strip():
        raise ControlError("dpkg audit failed")
    if subprocess.check_output(["systemctl", "--failed", "--no-legend", "--plain", "--no-pager"]).strip():
        raise ControlError("failed systemd units")
    native = ("matrixd", "hidloom-hidd", "hidloom-logicd-core", "hidloom-outputd", "hidloom-uidd")
    services = (*native, "logicd-companion", "i2cd", "ledd", "httpd", "viald", "btd")
    states = subprocess.check_output(["systemctl", "is-active", *services], text=True)
    if states.splitlines() != ["active"] * len(services):
        raise ControlError("keyboard service inactive")
    for name in native:
        pid = int(subprocess.check_output(["systemctl", "show", "-p", "MainPID", "--value", name]))
        binary = "daemon/matrixd/matrixd" if name == "matrixd" else f"bin/{name}"
        live = Path(f"/proc/{pid}/exe")
        installed = Path("/usr/lib/hidloom") / binary
        if not live.samefile(installed) and sha256_file(live) != sha256_file(installed):
            raise ControlError(f"stale running executable: {name}")
        status = read_json(Path("/run/hidloom") / f"{name.removeprefix('hidloom-')}-status.json", name)
        # uidd v1 does not publish a PID. Check its live owner above and its sink here.
        reported_pid = status.get("pid", pid if name == "hidloom-uidd" else None)
        if status.get("process") is not True or reported_pid != pid:
            raise ControlError(f"stale runtime status: {name}")
        if name == "matrixd" and (status["gpio_ready"] is not True or status["logic_socket"]["connected"] is not True):
            raise ControlError("matrix input is not ready")
        if name == "hidloom-hidd" and status["socket"]["listening"] is not True:
            raise ControlError("HID broker socket is not ready")
        if name == "hidloom-uidd" and (status["socket"]["listening"] is not True or status["uinput"]["open"] is not True):
            raise ControlError("uinput sink is not ready")
        if name == "hidloom-logicd-core" and status["output_enabled"] is not True:
            raise ControlError("keyboard output is disabled")
    verify_update_api()


def verify_update_api() -> None:
    import base64
    import http.client
    import netrc
    import socket
    import ssl

    # Never use a default entry from a shared credentials file.
    creds = Path("/root/.netrc")
    auth = None
    if creds.exists():
        info = creds.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o077:
            raise ControlError("unsafe local credentials file")
        try:
            auth = netrc.netrc(str(creds)).hosts.get("127.0.0.1")
        except (netrc.NetrcParseError, ValueError):
            raise ControlError("invalid local credentials file") from None
    user, _, password = auth or ("admin", "", socket.gethostname())
    token = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
    context = ssl.create_default_context(cafile="/mnt/p3/httpd.crt")
    conn = http.client.HTTPSConnection("127.0.0.1", context=context, timeout=8)
    try:
        conn.request("GET", "/api/status", headers={"Authorization": f"Basic {token}"})
        response = conn.getresponse()
        if response.status != 200:
            raise ControlError(f"local HTTPS status returned HTTP {response.status}")
        if json.loads(response.read(1024 * 1024))["hid_broker"]["broker_ready"] is not True:
            raise ControlError("local HTTPS HID status is not ready")
    except (http.client.HTTPException, KeyError, TypeError, ValueError) as exc:
        raise ControlError("local HTTPS status request failed") from exc
    finally:
        conn.close()


def verify_update_placement(paths: Paths, manifest: dict[str, Any]) -> None:
    # verify --live checks the package and normal boot files. Also check what
    # the firmware will actually load, before allowing config.txt to change.
    for record in manifest["boot_files"]:
        verify_record(paths.boot_root / record["path"], record, "installed early boot file")
    accepted = manifest["accepted_manifest"]
    verify_record(paths.accepted_root / accepted["path"], accepted, "installed accepted manifest")


def restore_after_update(paths: Paths, source: str) -> dict[str, Any]:
    try:
        result = command_enable(paths, source)
        if (result["mode"] != "enabled" or result["state_status"] != "enabled"
                or not result["kernel_match"] or result["source"] != source
                or result["one_shot_requested"] or result["reboot_requested"]):
            raise ControlError("early boot restoration did not persist")
        command_verify(paths, live=True)
        return result
    except Exception:
        # Includes a failure after config publication but before the state write.
        # disable only restores a pinned config; it refuses unrelated changes.
        if state_path(paths).exists():
            disable_locked(paths, "update-restore-failed")
        raise


@contextmanager
def update_lock(paths: Paths) -> Iterator[None]:
    import fcntl

    # /run survives removal of the old package and retirement of its state,
    # but never carries an activation request across boots.
    root = paths.update_root
    root.mkdir(mode=0o700, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ControlError("unsafe update directory")
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def command_update(paths: Paths, action: str, target: str) -> dict[str, Any]:
    require_root()
    if not re.fullmatch(r"[0-9a-f]{40}", target):
        raise ControlError("update requires the full target Git SHA")
    with update_lock(paths):
        return update_locked(paths, action, target)


def update_locked(paths: Paths, action: str, target: str) -> dict[str, Any]:
    pending = paths.update_root / "pending.json"
    boot = read_identity(paths.boot_id_path, "boot ID")
    if action == "prepare-update":
        if pending.exists():
            raise ControlError("unfinished early boot update; complete or cancel it first")
    else:
        saved = read_json(pending, "pending update")
        if (saved.get("schema") != UPDATE_SCHEMA or saved.get("target") != target
                or saved.get("boot_id") != boot or saved.get("previous_mode") not in ("enabled", "disabled")):
            raise ControlError("unmatched early boot update")
        if action == "cancel-update":
            pending.unlink()
            return {"status": "cancelled", "target": target}

    manifest = load_manifest(paths)
    verify_identity(paths, manifest)
    verify_update_packages(manifest)
    status = command_status(paths)
    if (status["status"] != "pass" or not status["kernel_match"]
            or status["one_shot_requested"] or status["reboot_requested"]):
        raise ControlError("unsafe or one-shot boot state")
    identity = {
        "schema": UPDATE_SCHEMA, "target": target, "boot_id": boot,
        "kernel_release": manifest["kernel_release"], "profile": manifest["profile"],
        "normal_inputs": manifest["normal_boot_inputs"],
    }
    if action == "prepare-update":
        mode = status["mode"]
        if mode == "enabled":
            state = load_state(paths)
            if (not state or state["status"] != "enabled" or
                    any(state[k] != manifest[k] for k in ("source", "kernel_release", "placement_sha256"))):
                raise ControlError("enabled control state does not match the installed package")
        elif status["state_status"] not in ("disabled", "package-installed-disabled", "rolled-back"):
            raise ControlError("inconsistent disabled state")
        command_verify(paths, live=True)
        saved = dict(identity, previous_mode=mode, previous_source=manifest["source"], status="preparing")
        atomic_write(pending, canonical_bytes(saved), 0o600)
        if mode == "enabled":
            status = disable_locked(paths, "prepare-update")
        if status["mode"] != "disabled":
            raise ControlError("unable to establish normal boot before update")
        saved["state_sha256"] = sha256_file(state_path(paths)) if status["state_present"] else None
        saved["status"] = "prepared"
        atomic_write(pending, canonical_bytes(saved), 0o600)
        return {"status": "prepared", "previous_mode": mode, "target": target}

    if (action != "complete-update" or saved.get("status") != "prepared"
            or any(saved.get(k) != v for k, v in identity.items())):
        raise ControlError("update identity or normal fallback changed")
    if manifest["source"] != target or status["mode"] != "disabled":
        raise ControlError("expected disabled target placement")
    command_verify(paths, live=True)
    verify_update_placement(paths, manifest)
    verify_update_health()
    # Some deployments already move the old controller state out of the way.
    # Otherwise archive only the exact disabled state observed at preparation.
    if state_path(paths).exists():
        if sha256_file(state_path(paths)) != saved["state_sha256"]:
            raise ControlError("controller state changed since preparation")
        paths.backup_root.mkdir(parents=True, exist_ok=True)
        archive = Path(tempfile.mkdtemp(prefix="previous-", dir=paths.backup_root))
        state_path(paths).rename(archive / STATE_NAME)
        status = command_status(paths)
    # Consume before activation. A failed activation must not be replayed.
    pending.unlink()
    restore = saved["previous_mode"] == "enabled" and saved.get("restore_cancelled", False) is False
    if restore:
        status = restore_after_update(paths, target)
    return dict(status, previous_mode=saved["previous_mode"], restored=restore, live_verified=True)


def add_paths(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--artifact-root", type=Path, default=DEFAULT_ARTIFACT_ROOT)
    parser.add_argument("--boot-root", type=Path, default=DEFAULT_BOOT_ROOT)
    parser.add_argument("--accepted-root", type=Path, default=DEFAULT_ACCEPTED_ROOT)
    parser.add_argument("--state-root", type=Path, default=DEFAULT_STATE_ROOT)
    parser.add_argument("--backup-root", type=Path, default=DEFAULT_BACKUP_ROOT)
    parser.add_argument("--model-path", type=Path, default=DEFAULT_MODEL_PATH)
    parser.add_argument("--kernel-release-path", type=Path, default=DEFAULT_KERNEL_RELEASE_PATH)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="build a canonical artifact manifest")
    build.add_argument("--payload-root", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    verify = commands.add_parser("verify", help="verify the package artifact and optionally live state")
    add_paths(verify)
    verify.add_argument("--live", action="store_true")
    status = commands.add_parser("status", help="report activation and kernel-match state")
    add_paths(status)
    for name in ("enable", "try-once"):
        command = commands.add_parser(name)
        add_paths(command)
        command.add_argument("--confirm-source", required=True)
        if name == "try-once":
            command.add_argument("--reboot", action="store_true")
    for name in ("prepare-update", "complete-update", "cancel-update"):
        command = commands.add_parser(name, help="phase of the verified early boot update")
        add_paths(command)
        command.add_argument("--confirm-source", required=True)
    disable = commands.add_parser("disable")
    add_paths(disable)
    disable.add_argument("--reason", default="operator")
    rollback = commands.add_parser("rollback")
    add_paths(rollback)
    guard = commands.add_parser("kernel-guard")
    add_paths(guard)
    guard.add_argument("--new-release", required=True)
    return result


def paths_from(args: argparse.Namespace) -> Paths:
    return Paths(
        artifact_root=args.artifact_root,
        boot_root=args.boot_root,
        accepted_root=args.accepted_root,
        state_root=args.state_root,
        backup_root=args.backup_root,
        model_path=args.model_path,
        kernel_release_path=args.kernel_release_path,
    )


def main() -> int:
    args = parser().parse_args()
    try:
        if args.command == "build":
            result = build_manifest(args.payload_root, args.output)
        else:
            paths = paths_from(args)
            if args.command == "verify":
                result = command_verify(paths, args.live)
            elif args.command == "status":
                result = command_status(paths)
            elif args.command == "enable":
                result = command_enable(paths, args.confirm_source)
            elif args.command == "try-once":
                result = command_try_once(paths, args.confirm_source, args.reboot)
            elif args.command in ("prepare-update", "complete-update", "cancel-update"):
                result = command_update(paths, args.command, args.confirm_source)
            elif args.command == "disable":
                result = command_disable(paths, args.reason)
            elif args.command == "rollback":
                result = command_rollback(paths)
            else:
                result = command_kernel_guard(paths, args.new_release)
    except (ControlError, OSError, subprocess.CalledProcessError, KeyError, TypeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
