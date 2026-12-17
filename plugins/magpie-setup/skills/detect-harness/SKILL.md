---
# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
name: detect-harness
family: setup
mode: Meta
description: >-
  Return the active harness as JSON, optionally including supported runtimes and project registrations.
when_to_use: >-
  To identify this session, list registered skill targets or select an adapter guide.
capability: capability:platform
surface_hash: sha256:4dcbfa108d7a11da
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
3. If none exists, do the rest of the work, give the user the one command to
   run this time, and propose `/magpie-setup:upstream-fix` for it: a
   closed-shape vetted operation (fixed argv, validated parameters, destination
   from the approved policy, no repository code or configuration steering it,
   behind a confirmation) or a documented in-sandbox route. Opening that PR
   needs the user's go-ahead, like any other publication.

<!-- END MAGPIE BLOCK: sandbox-golden-rule -->

## Step 1 — Identify the active harness

Run the read-only helper in this session, even before project setup.

```bash
magpie-python -I <framework>/plugins/magpie-setup/skills/setup/setup_preflight/harness.py
```

If the framework copy or launcher is missing, use the installed setup plugin.
Resolve both paths from this skill's real directory after following symlinks.
Use absolute paths.

```bash
sh "<this skill's directory>/../../launcher/magpie-python" -I "<this skill's directory>/../setup/setup_preflight/harness.py"
```

Return the helper's JSON unchanged.
By default `harness` is the only field.
Use `--require-session` to exclude name-only hints.
Use `--project-root .` for `supported_harnesses` and `registered_targets` as well, even for an unknown harness.
These targets are shared skill locations wired to setup or this skill, `[]` for none and `null` if inaccessible.

To validate a previous invocation, pass its actual exit status to `--validate-result` and its unmodified stdout on stdin.
Include `--project-root .` only for a project report.
A nonzero exit, invalid JSON or any missing, extra, duplicate or invalid field rejects the entire report.
Return only `{"harness":"unknown"}` on rejection or if the helper cannot run.
Never repair a response, expose session values or infer a harness from the model, examples, installed tools or registrations.

## Using the result

Callers can run this helper directly with `--route verify` or `--route install`.
Append `--target` with a canonical harness ID only when the user requested a specific harness.
Routing reads the current session itself.
A previous report cannot authorize live checks or a plugin listing.
