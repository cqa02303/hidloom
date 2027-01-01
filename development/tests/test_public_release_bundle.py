#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src" / "scripts"))

from test_buildroot_compliance_bundle import make_compliance_fixture  # noqa: E402


def assert_tracked_executable(path: Path) -> None:
    assert path.is_file() and not path.is_symlink()
    relative = path.relative_to(ROOT).as_posix()
    staged = subprocess.run(
        ["git", "ls-files", "--stage", "--", relative],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    fields = staged.stdout.split()
    assert fields and fields[0] == "100755", staged.stdout
    if os.name != "nt":
        assert path.stat().st_mode & 0o111


def make_package(path: Path, package: str, version: str, depends: str | None = None) -> None:
    root = path.parent / f"root-{package}"
    control = root / "DEBIAN" / "control"
    control.parent.mkdir(parents=True)
    lines = [
        f"Package: {package}",
        f"Version: {version}",
        "Architecture: arm64",
        "Maintainer: HIDloom Test <test@localhost>",
        "Description: HIDloom release bundle fixture",
    ]
    if depends:
        lines.insert(4, f"Depends: {depends}")
    control.write_text("\n".join(lines) + "\n", encoding="utf-8")
    root.chmod(0o755)
    control.parent.chmod(0o755)
    control.chmod(0o644)
    subprocess.run(["dpkg-deb", "--build", str(root), str(path)], check=True, capture_output=True)


def write_export_json(export: Path, relative: str, payload: dict[str, object]) -> None:
    content = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode()
    (export / relative).write_bytes(content)
    manifest_path = export / "metadata/PUBLIC_EXPORT_MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entry = next(item for item in manifest["files"] if item["path"] == relative)
    entry["size"] = len(content)
    entry["sha256"] = hashlib.sha256(content).hexdigest()
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def unassign_public_identity_fixture(export: Path) -> None:
    # Exercise the unassigned guard independently of the live source allocation.
    # The assigned-ready cases below still use assign_public_identity().
    identity = json.loads((export / "config/policies/public-usb-identity.json").read_text(encoding="utf-8"))
    identity["assignment"]["status"] = "candidate-unassigned"
    identity["assignment"]["allocation_evidence"] = None
    identity["profiles"]["public_formal"]["status"] = "blocked-until-pid-codes-merge"
    identity["profiles"]["public_formal"]["public_release_allowed"] = False
    write_export_json(export, "config/policies/public-usb-identity.json", identity)


def assign_public_identity(export: Path) -> None:
    identity_path = export / "config/policies/public-usb-identity.json"
    identity = json.loads(identity_path.read_text(encoding="utf-8"))
    identity["assignment"]["status"] = "assigned"
    identity["assignment"]["allocation_evidence"] = {
        "merged_date": "2026-07-21",
        "merged_at": "2026-07-21T12:34:56Z",
        "upstream_commit": "1" * 40,
        "origin_head_ref": "refs/remotes/origin/master",
        "remote_head_commit": "1" * 40,
        "checkout_clean": True,
        "head_matches_origin_head": True,
        "origin_head_matches_remote_head": True,
        "pull_request_number": 1246,
        "pull_request_url": "https://github.com/pidcodes/pidcodes.github.com/pull/1246",
        "pull_request_head": "3b0358d721dfdaa66985b4aceebd1813cb6474a2",
        "merge_commit": "2" * 40,
        "merge_commit_reachable": True,
        "required_checks": {
            "HTML Proofer": "SUCCESS",
            "Python Validator": "SUCCESS",
        },
        "candidate_path": "1209/484C/index.md",
        "candidate_path_present": True,
        "owner_path": "org/cqa02303/index.md",
        "owner_path_present": True,
        "content_verified": True,
    }
    identity["profiles"]["public_formal"]["status"] = "assigned-ready"
    identity["profiles"]["public_formal"]["public_release_allowed"] = True
    write_export_json(export, "config/policies/public-usb-identity.json", identity)


def main() -> None:
    wrapper = ROOT / "development/packaging/build_zero2w_keyboard_release.sh"
    assert_tracked_executable(wrapper)
    wrapper_argument = (
        wrapper.relative_to(ROOT).as_posix() if os.name == "nt" else str(wrapper)
    )
    shell = "bash" if os.name == "nt" else "sh"
    syntax = subprocess.run(
        [shell, "-n", wrapper_argument],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert syntax.returncode == 0, syntax.stderr
    wrapper_help_command = (
        ["bash", wrapper_argument, "--help"]
        if os.name == "nt"
        else [str(wrapper), "--help"]
    )
    help_result = subprocess.run(
        wrapper_help_command,
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert help_result.returncode == 0, help_result.stderr
    for phrase in (
        "Raspberry Pi Zero 2 W",
        "--buildroot-output",
        "--provenance",
        "--touch-package-dir",
        "--touch-provenance",
        "--hardware-smoke-status",
        "--touch-hardware-smoke-status",
        "--touch-ready-seconds",
        "never creates tags",
    ):
        assert phrase in help_result.stdout, phrase
    publisher = ROOT / "development/packaging/publish_public_release_bundle.py"
    github_verifier = ROOT / "development/packaging/verify_github_public_release_bundle.py"
    for helper, phrases in (
        (publisher, ("guarded draft GitHub Release", "--output-plan", "--execute")),
        (github_verifier, ("deeply verify", "--bundle", "--tag")),
    ):
        assert_tracked_executable(helper)
        helper_help_command = (
            [sys.executable, str(helper), "--help"]
            if os.name == "nt"
            else [str(helper), "--help"]
        )
        help_result = subprocess.run(
            helper_help_command,
            capture_output=True,
            text=True,
        )
        assert help_result.returncode == 0, help_result.stderr
        for phrase in phrases:
            assert phrase in help_result.stdout, phrase
    module_spec = importlib.util.spec_from_file_location("publish_public_release_bundle", publisher)
    assert module_spec and module_spec.loader
    publisher_module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(publisher_module)
    original_which = publisher_module.shutil.which
    publisher_module.shutil.which = lambda command: f"/fixture/{command}"

    def fake_online_run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        if command[:3] == ["gh", "repo", "view"]:
            output = json.dumps(
                {"nameWithOwner": "cqa02303/hidloom", "visibility": "PUBLIC"}
            )
            return subprocess.CompletedProcess(command, 0, output, "")
        if command[:2] == ["gh", "api"] and "/commits/" in command[2]:
            return subprocess.CompletedProcess(command, 0, "a" * 40 + "\n", "")
        if command[:2] == ["gh", "api"] and "/releases/tags/" in command[2]:
            return subprocess.CompletedProcess(command, 1, "", "HTTP 404")
        if command[:2] == ["gh", "api"] and "/git/ref/tags/" in command[2]:
            return subprocess.CompletedProcess(command, 0, "{}\n", "")
        raise AssertionError(command)

    publisher_module.run = fake_online_run
    try:
        publisher_module.online_preflight(
            {
                "schema": "hidloom.public-release-publish-plan.v3",
                "ready": True,
                "repository": "cqa02303/hidloom",
                "source_commit": "b" * 40,
                "public_target": {"commit": "a" * 40},
                "tag": "vfixture",
            }
        )
    except SystemExit as error:
        assert str(error) == "Git tag already exists: vfixture"
    else:
        raise AssertionError("existing Git tag must block draft creation")
    publisher_module.shutil.which = original_which

    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp)
        export = workspace / "export"
        packages = workspace / "packages"
        release = workspace / "release"
        release_again = workspace / "release-again"
        release_with_provenance = workspace / "release-with-provenance"
        release_internal_ready = workspace / "release-internal-ready"
        release_with_touch = workspace / "release-with-touch"
        subprocess.run(
            ["python3", str(ROOT / "development/tools/public_export.py"), str(export), "--draft"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        )
        unassign_public_identity_fixture(export)
        (export / "development" / "build").mkdir(exist_ok=True)
        (export / "development" / "build" / "unlisted-build-output.bin").write_bytes(b"must not enter source archive")
        packages.mkdir()
        report = json.loads((export / "metadata/PUBLIC_EXPORT_REPORT.json").read_text(encoding="utf-8"))
        source_commit = report["source_provenance"]["base_commit"]
        package_version = f"0.0.1+git{source_commit[:12]}"
        core = packages / f"hidloom-core_{package_version}_arm64.deb"
        profile = packages / f"hidloom-profile-keyboard-ver1_{package_version}_arm64.deb"
        touch_profile = (
            packages
            / f"hidloom-profile-touch-waveshare-8.8_{package_version}_arm64.deb"
        )
        make_package(core, "hidloom-core", package_version)
        make_package(
            profile,
            "hidloom-profile-keyboard-ver1",
            package_version,
            f"hidloom-core (= {package_version})",
        )
        make_package(
            touch_profile,
            "hidloom-profile-touch-waveshare-8.8",
            package_version,
            f"hidloom-core (= {package_version})",
        )
        image = workspace / "sdcard.img"
        image.write_bytes(b"HIDloom M6 image fixture\n" * 32)
        compliance = make_compliance_fixture(workspace / "compliance", export)
        compliance_result = json.loads(
            subprocess.check_output(
                [
                    "python3",
                    str(export / "development" / "tools" / "buildroot_compliance_bundle.py"),
                    "verify",
                    str(compliance),
                    "--json",
                ],
                cwd=export,
                text=True,
            )
        )
        buildroot_source_path = export / "config" / "policies" / "buildroot-source.json"
        buildroot_source = json.loads(buildroot_source_path.read_text(encoding="utf-8"))
        buildroot_source["commit"] = compliance_result["buildroot_commit"]
        write_export_json(export, "config/policies/buildroot-source.json", buildroot_source)
        toolchain_path = export / "config/policies/buildroot-toolchain-evidence.json"
        toolchain = json.loads(toolchain_path.read_text(encoding="utf-8"))
        toolchain["version"] = compliance_result["bootlin_version"]
        write_export_json(export, "config/policies/buildroot-toolchain-evidence.json", toolchain)
        legal_path = export / "docs/ops/buildroot-m6-legal-summary.json"
        legal = json.loads(legal_path.read_text(encoding="utf-8"))
        legal["buildroot_source"]["commit"] = compliance_result["buildroot_commit"]
        legal["toolchain_evidence"]["version"] = compliance_result["bootlin_version"]
        write_export_json(export, "docs/ops/buildroot-m6-legal-summary.json", legal)

        command = [
            "python3",
            str(export / "development/tools/public_release_bundle.py"),
            "--source",
            str(export),
            "--image",
            str(image),
            "--allow-unverified-image",
            "--core-package",
            str(core),
            "--profile-package",
            str(profile),
            "--compliance-bundle",
            str(compliance),
            "--output",
            str(release),
            "--version",
            "0.1.0-test",
        ]
        created = subprocess.run(command, cwd=export, capture_output=True, text=True)
        assert created.returncode == 0, created.stdout + created.stderr
        manifest = json.loads((release / "RELEASE_MANIFEST.json").read_text(encoding="utf-8"))
        assert manifest["schema"] == "hidloom.public-release-bundle.v5"
        assert manifest["version"] == "0.1.0-test"
        assert manifest["hardware_smoke"]["status"] == "pending"
        assert manifest["hardware_smoke"]["device"] == "keyboard-ver1"
        assert manifest["touch_hardware_smoke"] is None
        assert manifest["network_boundary"] == {"offline": True, "wifi": False, "httpd": False}
        assert manifest["publication"] == {
            "ready": False,
            "blockers": [
                "public-usb-identity-not-assigned",
                "public-build-provenance-missing",
            ],
            "usb_assignment_status": "candidate-unassigned",
            "build_provenance": None,
            "touch_build_provenance": None,
        }
        assert manifest["release_channels"]["selected"] == "internal-rc"
        assert manifest["release_channels"]["selected_ready"] is False
        assert manifest["release_channels"]["statuses"]["source-public"]["ready"] is True
        assert manifest["release_channels"]["statuses"]["internal-rc"]["blockers"] == [
            "public-build-provenance-missing",
            "hardware-smoke-not-passed",
        ]
        assert manifest["release_channels"]["statuses"]["stable-public"]["blockers"] == [
            "public-usb-identity-not-assigned",
            "public-build-provenance-missing",
            "hardware-smoke-not-passed",
        ]
        assert not (release / "metadata").exists()
        for name in ("PUBLIC_EXPORT_MANIFEST.json", "PUBLIC_EXPORT_REPORT.json", "SBOM.cdx.json"):
            assert (release / name).read_bytes() == (export / "metadata" / name).read_bytes()
        assert manifest["buildroot"]["verification"] == "fixture-unverified"
        assert manifest["buildroot"]["compliance"]["schema"] == (
            "hidloom.buildroot-compliance-bundle.v1"
        )
        assert manifest["buildroot"]["compliance"]["binary_release_ready"] is True
        assert manifest["buildroot"]["compliance"]["resolved_release_blockers"] == [
            "bootlin-toolchain-compliance-not-bundled",
            "buildroot-source-not-bundled",
        ]
        assert {item["role"] for item in manifest["assets"]} >= {
            "corresponding-source",
            "buildroot-m6-raw-image",
            "buildroot-m6-zstd-image",
            "raspberry-pi-os-core-package",
            "raspberry-pi-os-keyboard-profile-package",
            "buildroot-compliance-source",
            "quickstart",
            "compliance",
        }
        notes = (release / "RELEASE_NOTES.md").read_text(encoding="utf-8")
        for phrase in (
            "Choose an Installation Method",
            "Raspberry Pi OS package",
            "Buildroot M6 image",
            "same apt transaction",
            "sha256sum -c SHA256SUMS",
            "QUICKSTART.md",
            f"sudo apt-get install -y ./{core.name} ./{profile.name}",
            "sudo hidloom-profile keyboard-ver1 --apply --backup --restart",
        ):
            assert phrase in notes, phrase
        source_archive = next(release.glob("*-source.tar.zst"))
        archive_files = subprocess.check_output(
            ["tar", "--zstd", "-tf", str(source_archive)], text=True
        ).splitlines()
        assert any(name.endswith("/development/tools/public_release_bundle.py") for name in archive_files)
        assert not any("unlisted-build-output.bin" in name for name in archive_files)
        subprocess.run(
            ["python3", str(export / "development/tools/public_release_bundle.py"), "--verify", str(release)],
            cwd=export,
            check=True,
            capture_output=True,
            text=True,
        )
        failed = subprocess.run(
            [
                "python3",
                str(export / "development/tools/public_release_bundle.py"),
                "--verify",
                str(release),
                "--require-hardware-pass",
            ],
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert failed.returncode != 0
        assert "keyboard hardware smoke is not recorded as pass" in failed.stderr
        publication_failed = subprocess.run(
            [
                "python3",
                str(export / "development/tools/public_release_bundle.py"),
                "--verify",
                str(release),
                "--require-publication-ready",
            ],
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert publication_failed.returncode != 0
        assert "public-usb-identity-not-assigned" in publication_failed.stderr
        internal_failed = subprocess.run(
            [
                "python3",
                str(export / "development/tools/public_release_bundle.py"),
                "--verify",
                str(release),
                "--require-channel-ready",
                "internal-rc",
            ],
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert internal_failed.returncode != 0
        assert "public-build-provenance-missing" in internal_failed.stderr

        build_provenance = workspace / "PUBLIC_BUILD_PROVENANCE.json"
        build_provenance.write_text(
            json.dumps(
                {
                    "schema": "hidloom.public-build-provenance.v2",
                    "ready": True,
                    "mode": "all",
                    "source": {"source_commit": source_commit},
                    "packages": {
                        "profile_id": "keyboard-ver1",
                        "version": package_version,
                        "artifacts": [
                            {
                                "role": "raspberry-pi-os-core-package",
                                "name": core.name,
                                "size": core.stat().st_size,
                                "sha256": hashlib.sha256(core.read_bytes()).hexdigest(),
                            },
                            {
                                "role": "raspberry-pi-os-device-profile-package",
                                "name": profile.name,
                                "size": profile.stat().st_size,
                                "sha256": hashlib.sha256(profile.read_bytes()).hexdigest(),
                            },
                        ],
                    },
                    "buildroot": {
                        "ready": True,
                        "mode": "image",
                        "image": {
                            "size": image.stat().st_size,
                            "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
                        },
                    },
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        provenance_command = list(command)
        provenance_command[provenance_command.index(str(release))] = str(
            release_with_provenance
        )
        provenance_command.extend(["--build-provenance", str(build_provenance)])
        provenance_created = subprocess.run(
            provenance_command,
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert provenance_created.returncode == 0, (
            provenance_created.stdout + provenance_created.stderr
        )
        provenance_manifest = json.loads(
            (release_with_provenance / "RELEASE_MANIFEST.json").read_text(encoding="utf-8")
        )
        assert provenance_manifest["publication"]["blockers"] == [
            "public-usb-identity-not-assigned"
        ]
        assert provenance_manifest["publication"]["build_provenance"]["path"] == (
            "PUBLIC_BUILD_PROVENANCE.json"
        )
        assert "public-build-provenance" in {
            item["role"] for item in provenance_manifest["assets"]
        }
        internal_ready_command = list(provenance_command)
        internal_ready_command[
            internal_ready_command.index(str(release_with_provenance))
        ] = str(release_internal_ready)
        internal_ready_command.extend(
            ["--hardware-smoke-status", "pass", "--usable-keyboard-seconds", "6.0"]
        )
        internal_ready_created = subprocess.run(
            internal_ready_command,
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert internal_ready_created.returncode == 0, (
            internal_ready_created.stdout + internal_ready_created.stderr
        )
        internal_ready_manifest = json.loads(
            (release_internal_ready / "RELEASE_MANIFEST.json").read_text(encoding="utf-8")
        )
        assert internal_ready_manifest["release_channels"]["selected"] == "internal-rc"
        assert internal_ready_manifest["release_channels"]["selected_ready"] is True
        assert internal_ready_manifest["release_channels"]["statuses"]["internal-rc"][
            "blockers"
        ] == []
        assert internal_ready_manifest["release_channels"]["statuses"]["stable-public"][
            "blockers"
        ] == ["public-usb-identity-not-assigned"]
        subprocess.run(
            [
                "python3",
                str(export / "development/tools/public_release_bundle.py"),
                "--verify",
                str(release_internal_ready),
                "--require-channel-ready",
                "internal-rc",
            ],
            cwd=export,
            check=True,
            capture_output=True,
            text=True,
        )

        touch_build_provenance = workspace / "PUBLIC_BUILD_PROVENANCE_TOUCH.json"
        touch_build_provenance.write_text(
            json.dumps(
                {
                    "schema": "hidloom.public-build-provenance.v2",
                    "ready": True,
                    "mode": "package",
                    "source": {"source_commit": source_commit},
                    "packages": {
                        "profile_id": "touch-waveshare-8.8",
                        "version": package_version,
                        "artifacts": [
                            {
                                "role": "raspberry-pi-os-device-profile-package",
                                "name": touch_profile.name,
                                "size": touch_profile.stat().st_size,
                                "sha256": hashlib.sha256(touch_profile.read_bytes()).hexdigest(),
                            }
                        ],
                    },
                    "buildroot": None,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        touch_command = list(provenance_command)
        touch_command[touch_command.index(str(release_with_provenance))] = str(
            release_with_touch
        )
        touch_command.extend(
            [
                "--touch-profile-package",
                str(touch_profile),
                "--touch-build-provenance",
                str(touch_build_provenance),
                "--hardware-smoke-status",
                "pass",
                "--usable-keyboard-seconds",
                "6.0",
            ]
        )
        touch_created = subprocess.run(
            touch_command,
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert touch_created.returncode == 0, touch_created.stdout + touch_created.stderr
        touch_manifest = json.loads(
            (release_with_touch / "RELEASE_MANIFEST.json").read_text(encoding="utf-8")
        )
        assert touch_manifest["packages"]["touch_profile"] == "touch-waveshare-8.8"
        assert touch_manifest["hardware_smoke"]["status"] == "pass"
        assert touch_manifest["touch_hardware_smoke"] == {
            "status": "pending",
            "device": "touch-waveshare-8.8",
            "touch_ready_seconds": None,
        }
        assert touch_manifest["publication"]["blockers"] == [
            "public-usb-identity-not-assigned"
        ]
        assert touch_manifest["release_channels"]["statuses"]["internal-rc"]["blockers"] == [
            "touch-hardware-smoke-not-passed"
        ]
        touch_roles = {item["role"] for item in touch_manifest["assets"]}
        assert "raspberry-pi-os-touch-profile-package" in touch_roles
        assert "touch-public-build-provenance" in touch_roles
        touch_notes = (release_with_touch / "RELEASE_NOTES.md").read_text(encoding="utf-8")
        assert "touch-waveshare-8.8 --apply --backup --restart" in touch_notes
        assert "Touch hardware smoke: `pending`" in touch_notes
        touch_hardware_failed = subprocess.run(
            [
                "python3",
                str(export / "development/tools/public_release_bundle.py"),
                "--verify",
                str(release_with_touch),
                "--require-hardware-pass",
            ],
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert touch_hardware_failed.returncode != 0
        assert "touch hardware smoke is not recorded as pass" in touch_hardware_failed.stderr

        local_verified = subprocess.run(
            [
                str(export / "development/packaging/verify_github_public_release_bundle.py"),
                "--bundle",
                str(release_with_touch),
            ],
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert local_verified.returncode == 0, local_verified.stdout + local_verified.stderr
        local_result = json.loads(local_verified.stdout)
        assert local_result["asset_count"] == len(list(release_with_touch.iterdir()))
        assert local_result["public_target_verification"] == "not-requested"
        assert local_result["hardware_smoke"]["status"] == "pass"
        assert local_result["touch_hardware_smoke"] == {
            "status": "pending",
            "device": "touch-waveshare-8.8",
            "touch_ready_seconds": None,
        }

        publish_plan = workspace / "PUBLIC_RELEASE_PUBLISH_PLAN.json"
        planned = subprocess.run(
            [
                str(export / "development/packaging/publish_public_release_bundle.py"),
                "--bundle",
                str(release_with_touch),
                "--output-plan",
                str(publish_plan),
            ],
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert planned.returncode == 0, planned.stdout + planned.stderr
        plan = json.loads(publish_plan.read_text(encoding="utf-8"))
        assert not plan["ready"]
        assert plan["release_channel"] == "internal-rc"
        assert "release-channel-not-stable-public" in plan["blockers"]
        assert "release-channel:public-usb-identity-not-assigned" in plan["blockers"]
        assert "release-channel:hardware-smoke-not-passed" not in plan["blockers"]
        assert "release-channel:touch-hardware-smoke-not-passed" in plan["blockers"]
        assert "dry-run only" in planned.stdout
        blocked_execute = subprocess.run(
            [
                str(export / "development/packaging/publish_public_release_bundle.py"),
                "--bundle",
                str(release_with_touch),
                "--execute",
                "--confirm",
                plan["confirmation"],
            ],
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert blocked_execute.returncode != 0
        assert "release blockers remain" in blocked_execute.stderr

        publishable = workspace / "publishable-release"
        original_identity = json.loads(
            (export / "config/policies/public-usb-identity.json").read_text(encoding="utf-8")
        )
        assign_public_identity(export)
        publishable_command = list(touch_command)
        publishable_command[publishable_command.index(str(release_with_touch))] = str(
            publishable
        )
        publishable_command.extend(
            [
                "--touch-hardware-smoke-status",
                "pass",
                "--touch-ready-seconds",
                "77.0",
                "--channel",
                "stable-public",
            ]
        )
        publishable_created = subprocess.run(
            publishable_command,
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert publishable_created.returncode == 0, (
            publishable_created.stdout + publishable_created.stderr
        )
        # The public export is committed into a genuinely independent history.
        # The private source SHA is deliberately absent from this object database.
        subprocess.run(["git", "init", "--quiet", str(export)], check=True)
        # This earlier archive-exclusion fixture is intentionally a local build output.
        (export / ".git/info/exclude").write_text("/development/build/unlisted-build-output.bin\n")
        for key, value in (("user.name", "Release fixture"), ("user.email", "fixture@localhost"),
                           ("core.autocrlf", "false")):
            subprocess.run(["git", "-C", str(export), "config", key, value], check=True)
        subprocess.run(["git", "-C", str(export), "remote", "add", "origin", "https://github.com/cqa02303/hidloom.git"], check=True)
        export_manifest = json.loads((export / "metadata/PUBLIC_EXPORT_MANIFEST.json").read_text())
        export_paths = ["metadata/PUBLIC_EXPORT_MANIFEST.json", *[entry["path"] for entry in export_manifest["files"]]]
        subprocess.run(["git", "-C", str(export), "add", "--", *export_paths], check=True)
        subprocess.run(["git", "-C", str(export), "commit", "--quiet", "-m", "Independent audited public export fixture"], check=True)
        public_commit = subprocess.check_output(["git", "-C", str(export), "rev-parse", "HEAD"], text=True).strip()
        assert public_commit != source_commit
        assert subprocess.run(["git", "-C", str(export), "cat-file", "-e", source_commit], capture_output=True).returncode != 0
        ready_plan_path = workspace / "READY_PUBLIC_PLAN.json"
        ready_planned = subprocess.run(
            [sys.executable, str(export / "development/packaging/publish_public_release_bundle.py"),
             "--bundle", str(publishable), "--tag", "vfixture", "--output-plan", str(ready_plan_path), "--require-ready"],
            cwd=export, capture_output=True, text=True,
        )
        assert ready_planned.returncode == 0, ready_planned.stdout + ready_planned.stderr
        ready_plan = json.loads(ready_plan_path.read_text())
        assert ready_plan["source_commit"] == source_commit
        assert ready_plan["public_target"]["commit"] == public_commit
        assert ready_plan["command"][ready_plan["command"].index("--target") + 1] == public_commit
        fake_bin = workspace / "fake-bin"
        fake_bin.mkdir()
        fake_gh = fake_bin / "gh"
        fake_gh.write_text(
            """#!/usr/bin/env python3
import json
import os
from pathlib import Path
import shutil
import sys

arguments = sys.argv[1:]
source = Path(os.environ["HIDLOOM_FAKE_RELEASE_DIR"])
if arguments[:2] == ["release", "view"]:
    print(json.dumps({
        "assets": [{"name": path.name} for path in sorted(source.iterdir()) if path.is_file()],
        "isDraft": True,
        "isPrerelease": True,
        "tagName": arguments[2],
        "targetCommitish": "fixture",
    }))
elif arguments[:2] == ["release", "download"]:
    destination = Path(arguments[arguments.index("--dir") + 1])
    destination.mkdir(parents=True, exist_ok=True)
    for path in source.iterdir():
        if path.is_file():
            shutil.copy2(path, destination / path.name)
elif arguments[0] == "api" and "/git/ref/tags/" in arguments[1]:
    print(json.dumps({"ref": "refs/tags/vfixture", "object": {
        "type": "commit", "sha": os.environ["HIDLOOM_FAKE_PUBLIC_COMMIT"]}}))
else:
    raise SystemExit(f"unsupported fake gh command: {arguments}")
""",
            encoding="utf-8",
        )
        fake_gh.chmod(0o755)
        fake_git = fake_bin / "git"
        fake_git.write_text("""#!/usr/bin/env python3
import os
import subprocess
import sys
args = sys.argv[1:]
if "fetch" in args:
    assert args[-2] == "https://github.com/cqa02303/hidloom.git", args
    assert args[-1] == os.environ["HIDLOOM_FAKE_PUBLIC_COMMIT"], args
    args[-2] = os.environ["HIDLOOM_FAKE_PUBLIC_CHECKOUT"]
raise SystemExit(subprocess.call([os.environ["HIDLOOM_REAL_GIT"], *args]))
""", encoding="utf-8")
        fake_git.chmod(0o755)
        downloaded = workspace / "downloaded-release"
        environment = dict(os.environ)
        environment["PATH"] = f"{fake_bin}:{environment['PATH']}"
        environment["HIDLOOM_FAKE_RELEASE_DIR"] = str(publishable)
        environment["HIDLOOM_FAKE_PUBLIC_COMMIT"] = public_commit
        environment["HIDLOOM_FAKE_PUBLIC_CHECKOUT"] = str(export)
        environment["HIDLOOM_REAL_GIT"] = shutil.which("git") or "git"
        remote_verified = subprocess.run(
            [
                str(export / "development/packaging/verify_github_public_release_bundle.py"),
                "--tag",
                "vfixture",
                "--repository",
                "cqa02303/hidloom",
                "--dir",
                str(downloaded),
                "--expected-plan",
                str(ready_plan_path),
            ],
            cwd=export,
            env=environment,
            capture_output=True,
            text=True,
        )
        assert remote_verified.returncode == 0, remote_verified.stdout + remote_verified.stderr
        remote_result = json.loads(remote_verified.stdout)
        assert remote_result["repository"] == "cqa02303/hidloom"
        assert remote_result["tag"] == "vfixture"
        assert remote_result["asset_count"] == len(list(publishable.iterdir()))
        assert remote_result["hardware_smoke"]["status"] == "pass"
        assert remote_result["touch_hardware_smoke"]["status"] == "pass"
        assert remote_result["release_channel"]["selected"] == "stable-public"
        assert remote_result["public_target_verification"] == "passed"
        assert remote_result["public_target"]["commit"] == public_commit
        assert remote_result["source_commit"] == source_commit
        write_export_json(export, "config/policies/public-usb-identity.json", original_identity)

        mismatched_provenance = json.loads(build_provenance.read_text(encoding="utf-8"))
        mismatched_provenance["buildroot"]["image"]["sha256"] = "0" * 64
        build_provenance.write_text(
            json.dumps(mismatched_provenance, indent=2) + "\n",
            encoding="utf-8",
        )
        mismatched_provenance_command = list(provenance_command)
        mismatched_provenance_command[
            mismatched_provenance_command.index(str(release_with_provenance))
        ] = str(workspace / "mismatched-provenance")
        mismatched_provenance_result = subprocess.run(
            mismatched_provenance_command,
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert mismatched_provenance_result.returncode != 0
        assert "does not match the keyboard/M6 artifacts" in mismatched_provenance_result.stderr

        mismatched_toolchain = dict(toolchain)
        mismatched_toolchain["version"] = "mismatched-toolchain"
        write_export_json(
            export,
            "config/policies/buildroot-toolchain-evidence.json",
            mismatched_toolchain,
        )
        mismatched_command = list(command)
        mismatched_command[mismatched_command.index(str(release))] = str(
            workspace / "mismatched-toolchain"
        )
        mismatched = subprocess.run(
            mismatched_command,
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert mismatched.returncode != 0
        assert "compliance toolchain does not match" in mismatched.stderr
        write_export_json(export, "config/policies/buildroot-toolchain-evidence.json", toolchain)

        invalid_pass = list(command)
        invalid_pass.extend(["--hardware-smoke-status", "pass"])
        invalid_pass[invalid_pass.index(str(release))] = str(workspace / "invalid-pass")
        invalid = subprocess.run(
            invalid_pass,
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert invalid.returncode != 0
        assert "hardware pass requires a positive usable-keyboard measurement" in invalid.stderr

        invalid_touch_pass = list(touch_command)
        invalid_touch_pass.extend(["--touch-hardware-smoke-status", "pass"])
        invalid_touch_pass[invalid_touch_pass.index(str(release_with_touch))] = str(
            workspace / "invalid-touch-pass"
        )
        invalid_touch = subprocess.run(
            invalid_touch_pass,
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert invalid_touch.returncode != 0
        assert "touch hardware pass requires a positive touch-ready measurement" in (
            invalid_touch.stderr
        )

        repeat_command = list(command)
        repeat_command[repeat_command.index(str(release))] = str(release_again)
        subprocess.run(repeat_command, cwd=export, check=True, capture_output=True, text=True)
        for pattern in ("*-source.tar.zst", "*-buildroot-m6.img.zst"):
            assert next(release.glob(pattern)).read_bytes() == next(release_again.glob(pattern)).read_bytes()

        with (release / "RELEASE_NOTES.md").open("a", encoding="utf-8") as stream:
            stream.write("tampered\n")
        tampered = subprocess.run(
            ["python3", str(export / "development/tools/public_release_bundle.py"), "--verify", str(release)],
            cwd=export,
            capture_output=True,
            text=True,
        )
        assert tampered.returncode != 0
        assert "checksum mismatch" in tampered.stderr

    print("ok: public release candidate bundle and hardware gate")


if __name__ == "__main__":
    main()
