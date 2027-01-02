---
# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
name: detect-harness
family: setup
mode: Meta
description: >-
  Identify the active harness as JSON, optionally listing recognized harnesses and registered skill directories.
when_to_use: >-
  To identify the current harness or list project skill targets.
capability: capability:platform
surface_hash: sha256:3b82d6a8784d4197
license: Apache-2.0
---

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- Placeholder convention (see AGENTS.md#placeholder-convention-used-in-skill-files):
     <framework>      → `.` standalone, `.apache-magpie/` (snapshot),
                        `~/.cache/apache-magpie/framework/current` (marketplace) -->

# setup-detect-harness

<!-- BEGIN MAGPIE BLOCK: sandbox-golden-rule — generated from tools/dev/blocks/sandbox-golden-rule.md -->

**Golden rule — a step the sandbox blocks becomes a vetted operation, never
a bypass.** This holds for the whole run. When anything you need to do fails
on a sandbox restriction (a blocked host or transport, a read-only path, a
denied credential or socket):

1. Never leave the sandbox for it: no sandbox-disabling flag, and no wider
   exclusion or allow rule proposed as the fix.
2. Look for a route that stays safe: a spelling the sandbox allows (fetch in
   the main checkout, rewrite history in a scratch clone), or a vetted
   operation that already covers it (`vetted-op-read`, `vetted-op`,
   `vetted-op-tracker`, `vetted-op-git`), launched with the literal `~` path.
   Publishing a change is covered end to end by `vetted-op-git`:
   `git-worktree-add`, `git-fetch`, `git-stage`, `git-commit`,
   `git-push-branch`, `git-pr-create`. Run the checks in the sandbox first
   with `vetted-op-checks` (`git-commit` refuses what they did not pass),
   and never hand those steps to the user as commands to paste.
3. If none exists, do the rest, give the user the one full command and
   how to run and check it, and propose `/magpie-setup:upstream-fix`: a
   closed-shape vetted operation (fixed argv, validated parameters, destination
   from the approved policy, no repository code or configuration steering it,
   behind a confirmation) or a documented in-sandbox route. Opening that PR
   needs the user's go-ahead, like any other publication.

<!-- END MAGPIE BLOCK: sandbox-golden-rule -->

## Step 1 — Identify the active harness

Use the read-only helper shipped with this skill, even before project setup.
Resolve the skill's real directory through symlinks and use absolute paths.
For project registrations or recognized harnesses, append `--project-root <path>` to either command.

```bash
sh "<this skill's directory>/../../launcher/magpie-python" -I "<this skill's directory>/../setup/setup_preflight/harness.py"
```

If the plugin copy or launcher is missing or unreadable, use the framework copy.

```bash
magpie-python -I <framework>/plugins/magpie-setup/skills/setup/setup_preflight/harness.py
```

Return only the helper's JSON object, unchanged if valid.
By default it contains exactly `harness` and `source`, plus `candidates` only for `ambiguous`.

- A recognized harness ID has source `session` or `hint`.
  Session markers take precedence over hints.
  Use `--require-session` to mask a hint as `{"harness":"unknown","source":"hint"}`.
- With no signal (`absent`) or an unrecognized signal (`unsupported`), `harness` is `unknown`.
- Conflicting recognized IDs at the highest matching tier give `unknown` with source `ambiguous`.
  Require `candidates` to be a sorted array of multiple distinct recognized IDs from that tier.

With `--project-root`, reject the report if either `recognized_harnesses` or `registered_targets` is missing, even for an unknown harness.
`recognized_harnesses` lists IDs the detector knows, including those it can identify only by hints.
`registered_targets` maps target IDs to project-relative skill directories wired to setup or this skill.
It is `{}` for no registrations and `null` if the project is inaccessible.

To validate a previous invocation, pass its actual exit status to `--validate-result` and its unmodified stdout on stdin.
Repeat `--project-root` with the same path only for a project report.
Reject the entire report on a nonzero exit, malformed JSON, invalid value combinations or any missing, extra or duplicate field.
Return only `{"harness":"unknown","source":"invalid"}` on rejection or if the helper cannot run.
Never repair a response, expose session values or infer a harness from the model, examples, installed tools or registrations.
