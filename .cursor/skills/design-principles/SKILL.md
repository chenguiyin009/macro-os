---
name: design-principles
description: Macro OS tradeoffs, defaults, and hard nos. Read before choosing between two plausible designs.
---

# Design principles

These rules come from accepted ADRs, the parameter freeze, and the live kernel. They are defaults for this repo.

## Tradeoffs

- Survival beats upside. A missed ramp is cheaper than naked re-risk after a crash restart.
- One constitution beats convenience. New “veto-like” paths are rejected even if they look safer.
- Tighten-only layers. Gateway, Trinity, sizers, and dampeners may lower residual risk. They may not raise `risk_budget` above `decide()`.
- Causality beats a pretty backtest. A factor with no economic transmission story is discarded even if in-sample Sharpe is high.
- Smallest change that preserves the authority map. Do not add a parallel allocator to “help” the kernel.
- Explain old code before editing it. Use `how-macro-os` on any subsystem you have not already walked this session.

## Defaults

- Sole macro budget writer: `core.decision_kernel.decide()`.
- Kernel authority order inside `decide()`: SAFETY_GATE, then graduated/HARD_VETO, then SOFT_POLICY, then GLOBAL_VELOCITY_LIMIT. ADR-001 absolute red lines fold into `hard_regime` before `decide()`.
- Physical red lines are absolute when they fire: orchestrator neutralizes `phase_for_kernel` so HARD_VETO can govern. CIO/event logs keep `phase_raw`.
- Cold start: `previous_risk_budget = 0.0`, `days_in_recovery = 0`, unless vault hydration is explicitly enabled and succeeds.
- LLM / CIO / shadow text is advisory. It never writes budgets or orders.
- Thresholds live in `config/thresholds.yaml`. Kernel and red-line evaluators do not read YAML.
- `core/policy_engine.py` is legacy. Do not wire it into `run_pipeline`.
- Frozen parameters stay frozen until the freeze-manifest Go/No-Go is met.
- Verification is a factory check plus a repro, not “the author thinks it looks fine”.

## Hard nos

- Do not let any production path except `decide()` set macro `risk_budget`.
- Do not import advisory modules into `core/decision_kernel.py` (`counterfactual`, `attribution`, `regime_probabilistic`, CIO, shadow).
- Do not give the kernel I/O, YAML, `eval`, network, or database access.
- Do not retune frozen thresholds to improve an in-sample backtest.
- Do not treat PolicyEngine as a second constitution.
- Do not place live orders from an agent session unless the operator explicitly asked for that execution path in this conversation.
- Do not write to `main`. Open a PR.
- Do not keep a prose rule that a type, lint, invariant, or test can enforce. Encode it, then delete the sentence from agent files.

## When two good options remain

1. Prefer the option that keeps `decide()` as the only budget choke point.
2. Prefer fail-closed / lower exposure on missing or stale data.
3. Prefer a reproducer and a check over a longer comment.
4. If still tied, pick the smaller diff and record the rejected option in the PR body.
