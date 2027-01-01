# Lessons

Append one bullet per kept lesson. Do not store secrets.

- 2027-01-01: Agent rules that can be checked belong in `scripts/factory/invariants.py` or tests. Makefile `lint` currently exits 0 even when ruff/mypy fail, so it is not a gate.
- 2027-01-01: FRED fetch must accept both `OpenerDirector.open` and callable test doubles. Production proxy openers and unit tests were diverging, and `main` CI was red.
- 2027-01-01: Windows CI defaulted to cp1252. Tests and validators that touch Chinese ledger text must pass `encoding="utf-8"`. CI also sets `PYTHONUTF8=1`.
