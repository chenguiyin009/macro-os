---
name: project-goals
description: What Macro OS optimizes for, and the numbers that currently define success.
---

# Project goals

Macro OS is a bounded adaptive control system for macro risk. It is a market-hypothesis validator with constitutional execution. Throughput of code changes is useful only when the constitution still holds.

## Ranked goals

1. **Keep the constitution intact.** Only `decide()` sets macro `risk_budget`. Lower layers AND-tighten. Measured by: factory invariants, ADR-001 tests, cold-start tests, freeze tests.
2. **Fail closed.** Missing hydration, restart, or red-line hits must not jump exposure. Measured by: cold-start `previous_risk_budget == 0.0`; CASH_LIQUIDATION budget `0.0`; red-line fold tests.
3. **Stay reproducible.** A clean clone can install, validate config/ledgers, dry-run, and pass unit tests. Measured by: `python scripts/factory/check.py` exit 0.
4. **Do not overfit the 2024-10 to 2026-07 path.** Frozen parameters stay at the freeze-manifest values until N≥100 forward paper-trading days and a documented systematic failure.
5. **Operator-visible truth.** Dry-run and ledger validation remain first-class. Advisory reports never become a second decision kernel.

## Numbers currently in force

| Item | Value | Source |
|---|---|---|
| VIX physical red line | 40.0 | `config/thresholds.yaml` `constitution.red_lines.vix_escape_hatch` |
| Core PCE physical red line | 3.5 (%) | same, `core_pce_max` |
| HY physical red line | 600.0 bp | same, `hy_credit_spread_bp` |
| RISK_ON TIPS ceiling | 2.5 (%) | `regime.risk_on.tips_absolute_max` |
| Squeeze regime entry | VIX 25.0 / HY 400 bp | `regime.liquidity_squeeze` |
| SAFETY reduced budget | 0.3 | `safety.reduced_risk_budget` |
| HARD degraded budget | 0.0 | `safety.degraded_risk_budget` |
| TRANSITION graduated cap | 0.50 | `core/decision_kernel.py` |
| TIGHT_LIQUIDITY graduated cap | 0.30 | `core/decision_kernel.py` |
| LIQUIDITY_SQUEEZE / CASH_LIQUIDATION floor | 0.00 | `core/decision_kernel.py` |
| Max daily risk lift | 0.10 | `MAX_DAILY_RISK_LIFT` |
| Tech dampener caps | (-0.13, 0.35), (-0.10, 0.50), (-0.07, 0.65) | `TECH_DRAWDOWN_CAPS` |
| Unfreeze sample | N ≥ 100 live paper days | freeze manifest §4 |
| Factory gate | unit tests + validators + dry-runs + invariants | `scripts/factory/check.py` |

## What this project is not optimizing

- Commit count, agent count, or lines of code.
- In-sample backtest Sharpe.
- A Lander bot with write access to `main`.
- Live order placement from factory setup work.

## Open numbers

The operator has not published a live AUM, max drawdown budget, or production SLA in this repo. Do not invent those. If a task needs one, ask once and write the answer here.
