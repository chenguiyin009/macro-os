---
name: how-macro-os
description: Explain a Macro OS subsystem before anyone edits it. Use when asked how a flow works, or before changing unfamiliar code.
---

# How Macro OS works

Produce a senior-engineer explanation before a non-trivial edit.

## Steps

1. Name the question in one sentence.
2. Read the authority map and the files that actually run on the path. Start from `runtime/main.py` or `runtime/orchestrator.py` for macro flow, or `trinity/main.py` for Trinity.
3. Write:
   - Overview
   - Key concepts
   - How it works (ordered)
   - Where things live (paths)
   - Gotchas (especially authority, freeze, purity, fail-closed defaults)
4. Cite files. Mark inferences as inferences.
5. Only then edit.

## Default map

```
MCP/FRED → FeatureSchema → L1 regime → L2 divergence → L2.5 physical red lines
→ decide() → optional gateway AND-tighten → vault event → Feishu
```

`decide()` is the only macro budget choke point. Advisory modules may read; they may not write budgets.

## Do not

- Summarize from README alone when the code path disagrees.
- “Fix” architecture while explaining it.
- Treat PolicyEngine as live constitution.
