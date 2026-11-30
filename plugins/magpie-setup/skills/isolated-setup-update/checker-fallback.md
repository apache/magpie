<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Running the settings checker elsewhere

Read from [`SKILL.md` → What to check](SKILL.md#what-to-check), check 4, in the framework checkout or on a pinned snapshot, or when the checker command fails.

   In the framework checkout put `plugins/magpie-setup/skills/setup` on `PYTHONPATH` instead, and on a pinned snapshot `.apache-magpie/tools/setup-preflight/src`.
   When the command fails (no checker copy, or one older than this skill), say that `/magpie-setup:setup update` refreshes it (`setup config` installs it), and apply the rules it would have decided by hand from [verify's `manual-checks.md`](../isolated-setup-verify/manual-checks.md#check-19--host-only-uv-and-prek-state).
