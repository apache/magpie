<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [A protected uv cache for vetted operations](#a-protected-uv-cache-for-vetted-operations)
  - [Problem](#problem)
  - [Decision](#decision)
  - [Why the wrapper, not only the child processes](#why-the-wrapper-not-only-the-child-processes)
  - [Upgrades without a broken window](#upgrades-without-a-broken-window)
  - [Sandbox rules](#sandbox-rules)
  - [Other tools outside the sandbox](#other-tools-outside-the-sandbox)
  - [Tests](#tests)
  - [Alternatives](#alternatives)
  - [Risks](#risks)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# A protected uv cache for vetted operations

**Status:** Implemented.
The launcher and the protected cache ship, and the skill call sites, the settings and the checks now use the launcher form.
Tracks [apache/magpie#2176](https://github.com/apache/magpie/issues/2176).
**Family:** `tools` (vetted-ops), `setup`.
**Capability:** `substrate:sandbox`.

## Problem

`vetted-op` and the tools it starts run outside the agent's sandbox.
They use `uv`, which resolves and reuses environments from `~/.cache/uv`.
The agent's sandbox can write that cache, so a sandboxed command can change the environment an outside-sandbox process later executes.
That breaks the boundary vetted-ops otherwise holds: a fixed argv, the shipped client only, an allowlisted environment.

The affected launches are:

- the parent `uv run --project ~/.claude/magpie/vetted-ops vetted-op…` and `uvx --from ~/.claude/magpie/vetted-ops vetted-op…`, which start the dispatcher itself;
- `uv run --quiet --project <project> <script>` in `tracker_backends.py`, which starts the local-files and Jira backends;
- the `uv`-launched Vulnogram client in `cve_tool.py`.

A per-tool patch is not enough: the parent launch happens before vetted-ops code runs, so changing only the child environment leaves the dispatcher's own environment open.

## Decision

1. **A protected cache under the user's data directory.**
   The cache lives at `~/.local/share/apache-magpie/vetted-ops/uv-cache/`.
   The existing sandbox rules already deny writes to `~/.local/share/apache-magpie/**`; the cache inherits that boundary.
   The operator's normal shell can still write it, which is what an install needs.
2. **A launcher the skills invoke, not a bare `uv run`.**
   The stable path gains a small `vetted-op` launcher that sets `UV_CACHE_DIR` to the protected cache and then execs the real `uv run`/`uvx` command.
   The launcher is the only supported entry point; the settings and skills change from `uv run --project ~/.claude/magpie/vetted-ops vetted-op…` to the launcher form.
   That covers the parent `uv` process, not only its children.
3. **Child tools inherit the same cache.**
   `tracker_backends.py` and `cve_tool.py` pass the launcher's `UV_CACHE_DIR` through to their own `uv` calls.
   No child chooses its own cache.
4. **The launcher fails closed.**
   If the protected cache is missing or not writable by the operator, the launcher stops with the one command that creates it.
   It never falls back to `~/.cache/uv`.
5. **An explicit escape hatch for development.**
   A maintainer running from a checkout may set `MAGPIE_VETTED_OPS_UV_CACHE` to another directory, but the launcher refuses a path inside the project or inside a sandbox-writable root.
   The launcher refuses a resolved `uv` on `PATH` in either place for the same reason.
   The launcher cannot tell where a variable in its environment came from, so the override is safe only because of how the launch leaves the sandbox:
   the exclusion matches the bare launcher command line, so a launch with `MAGPIE_VETTED_OPS_UV_CACHE=…` set in front of it runs inside the sandbox and fails there, and agent-guard's `excluded-chain` check refuses the chained form.
   This is the same shape as the existing policy-source override.

## Why the wrapper, not only the child processes

`uv run --project ~/.claude/magpie/vetted-ops vetted-op…` starts `uv` before Python imports `vetted_ops`.
A child-only fix leaves that first `uv` reading `~/.cache/uv`, so the dispatcher's own environment is still influenceable from inside the sandbox.
The wrapper is the smallest point that sees the whole launch.

The wrapper also gives the upgrade path one place to change, instead of every skill and settings file.

## Upgrades without a broken window

`uv` writes into its cache as it resolves and builds.
Replacing a cache in place can leave a half-installed environment if the network or the build fails.

Use versioned directories and a stable link:

```text
~/.local/share/apache-magpie/vetted-ops/
  uv-cache/
    2026-12-08-<hash>/     # a complete cache built by one upgrade
    current -> 2026-12-08-<hash>
```

The session hook publishes a versioned directory and points `current` at the newest version directory with `ln -sfn`, so a session on an older installed version does not move the link back after an upgrade.
That swap is not atomic: there is a short gap in which a launcher run finds no `current` and fails closed rather than falling back to the writable cache.
A failed build leaves `current` untouched.
The launcher reads `current` on every run, so the next command uses the new cache and an in-flight command keeps the directory it started with.
The smoke run and the migration to an atomic swap come with the migration that moves the call sites to the launcher.

The setup skill records the cache version in the local lock, so a second machine or a reinstall can tell whether it already has the current one.

## Sandbox rules

The reference settings already deny writes to `~/.local/share/apache-magpie/**`.
The design adds an explicit entry for the cache in the setup documentation and a `sandbox-lint` check that the deny is present when the launcher is configured.
A deny is enough: the sandbox does not need to read the cache.

The launcher's own path is under `~/.claude/magpie/vetted-ops/`, which is also `Edit`-denied.
The cache stays outside that directory so an upgrade can replace it without touching the launcher.

## Other tools outside the sandbox

`adversarial-review` and `cve-tool` also run outside the sandbox, so each has a launcher of its own, with its own cache:

- `~/.claude/magpie/adversarial-review/launcher/adversarial-review`
- `~/.claude/magpie/security-tools/cve-tool/launcher/cve-tool`

The part that finds the cache, checks it and picks `uv` is one text, kept in `tools/vetted-ops/launcher/vetted-op`;
`tools/dev/check-family-plugins.py --fix` copies it into the other two and the check reports a copy that differs.
A launcher has to be complete in its own directory, because an install may copy a single tool.
Neither has a cache override: only the vetted-ops launcher needs one for development.

Every launcher also checks where the cache path leads: it must be a directory the operator owns, outside the places a sandboxed command can write.
`adversarial-review` drops `UV_CACHE_DIR` before it starts a reviewer, so another program's `uv` never writes to that cache.
`sandbox-lint` reports an exclusion that starts any of these tools through `uvx`, and agent-guard refuses such a launch.

## Tests

- A unit test with a fake `uv` on `PATH` records `UV_CACHE_DIR` and asserts the launcher sets the protected path for both `uv run` and `uvx` forms.
- A unit test asserts a missing or non-writable cache fails closed and names the create command.
- A test asserts `MAGPIE_VETTED_OPS_UV_CACHE` cannot point inside the project or a sandbox-writable root.
- A `sandbox-lint` check asserts that a launch with `MAGPIE_VETTED_OPS_UV_CACHE` set in front of the launcher is not excluded from the sandbox.
- A test for the versioned publish: a failed build leaves `current` unchanged; a successful one repoints it at the new version.
- A test asserts an older session does not move `current` back and that version ordering is numeric, with a final release above its dev builds.
- A `sandbox-lint` fixture that omits the deny fails the new check.
- An integration test starts a fake child backend through the launcher and asserts the child sees the same `UV_CACHE_DIR`.

## Alternatives

- **Set `UV_CACHE_DIR` in the harness `env` block.**
  Rejected: it applies to every `uv` command, including sandboxed ones that need a writable cache, and would break ordinary development.
- **Patch only the child `uv` calls in `tracker_backends.py` and `cve_tool.py`.**
  Rejected: the parent `uv run` that starts the dispatcher remains on the writable cache.
- **A hash-pinned environment installed by the SessionStart hook and run with `--offline --no-sync`.**
  Not rejected on security grounds, but it needs a hook on every harness and a separate upgrade path.
  The protected cache is smaller and uses the launcher the skills already have.
  It can be layered on later if a fully offline run is needed.
- **A cache inside the project.**
  Rejected: a repository can carry it, and the sandbox can write the project.

## Risks

- A protected cache that the operator cannot write makes every vetted operation fail; the launcher must name the create command and not fall back silently.
- The versioned symlink must be on the same filesystem for the link swap; the design keeps it under one directory.
- The wrapper changes the invocation shape that `sandbox.excludedCommands` matches.
  The settings and skills must change together, and the setup verify check must prove the new form is excluded.
- Windows has no portable symlink swap guarantee; the design should document the supported platforms and fall back to a rename-with-retry where needed.
