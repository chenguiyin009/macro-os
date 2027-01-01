"""Factory invariants must stay green on the production tree."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_factory_invariants_pass() -> None:
    result = subprocess.run(
        [sys.executable, "scripts/factory/invariants.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
