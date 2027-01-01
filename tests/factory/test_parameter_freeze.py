"""Frozen macro parameters stay at the 2026-07-18 freeze-manifest values."""

from __future__ import annotations

from pathlib import Path

import yaml

from core.decision_kernel import (
    MAX_DAILY_RISK_LIFT,
    TECH_DRAWDOWN_CAPS,
    _graduated_regime_decision,
)
from core.schemas import RegimeType

ROOT = Path(__file__).resolve().parents[2]


def _thresholds() -> dict:
    return yaml.safe_load((ROOT / "config" / "thresholds.yaml").read_text(encoding="utf-8"))


def test_physical_red_lines_are_frozen() -> None:
    red = _thresholds()["constitution"]["red_lines"]
    assert red["vix_escape_hatch"] == 40.0
    assert red["core_pce_max"] == 3.5
    assert red["hy_credit_spread_bp"] == 600.0


def test_regime_and_safety_freeze_values() -> None:
    cfg = _thresholds()
    assert cfg["regime"]["risk_on"]["tips_absolute_max"] == 2.5
    assert cfg["regime"]["liquidity_squeeze"]["vix_min"] == 25.0
    assert cfg["regime"]["liquidity_squeeze"]["hy_credit_spread_min"] == 400
    assert cfg["safety"]["reduced_risk_budget"] == 0.3
    assert cfg["safety"]["degraded_risk_budget"] == 0.0


def test_kernel_graduated_caps_are_frozen() -> None:
    _, _, transition, _, _ = _graduated_regime_decision(RegimeType.TRANSITION.value)
    _, _, tight, _, _ = _graduated_regime_decision(RegimeType.TIGHT_LIQUIDITY.value)
    _, _, squeeze, _, _ = _graduated_regime_decision(RegimeType.LIQUIDITY_SQUEEZE.value)
    _, _, cash, _, _ = _graduated_regime_decision(RegimeType.CASH_LIQUIDATION.value)
    assert transition == 0.50
    assert tight == 0.30
    assert squeeze == 0.00
    assert cash == 0.00
    assert MAX_DAILY_RISK_LIFT == 0.10
    assert TECH_DRAWDOWN_CAPS == ((-0.13, 0.35), (-0.10, 0.50), (-0.07, 0.65))
