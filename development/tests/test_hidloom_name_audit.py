#!/usr/bin/env python3
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "development" / "tools"))

from hidloom_name_audit import audit


def initialize(root: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)


def write_manifest(root: Path, paths: list[str]) -> None:
    (root / "metadata").mkdir(exist_ok=True)
    (root / "metadata/PUBLIC_EXPORT_MANIFEST.json").write_text(
        json.dumps(
            {
                "schema": "hidloom.public-export-manifest.v2",
                "files": [{"path": path, "mode": 0o644} for path in paths],
            }
        )
        + "\n",
        encoding="utf-8",
    )


def main() -> None:
    assert audit(ROOT) == []
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        owner = "c" + "qa" + "02303"
        hardware_project = owner + "v5rpi"
        (root / "active.txt").write_text(
            (
                f"HIDloom\nhttps://github.com/{owner}/hidloom\n{owner}v5-02\n"
                f"hardware/pcb/{hardware_project}/fabrication-toolkit-options.json\n"
                f'"hardware/pcb" / "{hardware_project}"\n'
                f"{hardware_project}-schematic.pdf\n"
                f"{hardware_project}-pcb-fabrication-layers.pdf\n"
                f"{hardware_project}-hardware-pdf-exports.json\n"
            ),
            encoding="utf-8",
        )
        initialize(root)
        assert audit(root) == []
        (root / "AGENTS.md").write_text(f"private checkout: {hardware_project}\n", encoding="utf-8")
        subprocess.run(["git", "add", "AGENTS.md"], cwd=root, check=True)
        assert audit(root) == []
        (root / "retired.txt").write_text("c" + "qa-hidd\n", encoding="utf-8")
        subprocess.run(["git", "add", "retired.txt"], cwd=root, check=True)
        assert any(item.startswith("content:retired.txt:1:") for item in audit(root))

        (root / "retired.txt").write_text(
            f"hardware/pcb/{hardware_project}/file {owner}-keyboard\n/com/{owner}/btd\n{hardware_project}-unreviewed.pdf\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "add", "retired.txt"], cwd=root, check=True)
        violations = audit(root)
        assert any(item.startswith("content:retired.txt:1:") for item in violations)
        assert any(item.startswith("content:retired.txt:2:") for item in violations)
        assert any(item.startswith("content:retired.txt:3:") for item in violations)

        archive = root / "docs" / "archive"
        archive.mkdir(parents=True)
        (archive / "history.txt").write_text("c" + "qa-hidd\n", encoding="utf-8")
        subprocess.run(["git", "add", "docs/archive/history.txt"], cwd=root, check=True)
        (root / "retired.txt").unlink()
        subprocess.run(["git", "add", "-u"], cwd=root, check=True)
        assert audit(root) == []

        report = root / "metadata/PUBLIC_EXPORT_REPORT.json"
        report.parent.mkdir()
        report.write_text('{"finding": "c' + 'qa-hidd"}\n', encoding="utf-8")
        subprocess.run(["git", "add", report.relative_to(root).as_posix()], cwd=root, check=True)
        assert audit(root) == []

    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        (root / "active.txt").write_text("HIDloom\n", encoding="utf-8")
        write_manifest(root, ["active.txt"])
        assert audit(root) == []

        (root / "retired.txt").write_text("c" + "qa-hidd\n", encoding="utf-8")
        write_manifest(root, ["active.txt", "retired.txt"])
        assert any(item.startswith("content:retired.txt:1:") for item in audit(root))

    print("ok: HIDloom retired-name audit covers content, paths, and exclusions")


if __name__ == "__main__":
    main()
