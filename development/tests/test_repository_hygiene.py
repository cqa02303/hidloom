#!/usr/bin/env python3
"""Regression tests for tracked repository artifact hygiene."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "development" / "tools" / "repository_hygiene.py"
CONFIG = ROOT / "config" / "policies" / "repository-hygiene.json"
sys.path.insert(0, str(ROOT / "development" / "tools"))

from public_export import CANONICAL_GENERATED_OUTPUT_FILES  # noqa: E402
from repository_hygiene import PUBLIC_MANIFEST, portable_path_findings, tracked_files  # noqa: E402


def run(
    root: Path,
    *,
    check: bool,
    config: Path = CONFIG,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["python3", str(TOOL), "--root", str(root), "--config", str(config)],
        check=check,
        capture_output=True,
        text=True,
    )


def write(path: Path, content: bytes | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if content is None:
        content = f"fixture:{path.as_posix()}\n".encode()
    path.write_bytes(content)


def check_root_layout() -> None:
    tracked, _, inventory = tracked_files(ROOT)
    paths = set(tracked)
    groups = {"config", "development", "docs", "hardware", "src"}
    directories = {path.split("/", 1)[0] for path in paths if "/" in path}
    root_files = {path for path in paths if "/" not in path}
    expected_dirs = groups | {".cargo", ".github"}
    expected_files = {
        ".gitattributes", ".gitignore", "LICENSE", "Makefile", "README.md",
        "setup_fresh_rpi.sh", "setup_usb_gadget.sh",
    }
    if PUBLIC_MANIFEST in paths:
        expected_dirs.add("metadata")
        metadata = {path for path in paths if path.startswith("metadata/")}
        assert metadata == CANONICAL_GENERATED_OUTPUT_FILES, metadata ^ CANONICAL_GENERATED_OUTPUT_FILES
        assert not any(path.startswith("development/diagnostics/codex_tasks/") for path in paths)
    else:
        expected_dirs.add(".codex")
        expected_files.add("AGENTS.md")
    assert directories == expected_dirs, (inventory, directories ^ expected_dirs)
    assert root_files == expected_files, (inventory, root_files ^ expected_files)
    assert {f"{group}/README.md" for group in groups} <= paths


def main() -> None:
    check_root_layout()
    current = run(ROOT, check=True)
    assert "ok: repository hygiene" in current.stdout
    attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
    assert attributes == [
        "* text=auto eol=lf",
        "",
        "*.f3d binary",
        "*.ico binary",
        "*.jpg binary",
        "*.jpeg binary",
        "*.pdf binary",
        "*.png binary",
    ]
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    assert config["schema"] == "hidloom.repository-hygiene.v5"
    assert config["duplicate_file_threshold_bytes"] == 1
    allow_groups = config["duplicate_file_allow_groups"]
    assert len(allow_groups) == 10
    assert [tuple(item["paths"]) for item in allow_groups] == sorted(
        tuple(item["paths"]) for item in allow_groups
    )
    for item in allow_groups:
        paths = [ROOT / relative for relative in item["paths"]]
        assert all(path.is_file() for path in paths)
        if (ROOT / ".git").exists():
            contents = {
                subprocess.check_output(
                    ["git", "hash-object", path.relative_to(ROOT).as_posix()],
                    cwd=ROOT,
                    text=True,
                    encoding="utf-8",
                ).strip()
                for path in paths
            }
        else:
            contents = {path.read_bytes() for path in paths}
        assert len(contents) == 1
        assert item["reason"].strip()
    policy = config["portable_path_policy"]
    direct_findings = portable_path_findings(
        ["docs/" + "x" * 256, "docs/COM¹.txt", "docs/\udcff.txt"],
        policy,
    )
    assert any("maximum is 255" in item.detail for item in direct_findings)
    assert any("reserved on Windows/Git" in item.detail for item in direct_findings)
    assert any("not valid Unicode" in item.detail for item in direct_findings)
    cross_platform_findings = portable_path_findings(
        [
            "Portable/README.md",
            "portable/other.md",
            "docs/CON.txt",
            "docs/bad:name.txt",
            "docs/trailing.",
            "docs/cafe\u0301.md",
        ],
        policy,
    )
    assert any(item.kind == "portable_path_collision" for item in cross_platform_findings)
    assert any("reserved on Windows/Git" in item.detail for item in cross_platform_findings)
    assert any("invalid code point" in item.detail for item in cross_platform_findings)
    assert any("Windows-trimmed character" in item.detail for item in cross_platform_findings)
    assert any("not NFC-normalized" in item.detail for item in cross_platform_findings)

    with tempfile.TemporaryDirectory() as tmp:
        fixture = Path(tmp) / "\u691c\u8a3c" / "fixture"
        fixture.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(fixture)], check=True)
        write(fixture / "src" / "main.py")
        for dirname in ("inbox", "running", "done", "failed"):
            write(fixture / "development" / "diagnostics" / "codex_tasks" / dirname / "example.json.sample")
        write(fixture / "src" / "daemon" / "i2cd" / "__init__.py", b"")
        write(fixture / "assets" / "fixture.png", b"\x89PNG\r\n\x1a\n\x00")
        subprocess.run(["git", "-C", str(fixture), "add", "."], check=True)
        clean = run(fixture, check=True)
        assert "7 files" in clean.stdout

        large_content = b"x" * 1048577
        placeholders = [
            "development/artifacts/.gitkeep",
            "demo/assets/.gitkeep",
            "development/diagnostics/codex_tasks/inbox/.gitkeep",
            "development/diagnostics/codex_tasks/running/.gitkeep",
            "development/diagnostics/codex_tasks/done/.gitkeep",
            "development/diagnostics/codex_tasks/failed/.gitkeep",
        ]
        for placeholder in placeholders:
            write(fixture / placeholder, b"")
        write(fixture / "config" / "stale.json.bak2")
        write(fixture / "release.zip")
        write(fixture / "development" / "diagnostics" / "codex_tasks" / "done" / "real.result.json")
        write(fixture / "hardware/pcb" / "OLD" / "board.txt")
        write(fixture / "huge.bin", b"y" * 1048577)
        write(fixture / "hardware/enclosure" / "duplicate-a.f3d", large_content)
        write(fixture / "hardware/enclosure" / "duplicate-b.f3d", large_content)
        if os.name != "nt":
            write(fixture / "Portable" / "README.md")
            write(fixture / "portable" / "other.md")
            write(fixture / "docs" / "CON.txt")
            write(fixture / "docs" / "bad:name.txt")
            write(fixture / "docs" / "trailing.")
            write(fixture / "docs" / "cafe\u0301.md")
        write(fixture / "long" / ("a" * 90) / (("b" * 90) + ".txt"))
        write(fixture / "content" / "empty.txt", b"")
        write(fixture / "content" / "crlf.txt", b"one\r\ntwo\r\n")
        write(fixture / "content" / "bom.txt", b"\xef\xbb\xbftext\n")
        write(fixture / "content" / "no-final-newline.txt", b"text")
        write(fixture / "content" / "trailing.txt", b"text \n")
        write(fixture / "content" / "non-utf8.txt", b"\xff\n")
        write(fixture / "content" / "bad-executable.py", b"print('fixture')\n")
        (fixture / "content" / "bad-executable.py").chmod(0o755)
        write(fixture / "content" / "non-executable.sh", b"#!/bin/sh\ntrue\n")
        write(fixture / "content" / "python-module.py", b"#!/usr/bin/env python3\n")
        write(fixture / ".gitignore", b"ignored-but-tracked.txt\n")
        write(fixture / "ignored-but-tracked.txt")
        write(
            fixture / "src" / "native" / "missing-lock" / "Cargo.toml",
            b"[package]\nname='missing-lock'\nversion='0.1.0'\n",
        )
        subprocess.run(["git", "-C", str(fixture), "add", "-f", "."], check=True)
        subprocess.run(
            [
                "git",
                "-C",
                str(fixture),
                "update-index",
                "--chmod=+x",
                "content/bad-executable.py",
            ],
            check=True,
        )
        dirty = run(fixture, check=False)
        assert dirty.returncode == 1
        output = dirty.stdout + dirty.stderr
        for placeholder in placeholders:
            assert f"forbidden_artifact: {placeholder}" in output, placeholder
        for finding in [
            "forbidden_artifact: config/stale.json.bak2",
            "forbidden_artifact: release.zip",
            "runtime_artifact: development/diagnostics/codex_tasks/done/real.result.json",
            "generated_path: hardware/pcb/OLD/board.txt",
            "unapproved_large_file: huge.bin",
            "unapproved_duplicate_file: hardware/enclosure/duplicate-a.f3d",
            "tracked_ignored_file: ignored-but-tracked.txt",
            "missing_companion_file: src/native/missing-lock/Cargo.lock",
            "portable_path_collision: Portable",
            "nonportable_path: docs/CON.txt",
            "nonportable_path: docs/bad:name.txt",
            "nonportable_path: docs/trailing.",
            "empty_tracked_file: content/empty.txt",
            "non_lf_line_ending: content/crlf.txt",
            "text_bom: content/bom.txt",
            "missing_final_newline: content/no-final-newline.txt",
            "trailing_whitespace: content/trailing.txt",
            "non_utf8_text: content/non-utf8.txt",
            "executable_without_shebang: content/bad-executable.py",
            "non_executable_shell: content/non-executable.sh",
        ]:
            if os.name == "nt" and finding in {
                "portable_path_collision: Portable",
                "nonportable_path: docs/CON.txt",
                "nonportable_path: docs/bad:name.txt",
                "nonportable_path: docs/trailing.",
            }:
                continue
            assert finding in output, finding
        if os.name != "nt":
            assert "component is not NFC-normalized" in output
        assert "path uses 190 UTF-16 units; maximum is 180" in output

    with tempfile.TemporaryDirectory() as tmp:
        fixture = Path(tmp) / "allowed-duplicate"
        fixture.mkdir()
        subprocess.run(["git", "init", "-q", str(fixture)], check=True)
        duplicate = b"reviewed duplicate\n"
        first = fixture / "docs" / "copy-a.txt"
        second = fixture / "docs" / "copy-b.txt"
        third = fixture / "docs" / "copy-c.txt"
        write(first, duplicate)
        write(second, duplicate)
        subprocess.run(["git", "-C", str(fixture), "add", "."], check=True)
        fixture_config = dict(config)
        fixture_config["duplicate_file_allow_groups"] = [
            {
                "paths": ["docs/copy-a.txt", "docs/copy-b.txt"],
                "reason": "Fixture files model independently consumable snapshots.",
            }
        ]
        config_path = Path(tmp) / "repository-hygiene.json"
        config_path.write_text(
            json.dumps(fixture_config, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        allowed = run(fixture, check=True, config=config_path)
        assert "ok: repository hygiene" in allowed.stdout

        write(third, duplicate)
        subprocess.run(["git", "-C", str(fixture), "add", "."], check=True)
        expanded = run(fixture, check=False, config=config_path)
        assert expanded.returncode == 1
        assert "unapproved_duplicate_file: docs/copy-a.txt" in (
            expanded.stdout + expanded.stderr
        )

        subprocess.run(
            ["git", "-C", str(fixture), "rm", "-fq", "docs/copy-c.txt"], check=True
        )
        write(second, b"diverged copy\n")
        subprocess.run(["git", "-C", str(fixture), "add", "docs/copy-b.txt"], check=True)
        stale = run(fixture, check=False, config=config_path)
        assert stale.returncode == 1
        assert "stale_duplicate_allowance: docs/copy-a.txt" in (
            stale.stdout + stale.stderr
        )

        subprocess.run(
            ["git", "-C", str(fixture), "rm", "-fq", "docs/copy-b.txt"], check=True
        )
        incomplete = run(fixture, check=False, config=config_path)
        assert incomplete.returncode == 1
        assert "incomplete_duplicate_allowance: docs/copy-a.txt" in (
            incomplete.stdout + incomplete.stderr
        )

    with tempfile.TemporaryDirectory() as tmp:
        exported = Path(tmp) / "public"
        (exported / "metadata").mkdir(parents=True)
        write(exported / "README.md")
        manifest = {
            "schema": "hidloom.public-export-manifest.v2",
            "files": [
                {
                    "path": "README.md",
                    "kind": "file",
                    "mode": 0o644,
                    "size": 8,
                    "sha256": "fixture",
                }
            ],
        }
        (exported / "metadata/PUBLIC_EXPORT_MANIFEST.json").write_text(
            json.dumps(manifest, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        fallback = run(exported, check=True)
        assert "from metadata/PUBLIC_EXPORT_MANIFEST.json" in fallback.stdout

        write(exported / "src" / "scripts" / "entrypoint.sh", b"#!/bin/sh\ntrue\n")
        manifest["files"].append(
            {
                "path": "src/scripts/entrypoint.sh",
                "kind": "file",
                "mode": 0o644,
                "size": 15,
                "sha256": "fixture",
            }
        )
        (exported / "metadata/PUBLIC_EXPORT_MANIFEST.json").write_text(
            json.dumps(manifest, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        non_executable_export = run(exported, check=False)
        assert non_executable_export.returncode == 1
        assert "non_executable_shell: src/scripts/entrypoint.sh" in (
            non_executable_export.stdout + non_executable_export.stderr
        )
        manifest["files"][-1]["mode"] = 0o755
        (exported / "metadata/PUBLIC_EXPORT_MANIFEST.json").write_text(
            json.dumps(manifest, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        executable_export = run(exported, check=True)
        assert "from metadata/PUBLIC_EXPORT_MANIFEST.json" in executable_export.stdout

        write(exported / "Portable" / "README.md")
        write(exported / "portable" / "other.md")
        manifest["files"].extend(
            [
                {"path": "Portable/README.md", "kind": "file", "mode": 0o644, "size": 8},
                {"path": "portable/other.md", "kind": "file", "mode": 0o644, "size": 8},
            ]
        )
        (exported / "metadata/PUBLIC_EXPORT_MANIFEST.json").write_text(
            json.dumps(manifest, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        nonportable_export = run(exported, check=False)
        assert nonportable_export.returncode == 1
        assert "portable_path_collision: Portable" in (
            nonportable_export.stdout + nonportable_export.stderr
        )

    if (ROOT / "metadata/PUBLIC_EXPORT_MANIFEST.json").is_file() and not (ROOT / ".git").exists():
        assert not any(ROOT.rglob("__pycache__"))

    print("ok: repository hygiene rejects tracked development artifacts")


if __name__ == "__main__":
    main()
