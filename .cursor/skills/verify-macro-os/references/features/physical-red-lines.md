# Physical red lines

## Sub-features

VIX / HY / core PCE fold, phase neutralization, same-day sticky lock.

## How to get to it (operator POV)

ADR-001 tests and orchestrator dry-run under hostile features.

## Driving it

```bash
python -m pytest tests/test_adr001_absolute_red_line.py -q
python scripts/factory/invariants.py
```

## Gotchas

Red-line evaluation is pure and lives in `core/macro/physical_red_lines.py`. The kernel still does not read YAML. CIO text may keep `phase_raw`; the kernel input phase is what ADR-001 cares about.
