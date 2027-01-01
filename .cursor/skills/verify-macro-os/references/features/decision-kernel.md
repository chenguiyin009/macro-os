# Decision kernel

## Sub-features

`decide()`, graduated budgets, HARD_VETO, velocity clamp, tech/theme caps.

## How to get to it (operator POV)

Kernel tests, or a dry-run whose audit trail shows the authority that fired.

## Driving it

```bash
python -m pytest tests/test_decision_kernel.py tests/test_adr001_absolute_red_line.py tests/test_orchestrator_cold_start_state.py tests/factory -q
```

## Gotchas

LIQUIDITY_SQUEEZE can release a small graduated budget when VIX/HY ease and the sticky day lock is off. CASH_LIQUIDATION stays at 0. Do not “simplify” HARD_VETO to always-zero without reading that path.
