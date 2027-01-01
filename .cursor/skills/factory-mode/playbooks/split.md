# Split

1. Give the same task to 2 builders that cannot see each other. Prefer separate branches or worktrees.
2. Strip author names from both results.
3. Give each result to a reviewer. Reviewers must not be the builder of that result. Prefer a different model family when the harness allows it.
4. Only a bug with a repro blocks merge. Style nits do not.
5. Stop after 2 rounds. If they still disagree, the lead reads both diffs and decides from evidence.
6. The lead writes the summary. Do not paste a subagent report through unchanged.
