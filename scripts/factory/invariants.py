#!/usr/bin/env python3
"""Constitutional invariants that agent prose cannot be trusted to keep.

Exit 0 when every check passes. Print FAIL lines and exit 1 otherwise.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KERNEL = ROOT / "core" / "decision_kernel.py"
RED_LINES = ROOT / "core" / "macro" / "physical_red_lines.py"
ORCHESTRATOR = ROOT / "runtime" / "orchestrator.py"

ADVISORY_MODULES = {
    "core.attribution",
    "core.counterfactual",
    "core.regime_probabilistic",
    "core.shadow",
    "core.shadow_engine",
    "core.agents",
    "core.agents.cio_agent",
    "core.policy_engine",
}

FORBIDDEN_KERNEL_CALLS = {"eval", "exec", "open"}
FORBIDDEN_KERNEL_IMPORTS = {"yaml", "os", "pathlib", "socket", "urllib", "httpx", "sqlite3"}


class Finding(list):
    def fail(self, message: str) -> None:
        self.append(message)


def _parse(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))


def _imported_modules(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def check_kernel_purity(findings: Finding) -> None:
    tree = _parse(KERNEL)
    imported = _imported_modules(tree)
    for name in sorted(imported):
        root = name.split(".")[0]
        if name in ADVISORY_MODULES or name.startswith("core.agents"):
            findings.fail(f"kernel imports advisory module: {name}")
        if root in FORBIDDEN_KERNEL_IMPORTS:
            findings.fail(f"kernel imports I/O or config module: {name}")
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in FORBIDDEN_KERNEL_CALLS:
                findings.fail(f"kernel calls forbidden builtin: {node.func.id}()")


def check_red_line_purity(findings: Finding) -> None:
    tree = _parse(RED_LINES)
    imported = _imported_modules(tree)
    for name in sorted(imported):
        root = name.split(".")[0]
        if root in FORBIDDEN_KERNEL_IMPORTS or name in ADVISORY_MODULES:
            findings.fail(f"physical_red_lines imports forbidden module: {name}")
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in FORBIDDEN_KERNEL_CALLS:
                findings.fail(f"physical_red_lines calls forbidden builtin: {node.func.id}()")


def check_orchestrator_does_not_use_policy_engine(findings: Finding) -> None:
    imported = _imported_modules(_parse(ORCHESTRATOR))
    policy_imported = any(
        name == "core.policy_engine" or name.startswith("core.policy_engine.")
        for name in imported
    )
    if policy_imported:
        findings.fail("orchestrator imports legacy PolicyEngine")
    source = ORCHESTRATOR.read_text(encoding="utf-8")
    if "PolicyEngine" in source:
        findings.fail("orchestrator references PolicyEngine")
    if "kernel_decide" not in source and "decision_kernel" not in source:
        findings.fail("orchestrator no longer calls the decision kernel")


def check_cold_start_default(findings: Finding) -> None:
    source = ORCHESTRATOR.read_text(encoding="utf-8")
    if '"previous_risk_budget": 0.0' not in source and "'previous_risk_budget': 0.0" not in source:
        findings.fail("orchestrator cold-start previous_risk_budget is not 0.0")


def main() -> int:
    findings = Finding()
    check_kernel_purity(findings)
    check_red_line_purity(findings)
    check_orchestrator_does_not_use_policy_engine(findings)
    check_cold_start_default(findings)
    if findings:
        for item in findings:
            print(f"FAIL {item}")
        return 1
    print("OK factory invariants")
    return 0


if __name__ == "__main__":
    sys.exit(main())
