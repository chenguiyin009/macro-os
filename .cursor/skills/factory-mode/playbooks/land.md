# Land

1. Confirm `python scripts/factory/check.py` passes on the exact commit.
2. Confirm an independent reviewer verdict exists.
3. Open or update a PR. Do not push to `main`.
4. CI must pass on that SHA. When GitHub runners are available, the same SHA is tested on Linux, macOS, and Windows.
5. If a batched landing fails, bisect, return the bad change to its builder, and keep the rest.
6. Humans, or a protected-branch merge queue the operator enabled, write to `main`. Agents do not.
