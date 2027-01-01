#!/usr/bin/env python3
"""Run the Macro OS factory gate. Same commands CI uses."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

STEPS = [
    [sys.executable, "scripts/factory/invariants.py"],
    [sys.executable, "-m", "pytest", "tests/", "-q", "--tb=short", "-m", "not live"],
    [sys.executable, "scripts/validate_macro_config.py"],
    [sys.executable, "scripts/validate_ledger.py"],
    [sys.executable, "scripts/validate_trinity_ledger.py"],
    [sys.executable, "-m", "runtime.main", "--dry-run"],
    [sys.executable, "-m", "trinity", "--dry-run"],
]


def main() -> int:
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    for cmd in STEPS:
        print("+", " ".join(cmd), flush=True)
        completed = subprocess.run(cmd, cwd=ROOT, env=env)
        if completed.returncode != 0:
            print(f"FACTORY GATE FAILED: {' '.join(cmd)}", file=sys.stderr)
            return completed.returncode
    print("FACTORY GATE PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
