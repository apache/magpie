<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Unrecognised sub-action

Companion to [`SKILL.md`](SKILL.md). Read it when the first positional argument matches no sub-action and is not an *Inputs* flag.

When the first positional argument matches no sub-action in the table above and is not a flag from [*Inputs*](SKILL.md#inputs), **do not guess, and do not fall back to `install`**.
The usual cause is a typo (`updaet`, `reconcie`), and quietly mapping it to the nearest name runs something the user never named — `update`, `reconcile` and `adopt` stage committed files.

Print this instead, using the invocation name this install answers to: `/magpie-setup:setup` on a Claude Code marketplace install, `/magpie-setup` on a pinned snapshot or self-adoption, and `$magpie-setup` on Codex. If the runtime or installed name is unknown, name the `setup` skill and the suggested sub-action and ask the user instead of printing a command that may not exist:

```text
Unknown setup sub-action: `updaet`.
Did you mean `update`?  →  <setup invocation> update

Sub-actions: install, config, adopt, update, worktree-init, verify,
reconcile, skill-sources, override, delegate, welcome, uninstall, unadopt
```

`upgrade` was this sub-action's old name.
Do not print the block above for it: run the [`setup-upgrade`](../upgrade/SKILL.md) skill instead, which runs `update` as its first step, and say so in one line.

- Suggest only a **close** match: an edit distance of one or two, or a prefix of the name.
  When several qualify (`un` → `uninstall`, `unadopt`), name them all.
  When none is close, print only the list.
- Then **stop and wait**. Run a suggested sub-action only once the user confirms it — a plain *"yes"* to a single suggestion is enough — never on your own because it was the only near match.
