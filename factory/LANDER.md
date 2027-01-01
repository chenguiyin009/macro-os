# Lander protocol

Agents do not write to `main`.

1. One change, one PR.
2. The factory gate must pass on the exact SHA: `python scripts/factory/check.py`.
3. CI repeats that gate. The workflow also runs the unit gate on Linux, macOS, and Windows.
4. An independent reviewer verdict is required. The author agent’s self-review does not count.
5. Only a reproducible bug blocks merge.
6. If a batched landing fails, bisect, return the bad change, keep the rest.
7. A human merges, or a GitHub merge queue the operator enabled. This repository setup does not create a bot with `main` write permission.

Operator follow-up, outside this PR: enable branch protection on `main` so required checks must pass before merge.
