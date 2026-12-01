<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Contributor Sweep Queue Emission (Optional Mod Integration)

When the `magpie-contributor-growth` Claude Code pane mod is active, it reads
`<git-common-dir>/apache-magpie/.magpie-contributor-sweep-queue.json` and
stages user actions in `<git-common-dir>/apache-magpie/.magpie-contributor-sweep-action.json`.
All steps below are **additive and optional**: if `<git-common-dir>` is not
writable or the mod is absent, skip silently and continue the skill normally.

1. **Resolve personal-layer directory:**
   Use `git rev-parse --git-common-dir` to locate `<git-common-dir>/apache-magpie/`.
   Never write `.magpie-contributor-sweep-queue.json` into the working tree.
2. **Consume staged action (if present):**
   If `<git-common-dir>/apache-magpie/.magpie-contributor-sweep-action.json` exists
   with a `cs:` action (`[Sweep]` or `[Nominate]`), use its target handle/window
   as the pre-selected candidate.
3. **Emit queue JSON (after sweep/brief):**
   Write `<git-common-dir>/apache-magpie/.magpie-contributor-sweep-queue.json`
   with the alphabetical candidate list and plain activity counts only (never
   include a readiness verdict or rating).
