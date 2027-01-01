#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "development/tools/rpi_os_early_boot_control.py"
SPEC = importlib.util.spec_from_file_location("rpi_os_early_boot_control", TOOL)
assert SPEC and SPEC.loader
control = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = control
SPEC.loader.exec_module(control)


SOURCE = "3e7ab2b101fc5f7d102a640ae2b74c60c0146426"
RELEASE = "6.18.34+rpt-rpi-v8"
MODEL = "Raspberry Pi Zero 2 W Rev 1.0"


def write(path: Path, data: bytes) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {
        "path": path.name,
        "role": "fixture",
        "size": len(data),
        "sha256": control.sha256_file(path),
    }


def fixture(root: Path) -> control.Paths:
    artifact = root / "artifact"
    boot = root / "boot"
    accepted = root / "accepted-live"
    state = root / "state"
    backup = root / "backup"
    model_path = root / "model"
    release_path = root / "release"
    model_path.write_bytes((MODEL + "\x00").encode())
    release_path.write_text(RELEASE + "\n", encoding="utf-8")

    normal_data = {
        "config": ("config.txt", b"normal-config\n", "normal_config"),
        "cmdline": ("cmdline.txt", b"root=fixture\n", "normal_cmdline"),
        "kernel": ("kernel8.img", b"normal-kernel", "normal_kernel"),
        "initramfs": ("initramfs8", b"normal-initramfs", "normal_initramfs"),
    }
    normal = {}
    for key, (name, data, role) in normal_data.items():
        record = write(boot / name, data)
        record["role"] = role
        normal[key] = record

    boot_payload = {
        "tryboot.txt": (b"enabled-config\n", "tryboot_config"),
        "cmdline-hidloom-e1.txt": (b"root=fixture hidloom.early=e1\n", "alternate_cmdline"),
        "kernel8-hidloom-e3.img": (b"alternate-kernel", "alternate_kernel"),
        "hidloom-e3.img": (b"alternate-initramfs", "alternate_initramfs"),
    }
    boot_records = []
    for name, (data, role) in boot_payload.items():
        record = write(artifact / "boot" / name, data)
        record["role"] = role
        boot_records.append(record)
    accepted_record = write(artifact / "accepted" / control.ACCEPTED_NAME, b'{"schema":"accepted"}\n')
    accepted_record["role"] = "accepted_e1_manifest"
    receipt = {
        "schema": control.RECEIPT_SCHEMA,
        "status": "installed-disabled",
        "source": SOURCE,
        "kernel_release": RELEASE,
        "model": MODEL,
        "placement_sha256": "a" * 64,
        "normal_boot_inputs": normal,
        "installed": {
            "boot_files": sorted(boot_records, key=lambda item: item["path"]),
            "accepted_manifest": accepted_record,
        },
        "activation": {
            "default_boot_modified": False,
            "one_shot_requested": False,
            "reboot_requested": False,
            "tryboot_published_last": True,
        },
    }
    (artifact / "receipt.json").write_bytes(control.canonical_bytes(receipt))
    control.build_manifest(artifact, artifact / control.MANIFEST_NAME)
    return control.Paths(artifact, boot, accepted, state, backup, model_path, release_path, update_root=root / "run")


TARGET = "d" * 40


def update_fixture(root: Path) -> control.Paths:
    from dataclasses import replace

    paths = fixture(root)
    (root / "boot-id").write_text("fixture-boot-id")
    return replace(paths, boot_id_path=root / "boot-id")


def install_update(paths: control.Paths, *, retire: bool = True) -> None:
    # Model the separate removal, install-disabled placement and new package.
    if retire and control.state_path(paths).exists():
        control.state_path(paths).rename(paths.backup_root / "retired.json")
    artifact = paths.artifact_root
    receipt = json.loads((artifact / "receipt.json").read_bytes())
    receipt["source"] = TARGET
    receipt["placement_sha256"] = "b" * 64
    for record in receipt["installed"]["boot_files"]:
        data = b"new-" + (artifact / "boot" / record["path"]).read_bytes()
        role = record["role"]
        record.update(write(artifact / "boot" / record["path"], data), role=role)
        write(paths.boot_root / record["path"], data)
    write(paths.accepted_root / control.ACCEPTED_NAME, (artifact / "accepted" / control.ACCEPTED_NAME).read_bytes())
    (artifact / "receipt.json").write_bytes(control.canonical_bytes(receipt))
    control.build_manifest(artifact, artifact / control.MANIFEST_NAME)
    assert control.command_status(paths)["mode"] == "disabled"


def expect_failure(fn, *args) -> None:
    try:
        fn(*args)
    except (control.ControlError, OSError):
        return
    raise AssertionError(f"unexpected success: {fn.__name__}")


def test_update() -> None:
    prepare, complete, cancel = "prepare-update", "complete-update", "cancel-update"
    update = control.command_update
    with patch.object(control, "verify_update_packages"), patch.object(control, "verify_update_health") as health, \
            patch.object(control.subprocess, "run", side_effect=AssertionError("unexpected device command")):
        for mode, retire in (("enabled", True), ("enabled", False), ("disabled", True), ("disabled", False)):
            with tempfile.TemporaryDirectory() as directory:
                paths = update_fixture(Path(directory))
                control.command_enable(paths, SOURCE)
                if mode == "disabled":
                    control.command_disable(paths, "operator")
                expect_failure(update, paths, complete, TARGET)
                assert update(paths, prepare, TARGET)["previous_mode"] == mode
                assert (paths.boot_root / "config.txt").read_bytes() == b"normal-config\n"
                expect_failure(update, paths, prepare, TARGET)
                expect_failure(update, paths, complete, TARGET)  # still old package
                install_update(paths, retire=retire)
                # An ordinary verify or status after a package change is read-only.
                assert control.command_verify(paths, True)["live_verified"]
                assert control.command_status(paths)["mode"] == "disabled"
                expect_failure(update, paths, complete, SOURCE)
                result = update(paths, complete, TARGET)
                assert result["restored"] is (mode == "enabled")
                assert result["mode"] == mode and result["kernel_match"]
                assert not result["reboot_requested"] and not result["one_shot_requested"]
                expected = b"new-enabled-config\n" if mode == "enabled" else b"normal-config\n"
                assert (paths.boot_root / "config.txt").read_bytes() == expected
                expect_failure(update, paths, complete, TARGET)  # consumed
                if mode == "enabled":
                    assert control.command_disable(paths, "test")["restored"]
                    assert (paths.boot_root / "config.txt").read_bytes() == b"normal-config\n"

        # A new package can have no controller state at all. An explicit
        # disable must still veto restoration, even if the old state is retired.
        for after_install in (True, False):
            with tempfile.TemporaryDirectory() as directory:
                paths = update_fixture(Path(directory))
                control.command_enable(paths, SOURCE)
                update(paths, prepare, TARGET)
                if after_install:
                    install_update(paths)
                    assert not control.state_path(paths).exists()
                with control.update_lock(paths):
                    expect_failure(control.command_disable, paths, "operator")
                assert control.command_disable(paths, "operator")["mode"] == "disabled"
                if not after_install:
                    install_update(paths)
                with patch.object(control, "command_enable", side_effect=AssertionError("manual disable lost")):
                    result = update(paths, complete, TARGET)
                assert result["previous_mode"] == "enabled" and not result["restored"]
                assert result["mode"] == "disabled" and result["live_verified"]
                assert (paths.boot_root / "config.txt").read_bytes() == b"normal-config\n"
                expect_failure(update, paths, complete, TARGET)

        with tempfile.TemporaryDirectory() as directory:
            paths = update_fixture(Path(directory))
            control.command_try_once(paths, SOURCE, False)
            expect_failure(update, paths, prepare, TARGET)
            assert control.command_status(paths)["one_shot_requested"]

        with tempfile.TemporaryDirectory() as directory:
            paths = update_fixture(Path(directory))
            assert update(paths, prepare, TARGET)["previous_mode"] == "disabled"
            install_update(paths)
            assert update(paths, complete, TARGET)["restored"] is False

        with tempfile.TemporaryDirectory() as directory:
            paths = update_fixture(Path(directory))
            control.command_enable(paths, SOURCE)
            with patch.object(control, "disable_locked", side_effect=OSError("interrupted prepare")):
                expect_failure(update, paths, prepare, TARGET)
            assert control.command_status(paths)["mode"] == "enabled"
            control.command_disable(paths, "manual-recovery")
            install_update(paths)
            expect_failure(update, paths, complete, TARGET)
            update(paths, cancel, TARGET)

        for fault in ("cancel", "boot", "kernel", "fallback", "state", "config", "payload", "accepted", "package", "health", "publish"):
            with tempfile.TemporaryDirectory() as directory:
                paths = update_fixture(Path(directory))
                control.command_enable(paths, SOURCE)
                update(paths, prepare, TARGET)
                install_update(paths)
                config = paths.boot_root / "config.txt"
                if fault == "cancel":
                    update(paths, cancel, TARGET)
                elif fault == "boot":
                    paths.boot_id_path.write_text("another-boot")
                elif fault == "kernel":
                    paths.kernel_release_path.write_text("different-release")
                elif fault == "fallback":
                    # A regenerated, internally consistent receipt must not hide fallback drift.
                    root = paths.artifact_root
                    receipt = json.loads((root / "receipt.json").read_bytes())
                    receipt["normal_boot_inputs"]["kernel"] = write(paths.boot_root / "kernel8.img", b"changed")
                    (root / "receipt.json").write_bytes(control.canonical_bytes(receipt))
                    control.build_manifest(root, root / control.MANIFEST_NAME)
                    assert control.command_verify(paths, True)["live_verified"]
                elif fault == "state":
                    control.command_enable(paths, TARGET)
                    control.command_disable(paths, "operator")
                elif fault == "config":
                    config.write_bytes(b"unrelated edit")
                elif fault == "payload":
                    (paths.boot_root / "hidloom-e3.img").write_bytes(b"broken")
                elif fault == "accepted":
                    (paths.accepted_root / control.ACCEPTED_NAME).write_bytes(b"broken")
                elif fault == "package":
                    (paths.artifact_root / "boot/tryboot.txt").write_bytes(b"broken")
                elif fault == "health":
                    health.side_effect = control.ControlError("unhealthy")
                if fault == "publish":
                    real_save = control.save_state

                    def fail_publication(current, state):
                        if state["status"] == "enabled":
                            assert config.read_bytes() == b"new-enabled-config\n"
                            raise OSError("write failed after config publication")
                        real_save(current, state)

                    with patch.object(control, "save_state", fail_publication):
                        expect_failure(update, paths, complete, TARGET)
                else:
                    expect_failure(update, paths, complete, TARGET)
                health.side_effect = None
                assert config.read_bytes() == (b"unrelated edit" if fault == "config" else b"normal-config\n"), fault


def test_update_packages() -> None:
    names = ("hidloom-core", "hidloom-profile-keyboard-ver1", "hidloom-early-boot")
    records = [f"{n} installed arm64 1+git{TARGET[:9]}" for n in names]
    expected = {"source": TARGET, "profile": "keyboard-ver1"}
    bundle = {"git_sha": TARGET[:9], "dirty_worktree_ignored": False}

    with patch.object(control.subprocess, "check_output") as query, patch.object(control, "read_json") as read:
        query.return_value = "\n".join(records)
        read.side_effect = [{"id": "keyboard-ver1"}, bundle]
        control.verify_update_packages(expected)
        for changed in (records[:-1], [*records[:2], records[-1] + "0"], [records[0].replace("arm64", "armhf"), *records[1:]]):
            query.return_value = "\n".join(changed)
            expect_failure(control.verify_update_packages, expected)
        query.return_value = "\n".join(records)
        for profile, data in (("other", bundle), ("keyboard-ver1", dict(bundle, git_sha=SOURCE[:9])),
                              ("keyboard-ver1", dict(bundle, dirty_worktree_ignored=True))):
            read.side_effect = [{"id": profile}, data]
            expect_failure(control.verify_update_packages, expected)


def test_update_health() -> None:
    def query(command, **kwargs):
        if command[0] == "dpkg" or command[1] == "--failed":
            return b""
        if command[1] == "is-active":
            return "active\n" * len(command[2:])
        assert command[1] == "show" and "MainPID" in command
        return b"123\n"

    # uidd.status.v1 has no pid. Check its owner, JSON and listening sink.
    data = {
        "matrixd": {"process": True, "pid": 123, "gpio_ready": True, "logic_socket": {"connected": True}},
        "hidloom-hidd": {"process": True, "pid": 123, "socket": {"listening": True}},
        "hidloom-logicd-core": {"process": True, "pid": 123, "output_enabled": True},
        "hidloom-outputd": {"process": True, "pid": 123},
        "hidloom-uidd": {"process": True, "socket": {"listening": True}, "uinput": {"open": True}},
    }
    with patch.object(control.subprocess, "check_output", side_effect=query), \
            patch.object(control, "read_json", side_effect=lambda path, name: data[name]), \
            patch.object(Path, "samefile", return_value=True), patch.object(control, "verify_update_api") as api:
        control.verify_update_health()
        api.assert_called_once()
        for name, changed in [
            ("matrixd", {"logic_socket": {"connected": False}}),
            ("hidloom-uidd", {"uinput": {"open": False}}),
            ("hidloom-hidd", {"pid": 456}),
            ("hidloom-logicd-core", {"output_enabled": False}),
            ("hidloom-outputd", {"process": False}),
        ]:
            with patch.dict(data[name], changed):
                expect_failure(control.verify_update_health)
        api.assert_called_once()

    with patch.object(Path, "exists", return_value=False), patch("ssl.create_default_context"), \
            patch("http.client.HTTPSConnection") as connection:
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"hid_broker":{"broker_ready":true}}'
        control.verify_update_api()
        response.status = 401
        expect_failure(control.verify_update_api)
        response.status = 200
        response.read.return_value = b'{"hid_broker":{"broker_ready":false}}'
        expect_failure(control.verify_update_api)


def test_update_wrapper() -> None:
    import shutil
    import subprocess

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        package = root / "development/packaging"
        package.mkdir(parents=True)
        wrapper = package / "update_early_boot.sh"
        shutil.copy2(ROOT / "development/packaging" / wrapper.name, wrapper)
        controller = package.parent / "tools" / "rpi_os_early_boot_control.py"
        controller.parent.mkdir()
        controller.write_text("fixture controller\n")
        host, target = "pi@example.invalid", "b" * 40
        log = root / "events"
        env = dict(os.environ, PATH=f"{root}:{os.environ['PATH']}", LOG=str(log), TARGET=target, HOST=host)
        for path, check in [
            (root / "ssh", r'''
case " $* " in
    *reboot*|*--smoke*) exit 91 ;;
    *" $HOST "*" prepare-update --confirm-source $TARGET "*) step=prepare ;;
    *" $HOST "*" complete-update --confirm-source $TARGET "*) step=complete ;;
    *" $HOST "*" cancel-update --confirm-source $TARGET "*) step=cancel ;;
    *) exit 92 ;;
esac
[ "$(cat)" = "fixture controller" ] || exit 93
'''),
            (package / "deploy_deb_verify.sh", '''
[ "$*" = "--host $HOST --profile keyboard-ver1" ] || exit 94
step=verify
'''),
            (root / "install", '''
[ "$#" -eq 1 ] && [ "$1" = 'one argument; exit 95' ] || exit 96
step=install
'''),
        ]:
            path.write_text('#!/bin/sh\nset -eu\n' + check + 'echo "$step" >> "$LOG"\n[ "$step" != "$FAIL" ]\n')
            path.chmod(0o755)

        def invoke(action, *, fail="", remote=host, sha=target):
            log.write_text("")
            args = [str(wrapper), action, "--host", remote, "--confirm-source", sha]
            if action == "run":
                args += ["--", str(root / "install"), "one argument; exit 95"]
            result = subprocess.run(args, env=dict(env, FAIL=fail), capture_output=True, text=True, timeout=10)
            return result.returncode == 0, log.read_text().splitlines()

        steps = ["prepare", "install", "verify", "complete"]
        assert invoke("run") == (True, steps)
        for index, step in enumerate(steps):
            assert invoke("run", fail=step) == (False, steps[:index + 1])
        assert invoke("prepare") == (True, ["prepare"])
        assert invoke("complete") == (True, ["verify", "complete"])
        assert invoke("cancel") == (True, ["cancel"])
        assert invoke("run", sha=target[:9]) == (False, [])
        assert invoke("run", remote="-oProxyCommand=bad") == (False, [])


def main() -> None:
    old = os.environ.get("HIDLOOM_EARLY_BOOT_TEST_ROOT")
    os.environ["HIDLOOM_EARLY_BOOT_TEST_ROOT"] = "1"
    try:
        test_update_wrapper()
        test_update_health()
        test_update_packages()
        test_update()
        with tempfile.TemporaryDirectory() as directory:
            paths = fixture(Path(directory))
            verified = control.command_verify(paths, live=True)
            assert verified["live_verified"] is True
            assert control.command_status(paths)["mode"] == "disabled"

            try:
                control.command_enable(paths, "0" * 40)
            except control.ControlError as exc:
                assert "confirm-source" in str(exc)
            else:
                raise AssertionError("wrong source confirmation was accepted")

            enabled = control.command_enable(paths, SOURCE)
            assert enabled["mode"] == "enabled"
            assert (paths.boot_root / "config.txt").read_bytes() == b"enabled-config\n"
            state = control.load_state(paths)
            assert state and all(state["created"].values())

            disabled = control.command_disable(paths, "test")
            assert disabled["mode"] == "disabled"
            assert disabled["restored"] is True
            assert (paths.boot_root / "config.txt").read_bytes() == b"normal-config\n"

            one_shot = control.command_try_once(paths, SOURCE, False)
            assert one_shot["one_shot_requested"] is True
            assert one_shot["mode"] == "disabled"
            with patch.object(control.os, "sync"), patch.object(control.subprocess, "run") as reboot:
                control.command_try_once(paths, SOURCE, True)
                reboot.assert_called_once_with(["/usr/sbin/reboot", "0 tryboot"], check=True)

            control.command_enable(paths, SOURCE)
            assert control.command_status(paths)["one_shot_requested"] is False
            guard = control.command_kernel_guard(paths, "different-kernel")
            assert guard["action"] == "disabled"
            assert control.command_status(paths)["mode"] == "disabled"

            rollback = control.command_rollback(paths)
            assert rollback["mode"] == "disabled"
            assert len(rollback["removed"]) == 5
            assert (paths.boot_root / "config.txt").read_bytes() == b"normal-config\n"

        with tempfile.TemporaryDirectory() as directory:
            paths = fixture(Path(directory))
            control.command_enable(paths, SOURCE)
            (paths.boot_root / "config.txt").write_text("drift\n", encoding="utf-8")
            try:
                control.command_disable(paths, "test-drift")
            except control.ControlError as exc:
                assert "neither pinned enabled" in str(exc)
            else:
                raise AssertionError("unknown config drift was overwritten")

        with tempfile.TemporaryDirectory() as directory:
            paths = fixture(Path(directory))
            manifest = control.load_manifest(paths)
            target = paths.artifact_root / "boot" / manifest["boot_files"][0]["path"]
            target.write_bytes(b"tampered")
            try:
                control.command_verify(paths, live=False)
            except control.ControlError as exc:
                assert "differs from the pinned artifact" in str(exc)
            else:
                raise AssertionError("tampered artifact was accepted")

        with tempfile.TemporaryDirectory() as directory:
            paths = fixture(Path(directory))
            original_disk_usage = control.shutil.disk_usage
            control.shutil.disk_usage = lambda _path: type("Usage", (), {"free": 0})()
            try:
                control.command_enable(paths, SOURCE)
            except control.ControlError as exc:
                assert "insufficient free space" in str(exc)
                assert not (paths.boot_root / "tryboot.txt").exists()
                assert not control.state_path(paths).exists()
            else:
                raise AssertionError("insufficient free space was accepted")
            finally:
                control.shutil.disk_usage = original_disk_usage

        with tempfile.TemporaryDirectory() as directory:
            paths = fixture(Path(directory))
            (paths.boot_root / "config.txt").write_text("fresh-drift\n", encoding="utf-8")
            try:
                control.command_enable(paths, SOURCE)
            except control.ControlError as exc:
                assert "normal config" in str(exc)
                assert not (paths.boot_root / "tryboot.txt").exists()
                assert not control.state_path(paths).exists()
            else:
                raise AssertionError("fresh config drift was accepted")

        with tempfile.TemporaryDirectory() as directory:
            paths = fixture(Path(directory))
            manifest = control.load_manifest(paths)
            for record in manifest["boot_files"]:
                source = paths.artifact_root / "boot" / record["path"]
                (paths.boot_root / record["path"]).write_bytes(source.read_bytes())
            accepted = manifest["accepted_manifest"]
            paths.accepted_root.mkdir(parents=True)
            (paths.accepted_root / accepted["path"]).write_bytes(
                (paths.artifact_root / "accepted" / accepted["path"]).read_bytes()
            )
            original_disk_usage = control.shutil.disk_usage
            control.shutil.disk_usage = lambda _path: type("Usage", (), {"free": 0})()
            try:
                control.command_enable(paths, SOURCE)
            except control.ControlError as exc:
                assert "insufficient free space" in str(exc)
                assert not control.state_path(paths).exists()
            else:
                raise AssertionError("preexisting payload bypassed the boot reserve")
            finally:
                control.shutil.disk_usage = original_disk_usage
    finally:
        if old is None:
            os.environ.pop("HIDLOOM_EARLY_BOOT_TEST_ROOT", None)
        else:
            os.environ["HIDLOOM_EARLY_BOOT_TEST_ROOT"] = old
    print("ok: Raspberry Pi OS early boot package controller")


if __name__ == "__main__":
    main()
