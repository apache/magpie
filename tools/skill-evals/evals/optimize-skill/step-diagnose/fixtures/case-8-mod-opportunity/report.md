<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Target: .claude/skills/dependency-sweep/SKILL.md

wc -l SKILL.md: 386
Largest section: "## Step 3 — Curate" (82 lines) — within range, no
dominating section.

Placeholder linter: clean.
In-context reads: none.
Per-item fetch loop: none — the candidate set is fetched upfront.
Pre-flight filter: present.
Embedded code: none.
Verbose prose: absent.
Model turns: after every item the model re-renders the sweep's per-item
progress table, then asks accept/skip/edit for each proposal as sequential
prompts. No decision depends on the table; the family plugin ships no Claude
Code mod.
