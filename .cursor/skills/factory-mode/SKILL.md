---
name: factory-mode
description: Macro OS software-factory router. Use for non-trivial changes that need decide, enforce, split review, land, or improve.
---

# Factory mode

Copy the matching playbook steps into the todo list verbatim. A skipped step stays on the list as `skip: <reason>`.

Read first:

- `.cursor/skills/design-principles/SKILL.md`
- `.cursor/skills/project-goals/SKILL.md`
- `.cursor/skills/empirical-research/SKILL.md`

## Playbooks

| Task | Playbook |
|---|---|
| Unclear fork / new default | `playbooks/decide.md` |
| Rule that agents keep missing | `playbooks/enforce.md` |
| Implementation that needs independent review | `playbooks/split.md` |
| Ready to merge | `playbooks/land.md` |
| End-of-day skill change | `playbooks/improve.md` |
| Ordinary feature / bugfix | decide → how-macro-os → implement → verify-macro-os → land |

## Non-negotiables

- Do not ask a question the three decision files already answer.
- The agent that wrote the patch does not issue the merge verdict.
- Only a reproducible bug blocks merge.
- Stop review ping-pong after 2 rounds.
- `python scripts/factory/check.py` must pass before claiming done.
- Never push to `main`.

## Tool mapping for this Python repo

| Viral factory tool | Use here |
|---|---|
| pstack `/poteto-mode` | Optional Cursor plugin. This repo’s local router is `/factory-mode`. |
| `/how` | `/how-macro-os` |
| oxc | `ruff` on factory scripts; constitution via `scripts/factory/invariants.py` |
| Stryker | `python scripts/factory/plant_bugs.py` |
| Playwright / Bombadil | CLI dry-runs and pytest, not a browser app |
| turmoil / TLA+ / Lean | Not installed. Revisit only for scheduler races or payment-grade paths. |
| bors | GitHub PR + required CI. Humans merge. |
| promptfoo | Blind skill A/B protocol in `factory/IMPROVE.md` |
| brainmaxxing | `factory/LESSONS.md` |
