---
name: verify-macro-os
description: Drive Macro OS like an operator and prove behavior with CLI evidence. Use after a change, before claiming done.
---

# Verify Macro OS

This repo is a CLI / library system. Verification means running the real commands, not describing them.

## Launch / doctor

```bash
python scripts/factory/check.py
```

That command is the factory gate: invariants, unit tests, config/ledger validators, macro dry-run, trinity dry-run.

## Feature map

Read `references/features/README.md`, then the feature files that match the change.

## Drive

1. Match the diff to one or more feature files.
2. Run the commands those files name.
3. Capture stdout, exit code, and the decision / ledger fields the file says to inspect.
4. For a kernel or risk change, also run the named pytest files.

## Done

A change is verified when the factory gate is green and the affected feature commands produced the expected observable result. The author’s confidence is not evidence.
