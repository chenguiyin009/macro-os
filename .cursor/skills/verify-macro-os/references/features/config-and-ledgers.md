# Config and ledgers

## Sub-features

Thresholds, watchlist, macro event ledger, trinity ledger, parameter freeze.

## How to get to it (operator POV)

`make validate`.

## Driving it

```bash
python scripts/validate_macro_config.py
python scripts/validate_ledger.py
python scripts/validate_trinity_ledger.py
python -m pytest tests/factory/test_parameter_freeze.py -q
```

## Gotchas

HY red line is in basis points (hundreds), not a 0–6 fraction. A scale bug here silently disables or constantly fires the red line.
