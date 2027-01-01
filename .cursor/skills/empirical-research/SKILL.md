---
name: empirical-research
description: How Macro OS tests an idea before changing production decision code.
---

# Empirical research

Do not change kernel, red-line, or frozen thresholds from a hunch or a single equity curve.

## Before building

1. Restate the claim in one sentence: what should change in observable behavior, and which layer owns it (L1 data, L2 divergence, L2.5 red lines, L3 kernel, L3b gateway, L4 weights).
2. Separate data bugs from logic bugs. Check `config/field_mappings.yaml`, units, and the snapshot before touching `decide()`.
3. Prefer a shadow or isolated script over a kernel edit. `core/shadow_engine.py` and offline backtests exist for hypotheses.
4. Slice regimes. A macro idea must not be judged on one blended path. At minimum, inspect a stress window and a non-stress window already used in `docs/research/`.
5. Freeze discipline: do not “improve” a frozen parameter because the IS curve looks better.

## Evidence that counts

- A failing test that reproduces the claimed bug, then a passing test after the fix.
- Factory invariants still green.
- `python -m runtime.main --dry-run` still emits a decision.
- For research claims: the command, the window, the metric, and what limited the number. Gross vs net, trade count, max drawdown, and regime slice beat a single PnL figure.
- For risk claims: the authority that fired (`reason_code` / `audit_trail`), not the CIO prose.

## Evidence that does not count

- The author agent’s self-review.
- An in-sample retune of a frozen threshold.
- A new HARD_VETO-like branch outside `decide()`.
- Green CI without running the path the user actually uses.

## Unfreeze / parameter change

All of these are required before revisiting a frozen value:

1. Forward paper trading has accumulated N ≥ 100 real trading days.
2. OOS budget path diverges systematically from IS, with a named macro mechanism.
3. The proposal is written down and reviewed as an architecture change.
4. `docs/research/2026-07-18-parameter-freeze-manifest.md` and `config/thresholds.yaml` are updated together.

Until then, encode the freeze in `tests/factory/test_parameter_freeze.py` and treat a failing freeze test as a merge blocker.

## After the experiment

Keep the hypothesis, the command, the result, and the keep/revert decision. If the same agent mistake happens twice, encode it as a check via `scripts/factory/invariants.py` or a test, then remove the prose reminder.
