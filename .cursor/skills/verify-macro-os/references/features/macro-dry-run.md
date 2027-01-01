# Macro dry-run

## Sub-features

Single pipeline cycle with no event write.

## How to get to it (operator POV)

`make dry-run` or `python -m runtime.main --dry-run`.

## Driving it

```bash
python -m runtime.main --dry-run
```

Expect exit 0 and a decision object. Confirm `risk_budget` is present and within `[0, 1]`.

## Gotchas

Dry-run may use MOCK data when live MCP is absent. That still has to produce a valid decision. It does not prove live data quality.
