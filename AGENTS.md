# Macro OS agent boot

Read these three files before asking the operator a question:

1. `.cursor/skills/design-principles/SKILL.md`
2. `.cursor/skills/project-goals/SKILL.md`
3. `.cursor/skills/empirical-research/SKILL.md`

If those files already answer the fork, decide and continue. If they do not, decide once, write the answer into the matching file, then continue. Do not re-ask a question the files already settled.

Factory workflow for non-trivial work: `.cursor/skills/factory-mode/SKILL.md`.

Before changing an unfamiliar subsystem, explain it: `.cursor/skills/how-macro-os/SKILL.md`.

Prove the change with `.cursor/skills/verify-macro-os/SKILL.md` and `python scripts/factory/check.py`.

Agents open pull requests. Agents do not write to `main`. The merge gate is CI plus a reviewer who did not write the patch. See `factory/LANDER.md`.

Constitutional sources of truth, in order:

1. `docs/adr/000-decision-authority-map-v5.md`
2. `docs/adr/001-physical-red-line-vs-safety-gate.md`
3. `docs/research/2026-07-18-parameter-freeze-manifest.md`
4. `config/thresholds.yaml`
5. `core/decision_kernel.py`
