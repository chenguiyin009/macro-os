# Macro OS Software Factory

This is a local adaptation of the public “decide → enforce → split → land → improve” loop. It is not Lauren Tan’s unpublished skill files, and it does not grant any bot write access to `main`.

## Boot

Agents read `AGENTS.md`, then the three decision skills:

- `/design-principles`
- `/project-goals`
- `/empirical-research`

Non-trivial work uses `/factory-mode`. Verification uses `/verify-macro-os`.

Optional upstream packs, installed by the operator, not vendored here:

- pstack: https://github.com/cursor/plugins/tree/main/pstack (`/poteto-mode`)
- how: https://github.com/poteto/how

## Gate

```bash
python scripts/factory/check.py
python scripts/factory/plant_bugs.py
```

## What was deliberately not copied

- A Lander bot that pushes to `main`
- oxc / Stryker / Playwright / Bombadil as primary tools (this is a Python CLI repo)
- TLA+ / Lean / turmoil until a race or payment-grade path needs them
- Invented live AUM or drawdown SLAs
