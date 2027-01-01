#!/usr/bin/env python3
"""Plant five bugs, record which checks catch them, then restore the tree."""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "factory" / "last_plant_report.json"


@dataclass
class PlantedBug:
    bug_id: str
    path: Path
    original: str
    mutated: str
    checks: list[list[str]]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)


def bugs() -> list[PlantedBug]:
    kernel = ROOT / "core" / "decision_kernel.py"
    red = ROOT / "core" / "macro" / "physical_red_lines.py"
    orch = ROOT / "runtime" / "orchestrator.py"
    thresholds = ROOT / "config" / "thresholds.yaml"
    kernel_src = _read(kernel)
    red_src = _read(red)
    orch_src = _read(orch)
    thresh_src = _read(thresholds)
    return [
        PlantedBug(
            "kernel-advisory-import",
            kernel,
            kernel_src,
            kernel_src.replace(
                "from core.schemas import (",
                "from core.attribution import *  # planted\nfrom core.schemas import (",
                1,
            ),
            [[sys.executable, "scripts/factory/invariants.py"]],
        ),
        PlantedBug(
            "kernel-yaml-io",
            kernel,
            kernel_src,
            "import yaml  # planted\n" + kernel_src,
            [[sys.executable, "scripts/factory/invariants.py"]],
        ),
        PlantedBug(
            "freeze-vix-red-line",
            thresholds,
            thresh_src,
            thresh_src.replace("vix_escape_hatch: 40.0", "vix_escape_hatch: 99.0", 1),
            [[sys.executable, "-m", "pytest", "tests/factory/test_parameter_freeze.py", "-q"]],
        ),
        PlantedBug(
            "cold-start-budget",
            orch,
            orch_src,
            orch_src.replace('"previous_risk_budget": 0.0', '"previous_risk_budget": 0.5', 1),
            [
                [sys.executable, "scripts/factory/invariants.py"],
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "tests/test_orchestrator_cold_start_state.py",
                    "-q",
                ],
            ],
        ),
        PlantedBug(
            "red-line-eval",
            red,
            red_src,
            red_src.replace(
                "fired: List[str] = []",
                "fired: List[str] = []\n    eval('1')  # planted",
                1,
            ),
            [[sys.executable, "scripts/factory/invariants.py"]],
        ),
    ]


def main() -> int:
    report = []
    failed_to_catch = []
    planted = bugs()
    try:
        for bug in planted:
            if bug.original == bug.mutated:
                print(f"FAIL {bug.bug_id}: mutation did not apply")
                return 1
            _write(bug.path, bug.mutated)
            caught_by = []
            outputs = {}
            try:
                for cmd in bug.checks:
                    result = _run(cmd)
                    outputs[" ".join(cmd)] = {
                        "returncode": result.returncode,
                        "stdout": result.stdout[-2000:],
                        "stderr": result.stderr[-2000:],
                    }
                    if result.returncode != 0:
                        caught_by.append(" ".join(cmd))
            finally:
                _write(bug.path, bug.original)
            status = "caught" if caught_by else "MISSED"
            if not caught_by:
                failed_to_catch.append(bug.bug_id)
            print(f"{status:7} {bug.bug_id}: {', '.join(caught_by) or 'no check failed'}")
            report.append(
                {
                    "bug_id": bug.bug_id,
                    "status": status,
                    "caught_by": caught_by,
                    "outputs": outputs,
                }
            )
    finally:
        for bug in planted:
            _write(bug.path, bug.original)

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if failed_to_catch:
        print("MISSED:", ", ".join(failed_to_catch))
        return 1
    print("All 5 planted bugs were caught.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
