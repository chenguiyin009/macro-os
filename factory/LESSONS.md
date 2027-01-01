# Lessons

Append one bullet per kept lesson. Do not store secrets.

- 2027-01-01: Agent rules that can be checked belong in `scripts/factory/invariants.py` or tests. Makefile `lint` currently exits 0 even when ruff/mypy fail, so it is not a gate.
- 2027-01-01: FRED fetch must accept both `OpenerDirector.open` and callable test doubles. Production proxy openers and unit tests were diverging, and `main` CI was red.
