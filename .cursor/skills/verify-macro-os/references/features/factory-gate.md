# Factory gate

## Sub-features

Invariants, unit tests, validators, dry-runs.

## How to get to it (operator POV)

An operator or CI runs the gate before trusting a commit.

## Driving it

```bash
python scripts/factory/check.py
```

## Gotchas

`pytest -m live` is isolated and non-gating. A green live step is not required. A red unit step is a blocker.
