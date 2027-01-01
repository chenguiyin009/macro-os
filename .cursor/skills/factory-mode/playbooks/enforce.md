# Enforce

1. List every rule in `AGENTS.md` and `.cursor/skills/`.
2. For each rule, decide: type, invariant, lint, test, or still-prose.
3. Encode every rule that code can enforce. Delete the prose sentence that the check now owns.
4. Run `python scripts/factory/plant_bugs.py` and show which checks caught each planted bug.
5. Restore the tree. A leftover planted bug is a failed playbook.
