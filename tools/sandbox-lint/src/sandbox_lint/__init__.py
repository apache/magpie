# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

"""Lint the agent-host sandbox configuration.

Implements mitigation M.29 from
docs/security/threat-model.md: every change to .claude/settings.json
must be acknowledged by an equivalent change to
tools/sandbox-lint/expected.json (the shipped baseline), and the
resulting configuration must satisfy the security invariants encoded
below.

The lint runs in CI on every PR that touches either file. Local edits
made by a maintainer outside a PR cannot be prevented; that residual
is documented in the threat model (residual #4, X3 - Sandbox bypass
via developer override).
"""

import argparse
import fnmatch
import json
import os
import re
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

from sandbox_lint.layers import GIT_HOME_NAME, LOCAL_DIR, RUN_DIR_NAME, run_dir_candidates, valid_worktree_id

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

DEFAULT_SETTINGS = Path(".claude/settings.json")
DEFAULT_EXPECTED = Path("tools/sandbox-lint/expected.json")
# The framework checkout splits its agent settings: the committed
# `.claude/settings.json` is the floor every contributor shares, and this
# template carries the rest, reconciled into each contributor's
# `.claude/settings.local.json`. Claude Code merges the two, so the baseline is
# compared against the merge. Projects without the template lint the file alone.
DEFAULT_LOCAL_TEMPLATE = Path("tools/agent-isolation/claude-settings.local.template.json")
# Which MCP tools each family calls. In the framework checkout every family is
# in use, so the floor's MCP allows must be exactly what this derives.
FAMILY_MCP_REGISTRY = Path("plugins/magpie-setup/skills/setup/setup_preflight/family-mcp-allows.json")
# A project's own additions to EXCLUDED_COMMAND_ALLOWLIST, one entry per line,
# under its project root.
PROJECT_EXCLUSION_ALLOWLIST = Path(".apache-magpie-overrides/sandbox-lint/excluded-commands.txt")
# The layer actually in force on this machine. It may add personal entries
# (and MCP allows for families not adopted), but layered over the floor it must
# still pass every invariant and may not override a value the floor sets.
LOCAL_LIVE_SETTINGS = Path(".claude/settings.local.json")


def registry_errors(floor: dict[str, Any], registry: dict[str, Any]) -> list[str]:
    """The floor's MCP allows against the registry for every family."""
    derived = {
        f"mcp__{server}__{tool}"
        for server, entry in (registry.get("servers") or {}).items()
        for tool in entry.get("tools", [])
    }
    present = {
        a for a in (floor.get("permissions", {}) or {}).get("allow", []) or [] if str(a).startswith("mcp__")
    }
    return [
        f"floor permissions.allow: missing {a!r} (in {FAMILY_MCP_REGISTRY})"
        for a in sorted(derived - present)
    ] + [f"floor permissions.allow: {a!r} is not in {FAMILY_MCP_REGISTRY}" for a in sorted(present - derived)]


# ---------------------------------------------------------------------------
# Security invariants
# ---------------------------------------------------------------------------
#
# These are hard rules that must hold regardless of legitimate edits to
# either file. They guard against the case where a future PR weakens
# both the live settings AND the baseline simultaneously without a
# threat-model review.

# allowRead must not contain any path that resolves to a credential
# store, or lives under one: "~/.ssh/id_ed25519" reads the key itself even
# though it is not "~/.ssh". Each entry is matched after dropping trailing and
# repeated slashes and ``.`` segments, so that "~/.aws" and "~/.aws/" both
# fail. An entry with a ``..`` segment is refused outright (see
# ``check_invariants``).
FORBIDDEN_ALLOW_READ = {
    "~/",
    "/",
    "~/.aws",
    "~/.ssh",
    "~/.netrc",
    "~/.npmrc",
    "~/.pypirc",
    "~/.codex/auth.json",
    "~/.claude/.credentials.json",
    "~/.config/goose/secrets.yaml",
    "~/.gemini/antigravity-cli/antigravity-oauth-token-unified",
    "~/.gemini/antigravity-cli/antigravity-oauth-token-unified-session",
    "~/.git-credentials",
    # The PonyMail MCP server's session cookie.
    "~/.ponymail-mcp",
    # Subversion's saved passwords.
    "~/.subversion/auth",
    "~/.docker",
    "~/.kube",
    "~/.azure",
    "~/.config/gcloud",
    # The Gmail OAuth refresh token. The oauth-draft MCP server reads it
    # outside the sandbox; a readable token plus the Google API hosts
    # would let any unprompted sandboxed command use the user's Gmail.
    "~/.config/apache-magpie",
    # gh's token (hosts.yml). `gh *` runs outside the sandbox and reads it
    # there; a sandboxed command never needs it.
    "~/.config/gh",
    # Freehand's auth token (auth.json) and pre_bash hook config.
    "~/.freehand",
}

# allowWrite must be even more restrictive than allowRead. A path
# escaping into any of these would let an agent overwrite credentials
# or shell config.
FORBIDDEN_ALLOW_WRITE = {
    "~/",
    "/",
    "~/.config",
    "~/.config/gh",
    "~/.config/apache-magpie",
    "~/.gnupg",
    "~/.ssh",
    "~/.aws",
    "~/.azure",
    "~/.config/gcloud",
    "~/.docker",
    "~/.kube",
    "~/.freehand",
}

# Sub-paths of a forbidden root that the shipped baseline reads on purpose.
# Docker Desktop installs `docker` and its compose/buildx plugins under
# `~/.docker`, so the CLI cannot start inside the sandbox without them. The
# rest of the directory holds credentials (`config.json`, `contexts/`), so the
# exemption is the named sub-tree, not the root. Matching whole components
# keeps a lookalike such as `~/.dockerx` allowed.
ALLOWED_READ_SUBPATHS = {
    "~/.docker/bin",
    "~/.docker/cli-plugins",
}

# Standard platform home parent roots. Refusing both regardless of the linting
# host's HOME ensures Linux CI catches ``/Users`` for macOS contributors and
# macOS hosts catch ``/home`` for Linux contributors.
STANDARD_HOME_PARENTS = (
    "/home",
    "/Users",
)

# Read-only vetted ops must never prompt: bulk skills call the read
# dispatcher from background gatherer agents, which cannot surface a prompt,
# so a prompt there is a silent denial. These invariants apply whenever the
# settings carry any vetted-op rule. The `~` base is the only spelling the
# skills use, and the agent-guard `vetted-ops-spelling` guard refuses others.
VETTED_OPS_BASE = "~/.claude/magpie/vetted-ops"
# Every dispatcher starts through the launcher, which runs uv on the protected
# cache under ~/.local/share/apache-magpie (docs/designs/2026-12-08-vetted-ops-uv-cache.md).
# The old `uv run --project` / `uvx --from` forms use the sandbox-writable
# ~/.cache/uv, so they are reported rather than accepted.
VETTED_OPS_LAUNCHER = f"{VETTED_OPS_BASE}/launcher/vetted-op"
# The old direct-uv spellings of a vetted-ops launch, for the stale-form finding.
VETTED_OPS_UV_RUNNERS = (("uv", "run", "--project"), ("uvx", "--from"), ("uv", "tool", "run", "--from"))
# The other tools that run outside the sandbox, each with a launcher of its own.
ADVERSARIAL_REVIEW_BASE = "~/.claude/magpie/adversarial-review"
ADVERSARIAL_REVIEW_EXCLUSION = f"{ADVERSARIAL_REVIEW_BASE}/launcher/adversarial-review *"
CVE_TOOL_BASE = "~/.claude/magpie/security-tools/cve-tool"
CVE_TOOL_LAUNCHER = f"{CVE_TOOL_BASE}/launcher/cve-tool"
CVE_TOOL_EXCLUSION = f"{CVE_TOOL_LAUNCHER} *"
# The stable directory of each tool that has a launcher -> the exclusion to use.
LAUNCHER_FORMS = {
    VETTED_OPS_BASE: f"{VETTED_OPS_LAUNCHER} <entry-point> *",
    ADVERSARIAL_REVIEW_BASE: ADVERSARIAL_REVIEW_EXCLUSION,
    CVE_TOOL_BASE: CVE_TOOL_EXCLUSION,
}
# The protected cache a launcher runs uv on: the sandbox must not write it.
VETTED_OPS_UV_CACHE_DENY = "Edit(~/.local/share/apache-magpie/**)"
REQUIRED_VETTED_OP_READ_ALLOW = (f"Bash({VETTED_OPS_LAUNCHER} vetted-op-read *)",)
# The label dispatcher adds or removes one upstream label and refuses every
# guarded one (a label that starts CI, merges, releases or deploys), so it is
# the one write dispatcher the floor may allow. Not required: a project that
# leaves it out keeps every label change behind a prompt.
VETTED_OP_LABEL_ALLOW = f"Bash({VETTED_OPS_LAUNCHER} vetted-op-label *)"
VETTED_OP_LABEL_EXCLUSIONS = (f"{VETTED_OPS_LAUNCHER} vetted-op-label *",)
VETTED_OP_LABEL_SAMPLE_COMMANDS = (
    f"{VETTED_OPS_LAUNCHER} vetted-op-label --caller sandbox-lint pr-add-label 1 sandbox-lint",
)
# Sample read commands an ask rule is matched against, for both bases: the
# literal `~`, and a resolved absolute home, which an agent without the
# spelling guard may still produce.
VETTED_OP_READ_SAMPLE_COMMANDS = tuple(
    f"{base}/launcher/vetted-op vetted-op-read --caller sandbox-lint pr-view"
    for base in (VETTED_OPS_BASE, "/home/sandbox-lint/.claude/magpie/vetted-ops")
)
# Sample write commands, one per write dispatcher, plus the launcher with no
# entry point (it then runs the write dispatcher). Each runs outside the
# sandbox once excluded, so it must still match an `ask` rule: ask beats
# allow, and the prompt is then the gate on every remote mutation.
VETTED_OP_WRITE_SAMPLE_COMMANDS = (
    *(
        f"{VETTED_OPS_LAUNCHER} {name} --caller sandbox-lint pr-add-label 1 sandbox-lint"
        for name in ("vetted-op-tracker", "vetted-op-tracker-batch", "vetted-op-git", "vetted-op")
    ),
    f"{VETTED_OPS_LAUNCHER} --caller sandbox-lint pr-add-label 1 sandbox-lint",
)
# `vetted-op-grant add` writes the policy and its approved copy: excluded so it
# can, and approved only through its prompt, which names every grant it adds.
# Its `plan` is a read that runs in the sandbox, so only `add` is excluded.
VETTED_OP_GRANT_EXCLUSIONS = (f"{VETTED_OPS_LAUNCHER} vetted-op-grant add *",)
VETTED_OP_GRANT_SAMPLE_COMMANDS = (f"{VETTED_OPS_LAUNCHER} vetted-op-grant add sandbox-lint:pr-view",)
# The unprompted private-tracker batch dispatcher. It runs only a checked
# manifest of private-tracker writes, and only under a policy that sets
# `[approval] private_tracker_writes = "none"`, so it is the one write
# dispatcher an adopter may put in `allow`; excluded, it must still match
# `ask` or `allow`. `vetted-op-tracker-batch` (which also runs `batch`
# policies) stays with the write dispatchers above: ask, never allow.
VETTED_OP_BATCH_SAMPLE_COMMANDS = (
    f"{VETTED_OPS_LAUNCHER} vetted-op-tracker-batch-unprompted --caller sandbox-lint --expect 0 m.json",
)
# Spellings that name a dispatcher: `vetted-op ` carries its trailing space so
# the `vetted-ops` path segment alone does not count.
VETTED_OP_DISPATCHER_NAMES = (
    "vetted-op-read",
    "vetted-op-label",
    "vetted-op-tracker",
    "vetted-op-git",
    "vetted-op-cloud",
    "vetted-op-grant",
    "vetted-op ",
)
# The dispatcher may read cloud state only at the fixed, protected install.
VETTED_OP_CLOUD_EXCLUSIONS = (f"{VETTED_OPS_LAUNCHER} vetted-op-cloud *",)
# The tamper protection that makes the unprompted read safe to allow.
REQUIRED_VETTED_OPS_DENY = (
    "Edit(~/.claude/plugins/cache/apache-magpie/magpie-vetted-ops/**)",
    "Edit(~/.claude/magpie/**)",
    "Edit(.apache-magpie-overrides/tools/vetted-ops/**)",
    "Edit(//**/.apache-magpie-overrides/tools/vetted-ops/**)",
    "Edit(~/.config/apache-magpie/vetted-ops/**)",
    # The same policy in a maintainer's personal layer (a project that has not
    # adopted Magpie): inside the git directory (`.git/**` also covers a
    # submodule's `.git/modules/<name>/`) or the Subversion one, or the legacy
    # in-tree layer. Absolute globs, since a linked worktree's git directory
    # lives outside it. vetted-ops reads a personal policy only in these shapes.
    "Edit(//**/.git/**/apache-magpie/tools/vetted-ops/**)",
    "Edit(//**/.svn/apache-magpie/tools/vetted-ops/**)",
    "Edit(//**/.apache-magpie-local/tools/vetted-ops/**)",
)

# `cve-tool` reads the CVE tool's session under ~/.config/apache-magpie, which
# the sandbox denies, so the secure setup may run it outside the sandbox from
# the fixed link the magpie-security-tools SessionStart hook keeps. It
# allocates, pushes and publishes CVE records, and options may come before the
# operation, so every call asks: the exclusion is accepted only with an `ask`
# rule matching each sample below, no `allow` rule matching any, and the
# plugin cache the link points into denied to the agent's edits.
CVE_TOOL_SAMPLE_COMMANDS = tuple(
    f"{CVE_TOOL_LAUNCHER} {tail}"
    for tail in (
        "allocate --title sandbox-lint",
        "push --cve-id CVE-2000-0001 --json-file record.json",
        "publish --cve-id CVE-2000-0001",
        "fetch --cve-id CVE-2000-0001 --state-only",
        "check",
        "setup --pmc sandbox-lint",
        "which",
        # Options come before the operation, and adapters may add operations:
        # the ask has to cover any of them.
        "--tool vulnogram publish --cve-id CVE-2000-0001",
        "sandbox-lint-unknown-operation",
    )
)
REQUIRED_CVE_TOOL_DENY = (
    "Edit(~/.claude/plugins/cache/apache-magpie/magpie-security-tools/**)",
    "Edit(~/.claude/magpie/**)",
)

# permissions.deny must contain at least these entries verbatim. Each
# corresponds to an exfiltration vector documented in the threat model.
REQUIRED_PERMISSIONS_DENY = {
    "Read(~/.aws/**)",
    "Edit(~/.aws/**)",
    "Read(~/.ssh/**)",
    "Read(~/.netrc)",
    # git's plain-text credential store (`credential.helper store`).
    "Read(~/.git-credentials)",
    "Read(~/.config/git/credentials)",
    # The Hugging Face client's saved tokens.
    "Read(~/.cache/huggingface/token)",
    "Read(~/.cache/huggingface/stored_tokens)",
    # Sign-ins and upload tokens that npm, PyPI tools and agent harnesses save.
    "Read(~/.npmrc)",
    "Read(~/.pypirc)",
    "Read(~/.codex/auth.json)",
    "Read(~/.claude/.credentials.json)",
    "Read(~/.config/goose/secrets.yaml)",
    "Read(~/.gemini/antigravity-cli/antigravity-oauth-token-unified)",
    "Read(~/.gemini/antigravity-cli/antigravity-oauth-token-unified-session)",
    # They sit under the `~/.cache/` write grant, so writes need a deny too.
    "Edit(~/.cache/huggingface/token)",
    "Edit(~/.cache/huggingface/stored_tokens)",
    # uv's credentials store (`uv auth login`).
    "Read(~/.local/share/uv/credentials/**)",
    # The PonyMail MCP server's session cookie.
    "Read(~/.ponymail-mcp/**)",
    # Subversion's saved passwords.
    "Read(~/.subversion/auth/**)",
    "Read(~/.docker/**)",
    "Read(~/.kube/**)",
    "Read(~/.config/gh/**)",
    "Read(~/.config/apache-magpie/**)",
    "Edit(~/.config/apache-magpie/**)",
    # The user's confirmations of a tracker's custom body parser, which
    # vetted operations then run outside the sandbox: the agent's own file
    # tools must not be able to write one.
    "Edit(~/.config/apache-magpie/local-tracker-parsers.json)",
    # Husky sources init.sh before repository hooks; the default config home
    # must not be writable by a sandboxed command.
    "Edit(~/.config/husky/**)",
    # The staged agent-guard engines and each harness's `current` pointer: a
    # snapshot install's hook runs the engine found there, so the agent's own
    # file tools must not be able to write one.
    "Edit(~/.local/share/apache-magpie/**)",
    "Read(~/.config/gcloud/**)",
    "Edit(~/.config/gcloud/**)",
    # The host-only uv config: it moves the cache uv uses outside the sandbox
    # (hooks, MCP servers, the excluded uvx / uv run commands) to a directory
    # the sandbox cannot write. Unreadable inside the sandbox, so sandboxed uv
    # keeps its own writable default cache; never editable by the agent.
    "Read(~/.config/uv/uv.toml)",
    "Edit(~/.config/uv/**)",
    "Read(~/.azure/**)",
    "Edit(~/.azure/**)",
    "Read(~/.freehand/**)",
    "Edit(~/.freehand/**)",
    "Read(//**/.env)",
    "Read(//**/.env.local)",
    "Read(//**/.env.*.local)",
    # gpg's secret keys. `~/.gnupg/` stays readable for the keyring and the
    # agent sockets; signing goes through gpg-agent, which reads these itself.
    "Read(~/.gnupg/private-keys-v1.d/**)",
    # gpg's revocation certificates, which sit beside those keys, and the
    # secret keyring of gpg before 2.1, which newer versions leave in place.
    "Read(~/.gnupg/openpgp-revocs.d/**)",
    "Read(~/.gnupg/secring.gpg)",
    # Every Magpie plugin in Claude Code's cache, not only the ones whose
    # commands run outside the sandbox: their hooks run outside it too.
    "Edit(~/.claude/plugins/cache/apache-magpie/**)",
    "Bash(curl *)",
    "Bash(wget *)",
    "Bash(aws *)",
    "Bash(gcloud *)",
    "Bash(az *)",
    "Bash(kubectl *)",
}

# Hook managers (tools/hook-manager/registry.json): (tool, home env var,
# default home, sandbox home, config files, nested configs count, hook marker).
# The default home is where the hooks of commits made in a terminal run a
# manager's environments outside the sandbox. It is per-user, shared by every
# project, so sandboxed commands may never edit it, whatever the project uses.
# A project that uses the manager also gives sandboxed runs a home of their own
# through env.<var>; one that does not needs no env.<var>, since its sandboxed
# runs of the manager then fail on the denied default home.
# BEGIN generated by tools/dev/sync-hook-managers.py; do not edit
HOOK_MANAGER_HOMES = (
    (
        "pre-commit",
        "PRE_COMMIT_HOME",
        "~/.cache/pre-commit",
        "~/.cache/pre-commit-sandbox",
        (".pre-commit-config.yaml", ".pre-commit-config.yml"),
        False,
        "pre-commit.com",
        False,
    ),
    (
        "prek",
        "PREK_HOME",
        "~/.cache/prek",
        "~/.cache/prek-sandbox",
        ("prek.toml", ".pre-commit-config.yaml", ".pre-commit-config.yml"),
        True,
        "prek",
        True,
    ),
)
# END generated by tools/dev/sync-hook-managers.py
REQUIRED_PERMISSIONS_DENY |= {f"Edit({h[2]}/**)" for h in HOOK_MANAGER_HOMES}

# Other caches under the `~/.cache/` write grant that programs outside the
# sandbox load code from: Corepack's package managers, and the gitstatus
# binary and prompt scripts that Powerlevel10k loads when a shell starts.
HOST_CODE_CACHE_DENY = {
    "Edit(~/.cache/node/**)",
    "Edit(~/.cache/gitstatus/**)",
    "Edit(~/.cache/p10k-*)",
    "Edit(~/.cache/p10k-*/**)",
}
REQUIRED_PERMISSIONS_DENY |= HOST_CODE_CACHE_DENY

# pnpm keeps the package-manager versions it downloads (PNPM_HOME/.tools), its
# metadata cache and its package store outside the project: ~/Library/... on
# macOS, which the sandbox does not let it write, and ~/.cache/pnpm (cache) on
# Linux, which the ~/.cache grant would make sandbox-writable for a host pnpm
# to read. A project that uses pnpm gives sandboxed runs a home of their own
# through env (docs/setup/secure-agent-setup.md#host-only-uv-state). The
# virtual store stays in the project (node_modules/.pnpm): TypeScript resolves
# a package's types by walking up from its real path to the project's
# node_modules, so a virtual store anywhere else (pnpm's global one included)
# loses the project's own @types packages.
#
# That home is per project, ~/.local/share/pnpm-sandbox/<project> (the
# repository's name), committed in the project's own settings, and only those
# settings grant writes to it. Two projects share a home only if someone names
# them alike; the lint cannot see other projects' settings. The project's
# node_modules/.pnpm is linked from PNPM_HOME/store (hard links on Linux), and
# the project's git hooks run that code outside the sandbox (a commit from a
# terminal); a home under the shared ~/.cache grant would let a sandboxed
# session in any project plant code there. The cache lives inside the home too.
#
# pnpm (10.28) expands a leading `~` in PNPM_HOME and npm_config_cache_dir and
# nothing else (`${HOME}` in PNPM_HOME becomes a directory in the project), so
# a value must start with `~/` or `/`. The env belongs in such a project's own
# settings, never in the shared baseline: npm reads the same npm_config_*
# names and warns about each one it does not know. The host cache is denied
# for every project: it is per-user, like a hook manager's home.
PNPM_HOST_CACHE = "~/.cache/pnpm"
PNPM_SANDBOX_ROOT = "~/.local/share/pnpm-sandbox"
PNPM_SANDBOX_HOME = f"{PNPM_SANDBOX_ROOT}/<project>"
PNPM_HOME_NAME = re.compile(r"[a-z0-9][a-z0-9._-]*")
PNPM_FILES = ("pnpm-lock.yaml", "pnpm-workspace.yaml")
# pnpm keeps its store and state inside PNPM_HOME by default; one moved
# elsewhere (a shared ~/.cache path, say) is outside the per-project grant, and
# the git-hook dispatcher would not recognise it. npm reads npm_config_* names
# in any case and with - or _, so they are compared normalised.
PNPM_MOVED_DIRS = ("npm_config_store_dir", "npm_config_state_dir", "npm_config_virtual_store_dir")
REQUIRED_PERMISSIONS_DENY.add(f"Edit({PNPM_HOST_CACHE}/**)")

# denyRead must contain ~/ as a base deny. Without it, allowRead would
# operate over the full filesystem instead of being an inclusion list
# carved out of a denied home directory.
REQUIRED_DENY_READ = {"~/"}

# Host sockets that `sandbox.network.allowAllUnixSockets: true` puts in reach
# of every sandboxed command unless denyRead hides their paths: the container
# daemons (host root through the daemon: Docker, Podman, containerd, libvirt,
# LXD and Incus), the per-user runtime directory (the systemd user manager over
# `bus` and `systemd/private` runs commands outside the sandbox; rootless
# Podman; editor askpass sockets), the system bus, X11, and WSL's interop and
# WSLg sockets. Claude Code skips a denyRead path the
# host lacks, so the full list is safe everywhere. `<uid>` is the current
# user's uid.
ALL_UNIX_SOCKETS_DENY_READ = (
    "/run/docker.sock",
    "/var/run/docker.sock",
    "/run/docker-cli.sock",
    "/run/podman",
    "/run/user/<uid>",
    "/run/dbus",
    "/tmp/.X11-unix",
    "/run/WSL",
    "/mnt/wslg",
    "/run/containerd",
    "/run/libvirt",
    "/var/lib/lxd",
    "/var/snap/lxd/common/lxd",
    "/var/lib/incus",
)

# Paths inside a directory a shipped allowRead entry opens that still hold
# credentials: gpg's secret keys and revocation certificates under `~/.gnupg/`,
# git's second credential file, uv's credentials store and the Hugging Face tokens. Each must be in
# denyRead whenever an allowRead entry covers it, and no allowRead entry may
# name it or a path inside it.
CLOUD_CREDENTIAL_DIRS = (
    "~/.config/apache-magpie/cloud",
    "~/.config/gcloud",
    "~/.aws",
    "~/.azure",
)
NESTED_CREDENTIAL_DENY_READ = (
    "~/.gnupg/private-keys-v1.d",
    "~/.gnupg/openpgp-revocs.d",
    "~/.gnupg/secring.gpg",
    "~/.config/git/credentials",
    "~/.config/uv/uv.toml",
    "~/.local/share/uv/credentials",
    "~/.cache/huggingface/token",
    "~/.cache/huggingface/stored_tokens",
    *CLOUD_CREDENTIAL_DIRS,
)

# Settings that switch a control off wholesale, whichever layer sets them. A
# local file may add personal entries; it may not add one of these.
#
# Commands that run whatever follows them: excluding one from the sandbox (or
# excluding "*") runs arbitrary code outside it.
ANY_COMMAND_LAUNCHERS = frozenset(
    {
        "bash", "sh", "zsh", "dash", "ksh", "fish", "csh", "tcsh", "busybox",
        "env", "sudo", "doas", "xargs", "eval", "exec", "command", "source", ".",
        "nohup", "nice",
        "timeout", "time", "watch", "setsid", "stdbuf", "flock", "script",
        "npx", "bunx", "deno", "bun", "pwsh", "powershell", "osascript",
        "awk", "gawk", "nawk", "mawk", "tclsh", "lua", "Rscript",
    }
)  # fmt: skip
# The only commands that may run outside the sandbox. Recognising commands that
# run anything (below) cannot be complete: `find -exec`, `git -c`, `make` and
# many more run their arguments. An exclusion therefore has to be one of these,
# or a narrowing of one (`gh auth *` under `gh *`); a project adds its own in
# PROJECT_EXCLUSION_ALLOWLIST, where they still pass the runs-anything check.
EXCLUDED_COMMAND_ALLOWLIST = frozenset(
    {
        "gh *",
        "roborev *",
        # One launcher form per dispatcher. `vetted-op-checks` runs inside the
        # sandbox and is never excluded.
        f"{VETTED_OPS_LAUNCHER} vetted-op-read *",
        *VETTED_OP_LABEL_EXCLUSIONS,
        f"{VETTED_OPS_LAUNCHER} vetted-op-tracker *",
        f"{VETTED_OPS_LAUNCHER} vetted-op-tracker-batch *",
        f"{VETTED_OPS_LAUNCHER} vetted-op-tracker-batch-unprompted *",
        f"{VETTED_OPS_LAUNCHER} vetted-op-git *",
        *VETTED_OP_CLOUD_EXCLUSIONS,
        *VETTED_OP_GRANT_EXCLUSIONS,
        f"{VETTED_OPS_LAUNCHER} vetted-op *",
        ADVERSARIAL_REVIEW_EXCLUSION,
        CVE_TOOL_EXCLUSION,
        "~/.claude/scripts/magpie-run-evals.sh *",
    }
)
# Interpreters, matched with any version suffix (`python3.12`, `node22`).
_VERSIONED_INTERPRETER = re.compile(r"(python|pypy|node|ruby|perl|php)[0-9.]*")
_ENV_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
# Package managers whose subcommands fetch or run code (`npm exec`, `pnpm dlx`,
# install hooks, project scripts); only these read-only ones stay legal.
_PACKAGE_MANAGER_READS = {
    "npm": {"--version", "-v", "--help", "ls", "list", "view", "outdated", "audit"},
    "pnpm": {"--version", "-v", "--help", "ls", "list", "view", "outdated", "audit"},
    "yarn": {"--version", "-v", "--help", "list", "info", "outdated", "audit"},
    "pipx": {"--version", "--help", "-h", "list", "environment"},
}
# Where the sandbox lets every command write, whatever allowWrite says.
_IMPLICIT_WRITABLE = ("/tmp", "/private/tmp", "/var/folders", "/private/var/folders")


def uses_hook_manager(
    project_root: Path | None, config_files: tuple[str, ...], nested: bool, marker: str
) -> bool:
    """Whether the project uses a hook manager (tools/hook-manager/README.md#detection).

    It does when one of the manager's config files sits at its root, is
    tracked anywhere below it (for a manager with nested workspace configs),
    or one of its installed git hooks runs the manager (an install with a
    custom config path). With no project to look at, every manager counts:
    the settings may serve a project that uses it.
    """
    if project_root is None:
        return True
    if any((project_root / name).is_file() for name in config_files):
        return True
    git = ["git", "-C", str(project_root)]
    if nested:
        tracked = _git_output([*git, "ls-files", "-z", "--", *(f":(glob)**/{name}" for name in config_files)])
        if tracked:
            return True
    common = _git_output([*git, "rev-parse", "--path-format=absolute", "--git-common-dir"]).strip()
    hooks = Path(common) / "hooks" if common else project_root / ".git" / "hooks"
    try:
        candidates = [h for h in hooks.iterdir() if h.is_file() and not h.name.endswith(".sample")]
    except OSError:
        return False
    for hook in candidates:
        try:
            if marker in hook.read_text(encoding="utf-8", errors="replace"):
                return True
        except OSError:
            continue
    return False


def _pnpm_home_name(home: str) -> str | None:
    """The project's name in a sandbox home spelled exactly as the dispatcher
    recognises it (``~/.local/share/pnpm-sandbox/<name>`` or its absolute
    ``$HOME`` form, nothing to normalise away), else None."""
    for root in (PNPM_SANDBOX_ROOT, os.path.expanduser(PNPM_SANDBOX_ROOT)):
        if home.startswith(root + "/"):
            name = home[len(root) + 1 :]
            return name if PNPM_HOME_NAME.fullmatch(name) else None
    return None


def _pnpm_home_errors(env: dict[str, Any], writable: tuple[str, ...]) -> list[str]:
    """What is wrong with a pnpm project's sandbox home and cache (see PNPM_SANDBOX_ROOT)."""
    home = env.get("PNPM_HOME")
    if not isinstance(home, str) or not home:
        return [
            (
                f"env.PNPM_HOME: missing; set it to {PNPM_SANDBOX_HOME} (and grant writes to it) so "
                "sandboxed pnpm has a home of its own instead of failing on the host's"
            )
        ]
    if _pnpm_home_name(home) is None:
        return [
            (
                f"env.PNPM_HOME: {home!r} must be exactly {PNPM_SANDBOX_HOME}, a directory of this project's "
                "own named after it (lower-case letters, digits, '.', '_', '-'), spelled with ~/ and nothing "
                "to normalise away: the project's git hooks run the packages in it outside the sandbox, and "
                "the git-hook dispatcher recognises it only in that spelling"
            )
        ]
    errors = []
    if not _is_writable(os.path.expanduser(home), writable):
        errors.append(
            f"sandbox.filesystem.allowWrite: missing {home!r}; sandboxed pnpm cannot write its home "
            "(add it to allowRead too)"
        )
    cache = env.get("npm_config_cache_dir")
    if cache != f"{home}/cache":
        errors.append(f"env.npm_config_cache_dir: {cache!r} must be exactly {home}/cache, inside PNPM_HOME")
    return errors


def _git_output(cmd: list[str]) -> str:
    """A git command's stdout, or "" when git is missing or the command fails."""
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)
    except OSError, subprocess.SubprocessError:
        return ""
    return result.stdout if result.returncode == 0 else ""


def _expand(path: str, project_root: Path | None) -> str | None:
    """``path`` as an absolute, normalised string, or None when it is relative
    and there is no project root to anchor it to."""
    expanded = os.path.expanduser(path)
    if not os.path.isabs(expanded):
        if project_root is None:
            return None
        expanded = os.path.join(str(project_root), expanded)
    return os.path.normpath(expanded)


def _is_writable(path: str, writable: tuple[str, ...]) -> bool:
    return any(path == root or path.startswith(root.rstrip("/") + "/") for root in writable)


def _writable_roots(allow_write: list[str], project_root: Path | None) -> tuple[str, ...]:
    """The directories the agent can write to: the sandbox's ``allowWrite``
    entries (and the working directories, which the sandbox also makes
    writable) and the project itself."""
    entries = [e for e in allow_write if isinstance(e, str)] + ["."]
    roots = tuple(r for r in (_expand(e, project_root) for e in entries) if r is not None)
    return roots + _IMPLICIT_WRITABLE


def _is_outside_pin(path: str, writable: tuple[str, ...] = ()) -> bool:
    """A path the agent cannot edit: `~/...` or absolute, and not under a
    directory the agent can write to.

    A relative path (`.`, `./x`) names something in the checkout, and uv builds
    a pinned project before running it, so its build backend and entry points
    are the agent's. So is a script or project under ``allowWrite``.
    """
    if not (path.startswith("~/") or path.startswith("/")) or ".." in path.split("/"):
        return False
    return not _is_writable(os.path.normpath(os.path.expanduser(path)), writable)


def _read_project_exclusions(project_root: Path | None) -> tuple[frozenset[str], str | None]:
    """The project's own allowed exclusions, and an error when its file exists
    but cannot be read."""
    if project_root is None:
        return frozenset(), None
    path = project_root / PROJECT_EXCLUSION_ALLOWLIST
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return frozenset(), None
    except (OSError, UnicodeDecodeError) as exc:
        return frozenset(), f"{PROJECT_EXCLUSION_ALLOWLIST}: cannot be read ({exc})"
    return frozenset(s for s in (line.strip() for line in lines) if s and not s.startswith("#")), None


def _direct_uv_launch(command: str) -> str | None:
    """The launcher exclusion to use when ``command`` starts a tool that has a
    launcher with ``uv``/``uvx`` pinned to its stable path instead, or None.

    Either base spelling counts: the literal ``~`` and a resolved absolute home.
    """
    words = command.strip().split()
    for runner in VETTED_OPS_UV_RUNNERS:
        n = len(runner)
        if tuple(words[:n]) == runner and len(words) > n:
            path = words[n].rstrip("/")
            for base, form in LAUNCHER_FORMS.items():
                if path.endswith(base.removeprefix("~")):
                    return form
    return None


def _is_allowed_exclusion(entry: str, allowed: frozenset[str]) -> bool:
    """``entry`` is an allowed exclusion or a narrowing of one: the same
    command with more of its arguments named (``gh auth *`` under ``gh *``)."""
    text = entry.strip()
    # Claude Code's legacy prefix form `cmd:*` means the same as `cmd *`.
    if text.endswith(":*"):
        text = text[:-2] + " *"
    for pattern in allowed:
        if text == pattern:
            return True
        if pattern.endswith(" *") and (text == pattern[:-2] or text.startswith(pattern[:-1])):
            return True
    return False


def _has_glob(word: str) -> bool:
    return any(c in word for c in "*?[")


# gh commands with no subcommand that writes to GitHub, so a rule may leave the
# rest of the line open. Any other name counts as a group with writes: a group a
# later gh adds, an alias or an extension is not known here.
_GH_READ_ONLY_COMMANDS = frozenset(
    {
        "attestation", "at", "browse", "completion", "help", "licenses", "org",
        "ruleset", "rs", "search", "status", "version",
    }
)  # fmt: skip
# Groups inside a group, with writing subcommands of their own.
_GH_NESTED_GROUPS = frozenset(
    {
        ("codespace", "ports"),
        ("cs", "ports"),
        ("event", "subscription"),
        ("issue", "artifact"),
        ("repo", "autolink"),
        ("repo", "deploy-key"),
    }
)
# Read subcommands no writing one starts with, so `gh pr view*` opens nothing else.
_GH_READ_SUBCOMMANDS = frozenset(
    {"checks", "diff", "field-list", "item-list", "list", "status", "view", "watch"}
)
# Runs whichever installed extension the next word names.
_GH_EXTENSION_EXEC = frozenset({("extension", "exec"), ("extensions", "exec"), ("ext", "exec")})


def _shell_words(command: str) -> tuple[list[str], bool]:
    """The words of ``command`` as the shell reads them, without quotes and backslashes.

    The second value is False when a quote or a last backslash has no partner;
    the words are then a best effort with those characters taken out.
    """
    try:
        return shlex.split(command), True
    except ValueError:
        return re.sub(r"[\"'\\]", "", command).split(), False


def _gh_words(words: list[str]) -> list[str]:
    """``words`` from ``gh`` on, or none when they do not start gh.

    `/opt/homebrew/bin/gh pr *` and `GH_REPO=o/r gh pr *` run gh as well, and so
    do `GH` on a file system that ignores case and `gh.exe` on Windows.
    """
    while words and _ENV_ASSIGNMENT.match(words[0]):
        words = words[1:]
    if not words:
        return []
    name = re.split(r"[/\\]", words[0])[-1].lower().replace(".exe", "")
    return [name, *words[1:]] if name in ("gh", "gh*") else []


def _gh_command_left_open(args: list[str]) -> bool:
    """Whether a rule for ``gh`` with ``args`` leaves open which command runs.

    Nothing but ``gh``, a name cut short (``gh pr*``), options before the
    command (``gh -R o/r *``), or a group whose subcommand is open
    (``gh pr *``, ``gh repo deploy-key *``) when it has writing ones.
    ``gh api`` has no subcommands and is judged on its own.
    """
    if not args or "*" in args[0]:
        return True
    open_ended = args[-1].endswith("*")
    if args[0].startswith("-"):
        return open_ended
    if args[0] == "api" or args[0] in _GH_READ_ONLY_COMMANDS:
        return False
    path = (args[0],)
    rest = iter(args[1:])
    for word in rest:
        # gh accepts a group's `-R <repo>` before the subcommand too.
        if word in ("-R", "--repo") and "*" not in next(rest, "*"):
            continue
        if re.match(r"--repo=|-R.", word) and "*" not in word:
            continue
        if word.startswith("-"):
            return open_ended
        if "*" in word:
            return word.rstrip("*") not in _GH_READ_SUBCOMMANDS
        path = (*path, word)
        if path in _GH_EXTENSION_EXEC:
            return open_ended
        if path not in _GH_NESTED_GROUPS:
            return False
    return False


def _runs_anything(command: str, writable: tuple[str, ...] = ()) -> bool:
    """Whether ``command`` (a rule pattern) can launch arbitrary code.

    A shell or interpreter by name or path, a bare ``*``, an option where a
    command should be, or a package runner not pinned to a path. A pinned
    runner (``uv run --project <path> ...``, ``uvx --from <path> ...`` with an
    absolute or ``~/`` path, the vetted-ops forms) is judged by the command it
    runs, so wrapping a shell in one does not help. Any other ``uv``
    subcommand counts, since sync, lock, pip and build run a project's build
    backend. A command word that is a path runs that file, so it counts unless
    the path is outside the checkout and every ``writable`` directory.
    """
    text = command.strip()
    # Claude Code's legacy prefix form `cmd:*` means the same as `cmd *`.
    if text.endswith(":*"):
        text = text[:-2] + " *"
    words = text.split()
    # `LC_ALL=C *` runs whatever follows the assignments.
    while words and _ENV_ASSIGNMENT.match(words[0]):
        words = words[1:]
    # A glob in the command word (`bash*`, `b*`) matches a launcher too.
    if not words or words[0].startswith("-") or _has_glob(words[0]):
        return True
    head = words[0].rstrip(":").rsplit("/", 1)[-1]
    if "/" in words[0] and not _is_outside_pin(words[0].rstrip(":"), writable):
        return True
    # Likewise in a runner's subcommand or pin position (`uv run*`, `uvx*`,
    # `uv run --proj*`); a glob in a plain subcommand's arguments is harmless.
    if head in ("uv", "uvx", "pipx") and len(words) > 1 and _has_glob(words[1]):
        return True
    if head == "uv" and len(words) > 2 and words[1] in ("run", "tool") and _has_glob(words[2]):
        return True
    # Global options can precede the subcommand (`uv --offline run *`), so an
    # option where the subcommand belongs counts as unpinned. Only the bare
    # informational forms (`uv --version`) stay legal.
    if head == "uv" and len(words) > 1 and words[1].startswith("-"):
        return not (len(words) == 2 and words[1] in ("--version", "-V", "--help", "-h"))
    if head == "uv" and len(words) > 2 and words[1] == "tool" and words[2].startswith("-"):
        return True
    if head in ANY_COMMAND_LAUNCHERS or _VERSIONED_INTERPRETER.fullmatch(head):
        return True
    if head == "uv":
        # Every uv subcommand but `run` with an outside pin can execute code
        # from a project the agent edits (sync, lock, pip, build run its build
        # backend), so only that form and the bare informational one are legal.
        if len(words) == 2 and words[1] in ("--version", "-V", "--help", "-h"):
            return False
        if len(words) < 5 or words[1:3] != ["run", "--project"] or not _is_outside_pin(words[3], writable):
            return True
        return _runs_anything(" ".join(words[4:]), writable)
    if head == "uvx":
        if len(words) < 4 or words[1] != "--from" or not _is_outside_pin(words[2], writable):
            return True
        return _runs_anything(" ".join(words[3:]), writable)
    if head in _PACKAGE_MANAGER_READS:
        return not (len(words) == 2 and words[1] in _PACKAGE_MANAGER_READS[head])
    return False


# ---------------------------------------------------------------------------
# Path normalisation
# ---------------------------------------------------------------------------


def _normalise(path: str) -> str:
    """Make equivalent path spellings compare the same.

    Trailing and repeated slashes and ``.`` segments name the same path, so
    they are dropped. ``..`` segments are left as written: resolving them
    lexically would be wrong across symlinks and could cancel ``~``.
    """
    head, *rest = path.split("/")
    parts = [part for part in rest if part not in ("", ".")]
    if not head:
        return "/" + "/".join(parts)
    return "/".join([head, *parts])


def _normalised_set(paths: list[str]) -> set[str]:
    return {_normalise(p) for p in paths}


def _under(path: str, root: str) -> bool:
    """Whether ``path`` is ``root`` or a descendant, by whole components."""
    root = root.rstrip("/")
    return path == root or path.startswith(root + "/")


def _tilde_form(path: str) -> str:
    """Spell a normalised path under the home directory with a leading ``~``.

    Settings name home paths both ways (``~/.gnupg`` and ``/Users/me/.gnupg``),
    and the sandbox treats them alike, so a check comparing against a ``~``
    path has to as well.
    """
    home = _normalise(os.path.expanduser("~"))
    if home in ("", "/", "~"):
        return path
    if path == home or path.startswith(home + "/"):
        return "~" + path[len(home) :]
    return path


def _is_home_ancestor(path: str) -> bool:
    """Whether ``path`` is a standard home parent or strict ancestor of ``~``.

    Opening ``/Users`` on macOS or ``/home`` on Linux re-opens ``~/`` and every
    credential inside it, while remaining outside ``_tilde_form``'s rewrite.
    Both standard platform home parents are always refused regardless of the
    linting host's ``HOME``; ``/`` is excluded here because
    ``FORBIDDEN_ALLOW_READ`` and ``FORBIDDEN_ALLOW_WRITE`` already forbid it.
    """
    normalised = _normalise(path)
    if normalised in ("", "/"):
        return False
    if normalised in STANDARD_HOME_PARENTS:
        return True
    home = _normalise(os.path.expanduser("~"))
    if home in ("", "/", "~"):
        return False
    return normalised != home and _under(home, normalised)


def _allowed_read_subpath(path: str) -> bool:
    """Whether a normalised allowRead entry is the Docker CLI carve-out."""
    return any(_under(path, _normalise(allowed)) for allowed in ALLOWED_READ_SUBPATHS)


def _glob_reaches(entry: str, target: str) -> bool:
    """Whether a glob ``entry`` can match ``target``, a directory above it or a
    path inside it, compared segment by segment (``~/*`` matches ``~/.ssh``).
    An absolute pattern (``/Users/*/.ssh``) is compared with the real home path.
    Entries without a glob are compared as paths instead."""
    if not _has_glob(entry):
        return False
    if entry.startswith("/") and target.startswith("~/"):
        target = _normalise(os.path.expanduser("~")) + target[1:]
    for given, wanted in zip(entry.split("/"), target.split("/"), strict=False):
        if given == "**":
            return True
        if not fnmatch.fnmatchcase(wanted, given):
            return False
    return True


def _deny_covers(entry: str, target: str) -> bool:
    """Whether a denyRead ``entry`` hides ``target``: the entry is the target
    or an ancestor of it, segment by segment (globs allowed; a ``<uid>``
    target segment stands for the current user's uid, so ``/run/user/0``
    does not cover it for uid 1000, while on a platform without that call
    it stays literal)."""
    expanded = os.path.expanduser(entry)
    if not os.path.isabs(expanded):
        return False
    entry_parts = [p for p in os.path.normpath(expanded).split("/") if p]
    target_parts = [p for p in target.split("/") if p]
    getuid = getattr(os, "getuid", None)
    uid = "<uid>" if getuid is None else str(getuid())
    return len(entry_parts) <= len(target_parts) and all(
        fnmatch.fnmatchcase(str(uid) if t == "<uid>" else t, e)
        for e, t in zip(entry_parts, target_parts, strict=False)
    )


# ---------------------------------------------------------------------------
# Deep diff — set semantics on known list-typed keys, equality elsewhere
# ---------------------------------------------------------------------------

# Keys whose values are lists treated as sets (order/duplicates do not
# matter for security semantics).
SET_LIST_KEYS = {
    "denyRead",
    "allowRead",
    "allowWrite",
    "allowedDomains",
    "excludedCommands",
    "allow",
    "deny",
    "ask",
}


def deep_diff(actual: Any, expected: Any, path: str = "$") -> list[str]:
    """Return human-readable diff lines; empty list means the two trees match."""
    diffs: list[str] = []
    if type(actual) is not type(expected):
        return [
            (
                f"{path}: type mismatch "
                f"(settings has {type(actual).__name__}, expected has {type(expected).__name__})"
            )
        ]
    if isinstance(actual, dict):
        assert isinstance(expected, dict)
        keys = sorted(set(actual) | set(expected))
        for k in keys:
            if k not in actual:
                diffs.append(f"{path}.{k}: missing in settings (present in expected)")
            elif k not in expected:
                diffs.append(f"{path}.{k}: extra in settings (not in expected)")
            else:
                diffs.extend(deep_diff(actual[k], expected[k], f"{path}.{k}"))
    elif isinstance(actual, list):
        assert isinstance(expected, list)
        leaf = path.rsplit(".", 1)[-1]
        if leaf in SET_LIST_KEYS:
            sa, se = set(actual), set(expected)
            for x in sorted(sa - se):
                diffs.append(f"{path}: extra entry in settings: {x!r}")
            for x in sorted(se - sa):
                diffs.append(f"{path}: missing entry in settings: {x!r}")
        elif actual != expected:
            diffs.append(f"{path}: list mismatch (settings={actual!r}, expected={expected!r})")
    elif actual != expected:
        diffs.append(f"{path}: settings={actual!r} expected={expected!r}")
    return diffs


# ---------------------------------------------------------------------------
# Floor + local template
# ---------------------------------------------------------------------------


def merge_layers(floor: dict[str, Any], local: dict[str, Any]) -> dict[str, Any]:
    """Merge settings the way Claude Code layers the local file over the project one.

    Lists concatenate (de-duplicated, floor first); objects merge recursively.
    A scalar both layers set is left to ``split_errors`` to report, so the
    floor's value is kept here.
    """
    merged: dict[str, Any] = dict(floor)
    for key, value in local.items():
        base = merged.get(key)
        if isinstance(base, dict) and isinstance(value, dict):
            merged[key] = merge_layers(base, value)
        elif isinstance(base, list) and isinstance(value, list):
            combined = list(base)
            combined.extend(item for item in value if item not in combined)
            merged[key] = combined
        elif key not in merged:
            merged[key] = value
    return merged


def split_errors(floor: dict[str, Any], local: dict[str, Any]) -> list[str]:
    """Rules that keep the floor/local split meaningful.

    - The floor holds every ``deny`` and ``ask``: a local rule can only add, and
      nobody's local file can weaken a protective rule.
    - The floor's only ``allow`` entries are MCP tools, derived from the
      families the project adopted (``setup`` writes them), the
      ``vetted-op-read`` launcher rule a vetted-ops project must never be prompted for,
      and the ``vetted-op-label`` launcher rule, which refuses every guarded label;
      every other allow is a local convenience.
    - The local template carries no MCP allows (they come from the family
      registry for families installed on one machine) and no scalar the floor
      sets: a local scalar overrides the committed one, so a local
      ``sandbox.enabled: false`` would switch the sandbox off.
    """
    errors: list[str] = []
    perms_floor = floor.get("permissions", {}) or {}
    perms_local = local.get("permissions", {}) or {}
    for rule in perms_floor.get("allow", []) or []:
        if not (
            isinstance(rule, str)
            and (
                rule.startswith("mcp__")
                or rule in REQUIRED_VETTED_OP_READ_ALLOW
                or rule == VETTED_OP_LABEL_ALLOW
            )
        ):
            errors.append(
                f"floor permissions.allow: {rule!r} is neither a derived MCP tool nor the vetted-op-read "
                "or vetted-op-label launcher rule; move it to the local template"
            )
    for key in ("deny", "ask"):
        for rule in perms_local.get(key, []) or []:
            errors.append(f"local template permissions.{key}: {rule!r} belongs in the floor")
    for rule in perms_local.get("allow", []) or []:
        if isinstance(rule, str) and rule.startswith("mcp__"):
            errors.append(
                f"local template permissions.allow: {rule!r} is an MCP tool; "
                "MCP allows are derived from the family registry"
            )
    errors.extend(override_errors(floor, local, label="local template"))
    return errors


def override_errors(
    floor: dict[str, Any], local: dict[str, Any], *, label: str, path: str = "$"
) -> list[str]:
    """Scalars the local layer sets differently from the floor.

    Claude Code lets a local scalar replace the committed one, so a different
    value is an override of a control (``sandbox.enabled: false`` switches the
    sandbox off); an equal one, as ``/sandbox`` may write, is harmless.
    """
    errors: list[str] = []
    for key, value in local.items():
        if key not in floor or key == "$schema":
            continue
        base = floor[key]
        if isinstance(base, dict) and isinstance(value, dict):
            errors.extend(override_errors(base, value, label=label, path=f"{path}.{key}"))
        elif not (isinstance(base, list) and isinstance(value, list)) and value != base:
            errors.append(f"{label} {path}.{key}: overrides a value the floor sets")
    return errors


# ---------------------------------------------------------------------------
# Invariant checks
# ---------------------------------------------------------------------------


def check_invariants(settings: dict[str, Any], project_root: Path | None = None) -> list[str]:
    """Return list of invariant violations; empty list means OK.

    ``project_root``, when given, anchors the gateway-run-directory
    exemption for daemon-socket entries in ``allowUnixSockets``: an entry is
    exempt only when it resolves to exactly
    ``<project_root>/.apache-magpie-local/run/<name>`` (adopted project) or
    ``<git-common-dir>/apache-magpie/run/<worktree-id>/<name>`` (not adopted;
    ``<worktree-id>`` is ``main`` or the linked worktree's gitdir name; the common
    directory is ``.git`` in a main checkout and the main checkout's
    ``.git`` in a linked worktree) -- the two places the container gateway
    serves from by default (``layers.run_dir_candidates``). Without a
    ``project_root`` (the default), the exemption falls back to an
    unanchored suffix match on the parent directory string, and a decoy
    path such as ``/tmp/evil/.apache-magpie-local/run/podman.sock`` is
    indistinguishable from a legitimate project-scoped socket -- both end
    in the same suffix -- so it is accepted. This residual is documented
    in ``tools/sandbox-lint/README.md`` under Residual risk. The CLI entry
    point always knows the project root and passes it; only a caller that
    invokes this function directly without one inherits the residual.

    The anchored comparison itself is lexical (``os.path.normpath`` on the
    two path strings), not a filesystem-resolved one: it never calls
    ``Path.resolve()`` or otherwise touches disk. A ``project_root`` (or an
    ``allowUnixSockets`` entry) reached through a symlink can therefore make
    a legitimate absolute entry compare as off-root and get flagged even
    though it is fine on disk. This fails closed -- a false positive here is
    a lint the maintainer has to explain, not a bypassed daemon-socket
    check -- so it is an accepted trade-off, not a bug to silence with
    ``resolve()``.
    """
    errors: list[str] = []

    sandbox = settings.get("sandbox")
    if not isinstance(sandbox, dict):
        return ["sandbox: missing or not an object"]

    if sandbox.get("enabled") is not True:
        errors.append("sandbox.enabled: must be true")
    if sandbox.get("enableWeakerNestedSandbox"):
        errors.append(
            "sandbox.enableWeakerNestedSandbox: must not be set (it drops most of the sandbox's isolation)"
        )
    if settings.get("disableAllHooks"):
        errors.append("disableAllHooks: must not be set (it switches off agent-guard and every other hook)")

    fs_settings = sandbox.get("filesystem")
    perms_settings = settings.get("permissions")
    work_dirs = (
        (perms_settings.get("additionalDirectories", []) or []) if isinstance(perms_settings, dict) else []
    )
    writable = _writable_roots(
        ((fs_settings.get("allowWrite", []) or []) if isinstance(fs_settings, dict) else [])
        + list(work_dirs),
        project_root,
    )
    # The fixed path every vetted-ops and adversarial-review exclusion runs from.
    magpie_dir = os.path.normpath(os.path.expanduser("~/.claude/magpie"))
    for entry in work_dirs:
        expanded = _expand(entry, project_root) if isinstance(entry, str) else None
        if expanded is not None and (
            _is_writable(magpie_dir, (expanded,)) or _is_writable(expanded, (magpie_dir,))
        ):
            errors.append(
                f"permissions.additionalDirectories: {entry!r} makes the vetted-ops checkout writable, "
                "and its commands run outside the sandbox; remove it (sandbox-add-project-root.sh "
                "removes the ~/.claude/magpie entry it once added; remove any other by hand)"
            )

        if expanded is not None:
            for credential_dir in CLOUD_CREDENTIAL_DIRS:
                directory = os.path.normpath(os.path.expanduser(credential_dir))
                if _under(expanded, directory) or _under(directory, expanded):
                    errors.append(
                        f"permissions.additionalDirectories: {entry!r} opens cloud credentials in {credential_dir}"
                    )
                    break
            else:
                for credential_dir in sorted(
                    (FORBIDDEN_ALLOW_READ | FORBIDDEN_ALLOW_WRITE) - {"~/", "/"} - set(CLOUD_CREDENTIAL_DIRS)
                ):
                    directory = os.path.normpath(os.path.expanduser(credential_dir))
                    if _under(expanded, directory) or _under(directory, expanded):
                        errors.append(
                            f"permissions.additionalDirectories: {entry!r} opens credentials in {credential_dir}"
                        )
                        break
                else:
                    if _is_home_ancestor(expanded):
                        errors.append(
                            f"permissions.additionalDirectories: {entry!r} is an ancestor of '~/' "
                            "(opens credentials)"
                        )

    # uv's interpreters, tool venvs and credentials, which uv runs outside the
    # sandbox for hooks, MCP servers and the excluded uvx / uv run commands: a
    # sandboxed command able to write there plants code that runs unsandboxed.
    uv_data_dir = os.path.normpath(os.path.expanduser("~/.local/share/uv"))
    for key, entries in (
        (
            "sandbox.filesystem.allowWrite",
            (fs_settings.get("allowWrite", []) or []) if isinstance(fs_settings, dict) else [],
        ),
        ("permissions.additionalDirectories", work_dirs),
    ):
        for entry in entries:
            expanded = _expand(entry, project_root) if isinstance(entry, str) else None
            if expanded is not None and (
                _is_writable(uv_data_dir, (expanded,)) or _is_writable(expanded, (uv_data_dir,))
            ):
                errors.append(
                    f"{key}: {entry!r} makes ~/.local/share/uv writable, and the interpreters and tools "
                    "under it run outside the sandbox; keep it in allowRead only "
                    "(sandbox-add-project-root.sh removes the write it once added)"
                )

    # A sandboxed hook manager must not share the home a terminal's git hooks
    # run from: env.<HOME> (which only Claude Code's own commands see) points
    # it at a directory of its own, outside the default home. Only for the
    # managers the project uses; the default-home deny is required for every
    # manager (REQUIRED_PERMISSIONS_DENY).
    env = settings.get("env")
    for tool, var, default, sandbox_home, files, nested, marker, expands_tilde in HOOK_MANAGER_HOMES:
        if not uses_hook_manager(project_root, files, nested, marker):
            continue
        given = env.get(var) if isinstance(env, dict) else None
        default_home = os.path.normpath(os.path.expanduser(default))
        if not expands_tilde:
            # The tool keeps `~` literal, so the committed settings cannot name
            # its sandbox home: the absolute path is per machine and comes from
            # sandbox-add-project-root.sh in the project-local settings. The
            # file exists only where the helper ran, so an absent value is not
            # an error: a sandboxed run without it fails against the denied
            # default home instead of writing the home a terminal's commits use.
            if not isinstance(given, str) or not given:
                continue
            if not os.path.isabs(given):
                errors.append(
                    f"env.{var}: {given!r} must be an absolute path; {tool} does not expand ~, so "
                    "this value would resolve under the working directory. Run "
                    "sandbox-add-project-root.sh to write it"
                )
                continue
            expanded_home: str | None = os.path.normpath(given)
        else:
            expanded_home = _expand(given, project_root) if isinstance(given, str) and given else None
        if expanded_home is None:
            errors.append(
                f"env.{var}: missing; set it to {sandbox_home} so sandboxed {tool} does not "
                "write the hook environments a terminal's commits run outside the sandbox"
            )
        elif _is_writable(expanded_home, (default_home,)) or _is_writable(default_home, (expanded_home,)):
            errors.append(
                f"env.{var}: {given!r} overlaps {default}, the home a terminal's git hooks "
                f"run from outside the sandbox; use {sandbox_home}"
            )

    # No settings may make every project's sandboxed pnpm home writable,
    # whether or not this project uses pnpm: those homes hold the packages
    # each project's git hooks run outside the sandbox.
    pnpm_root = os.path.normpath(os.path.expanduser(PNPM_SANDBOX_ROOT))
    if _is_writable(pnpm_root, writable):
        errors.append(
            f"sandbox.filesystem.allowWrite: covers {PNPM_SANDBOX_ROOT} itself, so every project's "
            f"sandboxed pnpm home is writable here; grant only this checkout's {PNPM_SANDBOX_HOME}"
        )
    env_dict = env if isinstance(env, dict) else {}
    for key in env_dict:
        name = key.lower().replace("-", "_")
        if name in PNPM_MOVED_DIRS:
            errors.append(
                f"env.{key}: remove it; pnpm keeps this directory inside PNPM_HOME, the only place "
                "this project's grant covers and the git-hook dispatcher recognises"
            )

    # Sandboxed pnpm gets a home of its own for this project, holding its
    # tools, cache and content store: only for a project
    # that uses pnpm (a lockfile or workspace file, or a git hook that runs
    # it). With no project to inspect nothing is required: the shared baseline
    # leaves the env out, since npm warns about the npm_config_* names
    # everywhere else.
    if project_root is not None and uses_hook_manager(project_root, PNPM_FILES, True, "pnpm"):
        errors.extend(_pnpm_home_errors(env_dict, writable))

    # Same matching as a Bash allow rule (see `permissions.allow` below): a `*`
    # before the end also matches options spliced in at that position, and an
    # excluded command runs outside the sandbox once approved (the
    # adversarial-review exclusion once globbed the plugin version this way).
    project_exclusions, project_exclusions_error = _read_project_exclusions(project_root)
    if project_exclusions_error:
        errors.append(project_exclusions_error)
    allowed_exclusions = EXCLUDED_COMMAND_ALLOWLIST | project_exclusions
    for entry in sandbox.get("excludedCommands", []) or []:
        if isinstance(entry, str) and (launcher_form := _direct_uv_launch(entry)):
            errors.append(
                f"sandbox.excludedCommands: {entry!r} starts its tool through uv directly, which "
                "runs it from the sandbox-writable ~/.cache/uv; exclude the launcher form "
                f"{launcher_form!r} instead (docs/designs/2026-12-08-vetted-ops-uv-cache.md)"
            )
        elif isinstance(entry, str) and not _is_allowed_exclusion(entry, allowed_exclusions):
            errors.append(
                f"sandbox.excludedCommands: {entry!r} is not on the exclusion allowlist; an excluded "
                "command runs outside the sandbox, so only the framework's own exclusions are accepted. "
                f"Add it to {PROJECT_EXCLUSION_ALLOWLIST} once reviewed"
            )
        if isinstance(entry, str) and _runs_anything(entry, writable):
            errors.append(
                f"sandbox.excludedCommands: {entry!r} would run arbitrary commands outside the sandbox"
            )
        if isinstance(entry, str) and "*" in entry[:-1]:
            errors.append(
                f"sandbox.excludedCommands: {entry!r} has a '*' before the end of the command, "
                "so any options inserted at that position also run outside the sandbox; "
                "name the exact value there and use '*' only at the end"
            )

    fs = sandbox.get("filesystem")
    if not isinstance(fs, dict):
        errors.append("sandbox.filesystem: missing or not an object")
    else:
        deny_read = _normalised_set(fs.get("denyRead", []) or [])
        for required in REQUIRED_DENY_READ:
            if _normalise(required) not in deny_read:
                errors.append(
                    f"sandbox.filesystem.denyRead: must contain {required!r} "
                    "(otherwise allowRead expands across the full filesystem)"
                )

        allow_read = _normalised_set(fs.get("allowRead", []) or [])
        # Absolute spellings of home paths count as their `~` form.
        read_home = {_tilde_form(e) for e in allow_read}
        for forbidden in FORBIDDEN_ALLOW_READ:
            if _normalise(forbidden) in read_home:
                errors.append(
                    f"sandbox.filesystem.allowRead: must not contain {forbidden!r} (credential/root path)"
                )
        # The credential root also covers its whole subtree: reading
        # `~/.ssh/id_ed25519` hands over the key although it is not `~/.ssh`.
        # `~/` and `/` stay exact-match only, since every path is under them,
        # and the Docker CLI sub-trees are the one intended exception.
        for entry in read_home:
            for forbidden in FORBIDDEN_ALLOW_READ:
                root = _normalise(forbidden)
                if root in ("~", "/") or entry == root:
                    continue
                if entry.startswith(root + "/") and not _allowed_read_subpath(entry):
                    errors.append(
                        f"sandbox.filesystem.allowRead: {entry!r} is under {forbidden!r} (credential/root path)"
                    )
                    break
        for entry in sorted(e for e in read_home if _is_home_ancestor(e)):
            errors.append(
                f"sandbox.filesystem.allowRead: {entry!r} is an ancestor of '~/' (credential/root path)"
            )
        # A credential directory inside a readable one (gpg's secret keys
        # under `~/.gnupg/`, or `~/.config/gh` / `~/.config/apache-magpie` /
        # `~/.config/uv/uv.toml` under `~/.config/`): naming it, or a path in
        # it, in allowRead opens it outright; an allowRead entry above it opens
        # it too unless denyRead names it.
        # Absolute spellings of home paths count as their `~` form.
        allow_home = {_tilde_form(e) for e in allow_read}
        deny_home = {_tilde_form(d) for d in deny_read}
        nested_deny_targets = tuple(
            dict.fromkeys(
                (
                    *NESTED_CREDENTIAL_DENY_READ,
                    *(p for p in sorted(FORBIDDEN_ALLOW_READ) if _normalise(p) not in ("~", "/")),
                )
            )
        )
        for nested in NESTED_CREDENTIAL_DENY_READ:
            target = _normalise(nested)
            for entry in sorted(e for e in allow_home if _under(e, target)):
                errors.append(f"sandbox.filesystem.allowRead: {entry!r} opens {nested!r} (credential path)")
        for nested in nested_deny_targets:
            target = _normalise(nested)
            # The deny has to sit below the allowRead entry: one at or above
            # it is the very path the entry re-opens.
            for entry in sorted(
                e for e in allow_home if e not in ("~", "/") and e != target and _under(target, e)
            ):
                if not any(d != entry and _under(d, entry) and _under(target, d) for d in deny_home):
                    errors.append(
                        f"sandbox.filesystem.denyRead: must contain {nested!r}, since allowRead "
                        f"{entry!r} would otherwise open it (credential path)"
                    )

        # The sandbox also takes globs, which name a credential path without
        # spelling it.
        for key, credential_roots in (
            ("allowRead", (*FORBIDDEN_ALLOW_READ, *NESTED_CREDENTIAL_DENY_READ)),
            ("allowWrite", FORBIDDEN_ALLOW_WRITE),
        ):
            for entry in sorted({_tilde_form(e) for e in _normalised_set(fs.get(key, []) or [])}):
                if key == "allowRead" and _allowed_read_subpath(entry):
                    continue
                reached = sorted(
                    root
                    for root in map(_normalise, credential_roots)
                    if root not in ("~", "/") and _glob_reaches(entry, root)
                )
                if reached:
                    errors.append(
                        f"sandbox.filesystem.{key}: {entry!r} is a pattern that matches {', '.join(map(repr, reached))} "
                        "(credential path); name the directories you need"
                    )

        allow_write = _normalised_set(fs.get("allowWrite", []) or [])
        write_home = {_tilde_form(e) for e in allow_write}
        for forbidden in FORBIDDEN_ALLOW_WRITE:
            if _normalise(forbidden) in write_home:
                errors.append(
                    f"sandbox.filesystem.allowWrite: must not contain {forbidden!r} "
                    "(would permit credential overwrite)"
                )
        # As for allowRead, a credential root covers its subtree, and there is
        # no Docker CLI exception on the write side: the sandbox never needs to
        # overwrite `~/.docker/bin` either.
        for entry in write_home:
            for forbidden in FORBIDDEN_ALLOW_WRITE:
                root = _normalise(forbidden)
                if root in ("~", "/") or entry == root:
                    continue
                if entry.startswith(root + "/"):
                    errors.append(
                        f"sandbox.filesystem.allowWrite: {entry!r} is under {forbidden!r} "
                        "(would permit credential overwrite)"
                    )
                    break
        for entry in sorted(e for e in write_home if _is_home_ancestor(e)):
            errors.append(
                f"sandbox.filesystem.allowWrite: {entry!r} is an ancestor of '~/' "
                "(would permit credential overwrite)"
            )
        for entry in allow_write - allow_read:
            errors.append(
                f"sandbox.filesystem.allowWrite: contains {entry!r} which is not in allowRead "
                "(allowWrite must be a subset of allowRead)"
            )
        # `_normalise` leaves `..` as written, so `~/x/../.ssh` matches no
        # forbidden path although it names `~/.ssh` whenever `~/x` exists.
        # Refuse the segment instead of resolving it, as `_is_outside_pin` does.
        for key in ("allowRead", "allowWrite"):
            for entry in fs.get(key, []) or []:
                if isinstance(entry, str) and ".." in entry.split("/"):
                    errors.append(
                        f"sandbox.filesystem.{key}: {entry!r} has a '..' segment, which can name a "
                        "credential path the forbidden list does not match; write the path without it"
                    )
        # bubblewrap mounts a read-only allowRead parent over its writable
        # child, so every Bash call then fails creating its deny-write
        # placeholders ("Can't create file … Read-only file system"). Seen
        # under denyRead ~/; checked everywhere, failing closed.
        for read_entry in fs.get("allowRead", []) or []:
            parent = _expand(read_entry, project_root) if isinstance(read_entry, str) else None
            if parent is None or _is_writable(parent, writable):
                continue
            for write_entry in fs.get("allowWrite", []) or []:
                child = _expand(write_entry, project_root) if isinstance(write_entry, str) else None
                if child is not None and child.startswith(parent.rstrip("/") + "/"):
                    errors.append(
                        f"sandbox.filesystem.allowRead: {read_entry!r} is a parent of the allowWrite "
                        f"entry {write_entry!r}, which the sandbox then mounts read-only (seen under "
                        "denyRead ~/); list the specific directories under it instead"
                    )

    perms = settings.get("permissions")
    if not isinstance(perms, dict):
        errors.append("permissions: missing or not an object")
    else:
        deny = set(perms.get("deny", []) or [])
        for required in REQUIRED_PERMISSIONS_DENY:
            if required not in deny:
                errors.append(f"permissions.deny: must contain {required!r}")
        # Claude Code evaluates deny, then ask, then allow, and a matching ask
        # rule prompts even when a more specific allow rule also matches. A
        # catch-all gh ask rule therefore prompts on every read-only gh call
        # and silently defeats the read-only allow list; writes are listed
        # subcommand by subcommand instead.
        # A `*` in a Bash allow rule matches any characters, spaces included.
        # Anywhere but the end it therefore also matches options spliced in at
        # that position, which the rule then approves without a prompt (the
        # vetted-ops rules once globbed the plugin version this way).
        if perms.get("defaultMode") == "bypassPermissions":
            errors.append(
                "permissions.defaultMode: must not be 'bypassPermissions' (it switches every prompt off)"
            )
        # Without the lock, `--dangerously-skip-permissions` or a mid-session
        # mode switch can still turn every prompt off; "disable" refuses both.
        if perms.get("disableBypassPermissionsMode") != "disable":
            errors.append(
                "permissions.disableBypassPermissionsMode: must be 'disable' "
                "(otherwise --dangerously-skip-permissions switches every prompt off)"
            )
        for rule in perms.get("allow", []) or []:
            bare = isinstance(rule, str) and rule.replace(" ", "") == "Bash"
            inner = (
                rule[len("Bash(") : -1]
                if isinstance(rule, str) and rule.startswith("Bash(") and rule.endswith(")")
                else None
            )
            if bare or (inner is not None and _runs_anything(inner, writable)):
                errors.append(f"permissions.allow: {rule!r} approves every shell command without a prompt")
            # Claude Code's legacy prefix form `cmd:*` means the same as `cmd *`.
            command = (inner[:-2] + " *" if inner.endswith(":*") else inner) if inner else ""
            words, balanced = _shell_words(command)
            words = _gh_words(words)
            if words and not balanced:
                errors.append(
                    f"permissions.allow: {rule!r} has an unbalanced quote, so which gh command it approves "
                    "cannot be told; write the rule without quotes"
                )
            # The rule's end is open: anything can follow what it spells out.
            open_ended = bool(words) and words[-1].endswith("*")
            if words[:1] == ["gh*"] or (words[:1] == ["gh"] and _gh_command_left_open(words[1:])):
                errors.append(
                    f"permissions.allow: {rule!r} approves every gh command without a prompt, or a whole group "
                    "of them, writes included; allow the read subcommands one by one"
                )
            # A write flag can follow any `gh api` path the rule leaves open.
            if (
                words[:2] == ["gh", "api"] and (len(words) == 2 or words[2] == "graphql" or open_ended)
            ) or words[:2] == ["gh", "api*"]:
                errors.append(
                    f"permissions.allow: {rule!r} approves `gh api` calls that can write "
                    "(a GraphQL mutation, or any REST method) without a prompt; "
                    "route reads through vetted-ops instead"
                )
            if isinstance(rule, str) and rule.startswith("Bash(") and "*" in rule[:-2]:
                errors.append(
                    f"permissions.allow: {rule!r} has a '*' before the end of the command, "
                    "so it also approves any options inserted at that position; "
                    "name the exact value there and use '*' only at the end"
                )
        ask = set(perms.get("ask", []) or [])
        excluded = [e for e in sandbox.get("excludedCommands", []) or [] if isinstance(e, str)]
        errors.extend(_vetted_op_read_rules(perms, ask, deny, excluded))
        errors.extend(_vetted_op_writes_prompt(perms, ask, excluded))
        errors.extend(_cve_tool_prompts(perms, ask, deny, excluded))
        errors.extend(
            _launcher_cache_errors(
                [r for r in [*(perms.get("allow", []) or []), *ask, *excluded] if isinstance(r, str)], deny
            )
        )
        if "Bash(gh *)" in ask:
            errors.append(
                "permissions.ask: must not contain 'Bash(gh *)' (ask beats allow "
                "regardless of specificity, so it prompts on every read-only gh call; "
                "list the gh write subcommands one by one)"
            )

    # A daemon socket (docker.sock, podman.sock, or a podman API socket such
    # as podman-machine-default-api.sock) grants the sandboxed agent direct
    # control of the container runtime -- equivalent to host root on most
    # setups. The container gateway (tools/container-gateway) is the only
    # sanctioned path: it enforces its own policy in front of the real
    # socket, and its sockets live under .apache-magpie-local/run/ (adopted
    # project) or <git-common-dir>/apache-magpie/run/<worktree-id>/ (not adopted), never
    # the daemon's own well-known path.
    for domain in settings.get("sandbox", {}).get("network", {}).get("allowedDomains", []) or []:
        if isinstance(domain, str) and domain.strip() in ("*", "*.*"):
            errors.append(f"sandbox.network.allowedDomains: {domain!r} opens egress to every host")
    for entry in settings.get("sandbox", {}).get("network", {}).get("allowUnixSockets", []):
        stripped = entry.rstrip("/")
        name = stripped.rsplit("/", 1)[-1]
        parent = stripped.rsplit("/", 1)[0] if "/" in stripped else ""
        # macOS's filesystem is case-insensitive, so the sandbox treats
        # "Docker.sock" the same as "docker.sock"; match names the same way.
        name_cf = name.casefold()
        is_daemon = name_cf in ("docker.sock", "podman.sock") or name_cf.endswith("-api.sock")
        if not is_daemon:
            continue
        if project_root is not None:
            parent_path = Path(parent) if parent else Path()
            if not parent_path.is_absolute():
                parent_path = project_root / parent_path
            expected_parents = run_dir_candidates(project_root)
            is_exempt = any(
                os.path.normpath(str(parent_path)) == os.path.normpath(str(expected))
                for expected in expected_parents
            )
        else:
            head, _, wid = parent.rpartition("/")
            is_exempt = parent.endswith(f"{LOCAL_DIR}/{RUN_DIR_NAME}") or (
                head.endswith(f"/{GIT_HOME_NAME}/{RUN_DIR_NAME}") and valid_worktree_id(wid)
            )
        if not is_exempt:
            errors.append(
                f"sandbox.network.allowUnixSockets: {entry} names a container daemon socket; "
                "route through the container gateway (<project>/.apache-magpie-local/run/*.sock, "
                "or <git-common-dir>/apache-magpie/run/<worktree-id>/*.sock when the project has not adopted Magpie) instead"
            )

    if settings.get("sandbox", {}).get("network", {}).get("allowAllUnixSockets") is True:
        deny_entries = [
            e for e in ((fs.get("denyRead", []) or []) if isinstance(fs, dict) else []) if isinstance(e, str)
        ]
        for target in ALL_UNIX_SOCKETS_DENY_READ:
            if not any(_deny_covers(e, target) for e in deny_entries):
                errors.append(
                    f"sandbox.network.allowAllUnixSockets: true lets every sandboxed command connect to "
                    f"{target}; add it (or its directory) to sandbox.filesystem.denyRead, see "
                    "docs/setup/secure-agent-setup.md#linux-needs-allowallunixsockets"
                )

    return errors


def _names_dispatcher(command: str) -> bool:
    return any(name in f"{command} " for name in VETTED_OP_DISPATCHER_NAMES)


def _bash_rule_matches(rule: str, command: str) -> bool:
    """Whether a `Bash` permission rule matches ``command`` (fnmatch-style)."""
    if rule == "Bash":
        return True
    if not (rule.startswith("Bash(") and rule.endswith(")")):
        return False
    pattern = rule[len("Bash(") : -1]
    if pattern.endswith(":*"):  # legacy prefix form
        pattern = pattern[:-2] + "*"
    return fnmatch.fnmatchcase(command, pattern)


def _vetted_op_read_rules(
    perms: dict[str, Any], ask: set[str], deny: set[str], excluded: list[str]
) -> list[str]:
    """Check the unprompted read dispatcher and the separately approved cloud dispatcher.

    Applies only when a `Bash(...)` permission rule or a
    ``sandbox.excludedCommands`` entry names a dispatcher. The defensive
    `Edit(...vetted-ops/**)` deny rules alone do not trigger it.
    """
    bash_rules = [
        r[len("Bash(") : -1]
        for key in ("allow", "ask", "deny")
        for r in perms.get(key, []) or []
        if isinstance(r, str) and r.startswith("Bash(") and r.endswith(")")
    ]
    if not any(_names_dispatcher(c) for c in [*bash_rules, *excluded]):
        return []
    errors: list[str] = []
    allow = set(perms.get("allow", []) or [])
    # Cloud reads reach the maintainer's provider login. Require the exact
    # rule in ask, or the same narrow rules in allow after catalogue review.
    # A blanket uv/uvx allow never counts as a reviewed cloud grant.
    if any("vetted-op-cloud" in c for c in [*bash_rules, *excluded]):
        for entry in VETTED_OP_CLOUD_EXCLUSIONS:
            if entry not in excluded:
                errors.append(f"sandbox.excludedCommands: missing cloud dispatcher {entry!r}")
            rule = f"Bash({entry})"
            if rule not in ask and rule not in allow:
                errors.append(
                    f"permissions.ask: missing {rule!r} for cloud reads outside the sandbox "
                    "(only a maintainer who reviewed the catalogue may move this rule to allow)"
                )
    for required in REQUIRED_VETTED_OP_READ_ALLOW:
        if required not in allow:
            errors.append(
                f"permissions.allow: must contain {required!r} "
                "(a vetted-op-read call must never prompt; a background gatherer cannot answer it)"
            )
    for rule in sorted(ask):
        if any(_bash_rule_matches(rule, c) for c in VETTED_OP_READ_SAMPLE_COMMANDS):
            errors.append(
                f"permissions.ask: must not contain {rule!r} "
                "(ask beats allow, so every vetted-op-read call would prompt)"
            )
    if perms.get("blockReadsOutsideWorkingDirectories") is True:
        errors.append(
            "permissions.blockReadsOutsideWorkingDirectories: must not be true where vetted-ops is used "
            "(the read check cannot resolve the literal '~' the commands spell, so every call prompts)"
        )
    for required in REQUIRED_VETTED_OPS_DENY:
        if required not in deny:
            errors.append(
                f"permissions.deny: must contain {required!r} "
                "(tamper protection for the vetted-ops catalogue, fixed path and policy)"
            )
    return errors


def _launcher_cache_errors(rules: list[str], deny: set[str]) -> list[str]:
    """Any launcher in the rules needs its uv cache out of the sandbox's reach."""
    launchers = [base for base in LAUNCHER_FORMS if any(f"{base}/launcher/" in rule for rule in rules)]
    if not launchers or VETTED_OPS_UV_CACHE_DENY in deny:
        return []
    return [
        (
            f"permissions.deny: must contain {VETTED_OPS_UV_CACHE_DENY!r} where a launcher is configured "
            f"({', '.join(launchers)}): it runs uv on the protected cache under that directory, and a cache "
            "the sandbox can write lets a sandboxed command change what runs outside it"
        )
    ]


def _vetted_op_writes_prompt(perms: dict[str, Any], ask: set[str], excluded: list[str]) -> list[str]:
    """Violations of the always-prompt shape for the vetted-ops write dispatchers.

    `vetted-op`, `vetted-op-tracker`, `vetted-op-tracker-batch` and `vetted-op-git` run outside the sandbox (a sandboxed
    `gh` cannot verify TLS), which is safe only while every call still asks.
    A write command that is excluded or allowed must therefore match an `ask` rule.
    """
    allow = [r for r in perms.get("allow", []) or [] if isinstance(r, str)]
    errors: list[str] = []
    for command in (*VETTED_OP_WRITE_SAMPLE_COMMANDS, *VETTED_OP_GRANT_SAMPLE_COMMANDS):
        if any(_bash_rule_matches(rule, command) for rule in ask):
            continue
        dispatcher = command.split(" --caller")[0].split(" add ")[0]
        allowed_by = [rule for rule in allow if _bash_rule_matches(rule, command)]
        excluded_by = [entry for entry in excluded if fnmatch.fnmatchcase(command, entry)]
        if allowed_by:
            errors.append(
                f"permissions.allow: {allowed_by[0]!r} approves {dispatcher!r} without a prompt; "
                "the write dispatchers belong in permissions.ask, never allow"
            )
        elif excluded_by:
            errors.append(
                f"permissions.ask: must contain a rule matching {dispatcher!r} "
                f"(sandbox.excludedCommands {excluded_by[0]!r} runs it outside the sandbox, "
                "so its prompt is the only gate on the write)"
            )
    # The unprompted batch dispatcher may be allowed (the adopter's "none"
    # choice; it refuses any other policy) or asked (the default); excluded
    # with neither, its approval is left to chance.
    for command in VETTED_OP_BATCH_SAMPLE_COMMANDS:
        if any(_bash_rule_matches(rule, command) for rule in [*ask, *allow]):
            continue
        excluded_by = [entry for entry in excluded if fnmatch.fnmatchcase(command, entry)]
        if excluded_by:
            errors.append(
                f"permissions.ask: must contain a rule matching {command.split(' --caller')[0]!r} "
                f"(sandbox.excludedCommands {excluded_by[0]!r} runs it outside the sandbox; "
                "ask, or allow only where the policy sets private_tracker_writes = 'none')"
            )
    # The label dispatcher may be allowed (it refuses guarded labels) or asked;
    # excluded with neither, its approval is left to chance.
    for command in VETTED_OP_LABEL_SAMPLE_COMMANDS:
        if any(_bash_rule_matches(rule, command) for rule in [*ask, *allow]):
            continue
        excluded_by = [entry for entry in excluded if fnmatch.fnmatchcase(command, entry)]
        if excluded_by:
            errors.append(
                f"permissions.allow: must contain {VETTED_OP_LABEL_ALLOW!r}, or permissions.ask a rule matching "
                f"{command.split(' --caller')[0]!r} (sandbox.excludedCommands {excluded_by[0]!r} runs it "
                "outside the sandbox)"
            )
    return errors


def _cve_tool_prompts(perms: dict[str, Any], ask: set[str], deny: set[str], excluded: list[str]) -> list[str]:
    """Violations of the always-prompt shape for an excluded `cve-tool`."""
    errors: list[str] = []
    allow = [r for r in perms.get("allow", []) or [] if isinstance(r, str)]
    for rule in allow:
        # Any allow that can match a cve-tool call, not only the samples: a rule
        # naming one operation (`… cve-tool push *`) must fail too.
        if rule.startswith("Bash(") and "cve-tool" in rule and CVE_TOOL_BASE in rule:
            errors.append(
                f"permissions.allow: {rule!r} approves cve-tool calls without a prompt; "
                "cve-tool belongs in permissions.ask, never allow"
            )
            continue
        for command in CVE_TOOL_SAMPLE_COMMANDS:
            if _bash_rule_matches(rule, command):
                errors.append(
                    f"permissions.allow: {rule!r} approves {command!r} without a prompt; "
                    "cve-tool belongs in permissions.ask, never allow"
                )
                break
    if not any(fnmatch.fnmatchcase(c, e) for c in CVE_TOOL_SAMPLE_COMMANDS for e in excluded):
        return errors
    for command in CVE_TOOL_SAMPLE_COMMANDS:
        if not any(_bash_rule_matches(rule, command) for rule in ask):
            errors.append(
                f"permissions.ask: must contain a rule matching {command!r} "
                "(sandbox.excludedCommands runs cve-tool outside the sandbox, so its prompt is the "
                "only gate on a CVE-record change)"
            )
    for required in REQUIRED_CVE_TOOL_DENY:
        if required not in deny:
            errors.append(
                f"permissions.deny: must contain {required!r} "
                "(tamper protection for the cve-tool code that runs outside the sandbox)"
            )
    return errors


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _load_json(p: Path) -> dict[str, Any]:
    try:
        with p.open(encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        raise SystemExit(f"sandbox-lint: file not found: {p}") from None
    except json.JSONDecodeError as e:
        raise SystemExit(f"sandbox-lint: invalid JSON in {p}: {e}") from None
    if not isinstance(data, dict):
        raise SystemExit(f"sandbox-lint: top-level value in {p} is not an object")
    return data


def _load_toml(p: Path) -> dict[str, Any]:
    try:
        with p.open("rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        raise SystemExit(f"sandbox-lint: file not found: {p}") from None
    except tomllib.TOMLDecodeError as e:
        raise SystemExit(f"sandbox-lint: invalid TOML in {p}: {e}") from None
    return data


def _lint_opensandbox(request_path: Path, server_path: Path | None) -> int:
    """Lint an OpenSandbox whole-agent request and optional server config."""
    from sandbox_lint.opensandbox import check_opensandbox_invariants

    request = _load_json(request_path)
    server = _load_toml(server_path) if server_path is not None else None
    errors = check_opensandbox_invariants(request, server)
    if not errors:
        print(
            f"sandbox-lint: OK ({request_path} and {server_path} satisfy the OpenSandbox "
            "whole-agent invariants; static checks only)"
        )
        return 0
    print(f"sandbox-lint: OpenSandbox whole-agent violations in {request_path}:", file=sys.stderr)
    for e in errors:
        print(f"  - {e}", file=sys.stderr)
    return 1


def _lint_opencode(config_path: Path) -> int:
    """Lint an OpenCode opencode.json permission policy (invariants only)."""
    from sandbox_lint.opencode import check_opencode_invariants

    config = _load_json(config_path)
    errors = check_opencode_invariants(config)
    if not errors:
        print(f"sandbox-lint: OK ({config_path} permission policy satisfies the OpenCode invariants)")
        return 0
    print(f"sandbox-lint: OpenCode permission-policy violations in {config_path}:", file=sys.stderr)
    for e in errors:
        print(f"  - {e}", file=sys.stderr)
    return 1


def _lint_kiro(config_path: Path) -> int:
    """Lint a Kiro CLI agent-config permission policy (invariants only)."""
    from sandbox_lint.kiro import check_kiro_invariants

    config = _load_json(config_path)
    errors = check_kiro_invariants(config)
    if not errors:
        print(f"sandbox-lint: OK ({config_path} permission policy satisfies the Kiro invariants)")
        return 0
    print(f"sandbox-lint: Kiro permission-policy violations in {config_path}:", file=sys.stderr)
    for e in errors:
        print(f"  - {e}", file=sys.stderr)
    return 1


def _lint_codex(config_dir: Path, *, guard_from_plugin: bool = False) -> int:
    """Lint a project-scoped Codex sandbox + exec-policy profile."""
    from sandbox_lint.codex import check_codex_invariants

    config = _load_toml(config_dir / "config.toml")
    rules_path = config_dir / "rules" / "magpie.rules"
    try:
        rules_text = rules_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise SystemExit(f"sandbox-lint: file not found: {rules_path}") from None

    errors = check_codex_invariants(
        config, rules_text, guard_from_plugin=guard_from_plugin, repo_root=config_dir.resolve().parent
    )
    if not errors:
        print(f"sandbox-lint: OK ({config_dir} satisfies the Codex security invariants)")
        if guard_from_plugin:
            print("sandbox-lint: plugin guard not inspected; verify its registration and trust in /hooks")
        return 0
    print(f"sandbox-lint: Codex profile violations in {config_dir}:", file=sys.stderr)
    for e in errors:
        print(f"  - {e}", file=sys.stderr)
    return 1


def _lint_antigravity(profile: Path, hooks_path: Path | None) -> int:
    """Check a user-scope Antigravity profile; this does not inspect a live session.

    ``profile`` is a directory holding ``settings.json`` and ``hooks.json`` (the
    shipped template) or the user's ``settings.json``; ``hooks_path`` overrides
    where the guard registration is read from.
    """
    from sandbox_lint.antigravity import check_antigravity_hooks, check_antigravity_settings

    settings_path = profile / "settings.json" if profile.is_dir() else profile
    hooks_path = hooks_path or settings_path.with_name("hooks.json")
    tool_root = Path(__file__).resolve().parents[2]
    baseline = _load_json(tool_root / "expected.json")
    # Only the shipped template may keep ~/ rules; an installed profile needs absolute paths.
    template = tool_root.parent / "agent-isolation" / "antigravity" / "settings.json"
    live = settings_path.resolve() != template.resolve()
    errors = check_antigravity_settings(_load_json(settings_path), baseline, live=live)
    errors += check_antigravity_hooks(_load_json(hooks_path))
    if not errors:
        print(
            f"sandbox-lint: OK ({settings_path} and {hooks_path} satisfy the Antigravity "
            "static profile checks; live enforcement not tested)"
        )
        return 0
    for error in errors:
        print(f"sandbox-lint: {error}", file=sys.stderr)
    return 1


def _lint_any_harness(framework_root: Path | None) -> int:
    """Validate the harness-neutral OS-level security posture.

    Checks that the two harness-agnostic enforcement components —
    ``tools/agent-isolation/`` (layer 0, clean-env wrapper) and
    ``tools/agent-guard/`` (layer 3, action guard) — are present in the
    framework tree. This is the posture check for runtimes that do not have a
    dedicated per-harness config mode here (Cursor, Grok, …).
    """
    from sandbox_lint.posture import PostureViolation, check_posture_violations, find_framework_root

    root = framework_root if framework_root is not None else find_framework_root()
    violations: list[PostureViolation] = check_posture_violations(root)
    if not violations:
        # Presence check only: this proves the enforcement components exist in
        # the tree, NOT that a harness is wired to use them (see the module
        # docstring and README § Scope). Word the success line so it cannot be
        # mistaken for a live-enforcement guarantee.
        print(
            "sandbox-lint: OK (harness-neutral enforcement components present at "
            f"{root}; run setup-isolated-setup-doctor to verify live enforcement)"
        )
        return 0
    print(
        f"sandbox-lint: harness-neutral posture violations at {root} —\n"
        "  For runtimes without a dedicated config mode (Cursor, Grok, …)\n"
        "  the security posture is enforced by these OS-level components:",
        file=sys.stderr,
    )
    for v in violations:
        print(f"  - [{v.layer}] {v.detail}", file=sys.stderr)
    return 1


def _infer_project_root(settings_path: Path) -> Path | None:
    """The project root implied by ``settings_path``, when it is recoverable.

    The convention this repository and every adopter follow is
    ``<project_root>/.claude/settings.json``; when ``settings_path`` fits
    that shape, its grandparent is the project root ``check_invariants``
    needs to anchor the ``allowUnixSockets`` daemon-socket exemption. A
    ``--settings`` path that does not sit under a ``.claude/`` directory
    (e.g. an ad-hoc fixture in a test) yields ``None``, and
    ``check_invariants`` falls back to its documented unanchored-suffix
    residual for that call.
    """
    resolved = settings_path.resolve()
    if resolved.parent.name != ".claude":
        return None
    return resolved.parent.parent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sandbox-lint",
        description=(
            "Lint .claude/settings.json against the shipped baseline and the "
            "security invariants from docs/security/threat-model.md (M.29); "
            "or lint an OpenCode opencode.json permission policy (--opencode); "
            "or lint a project Codex profile (--codex); "
            "or lint a user-scope Antigravity profile (--antigravity); "
            "or lint an OpenSandbox whole-agent request (--opensandbox); "
            "or validate the harness-neutral OS-level posture for runtimes "
            "without a dedicated config file (--any-harness)."
        ),
    )
    parser.add_argument(
        "--settings",
        type=Path,
        default=DEFAULT_SETTINGS,
        help=f"Path to the live settings file (default: {DEFAULT_SETTINGS})",
    )
    parser.add_argument(
        "--local-template",
        type=Path,
        default=None,
        help=(
            "Local settings template merged over --settings before the baseline "
            f"diff (default: <project>/{DEFAULT_LOCAL_TEMPLATE} when --settings is "
            "<project>/.claude/settings.json and the template exists)"
        ),
    )
    parser.add_argument(
        "--expected",
        type=Path,
        default=DEFAULT_EXPECTED,
        help=f"Path to the canonical baseline (default: {DEFAULT_EXPECTED})",
    )
    parser.add_argument(
        "--antigravity-hooks",
        type=Path,
        default=None,
        metavar="HOOKS_JSON",
        help="With --antigravity: the hooks.json holding the guard (default: beside settings.json).",
    )
    # --opencode and --any-harness select alternate lint modes and are mutually
    # exclusive; passing both is a usage error rather than one silently winning.
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--opencode",
        type=Path,
        default=None,
        metavar="OPENCODE_JSON",
        help=(
            "Lint an OpenCode opencode.json permission policy against the "
            "OpenCode security invariants instead of the Claude Code sandbox "
            "config (invariants only — no baseline diff)."
        ),
    )
    mode.add_argument(
        "--kiro",
        type=Path,
        default=None,
        metavar="KIRO_AGENT_JSON",
        help=(
            "Lint a Kiro CLI agent-config (.kiro/agents/<name>.json) permission "
            "policy against the Kiro security invariants instead of the Claude "
            "Code sandbox config (invariants only — no baseline diff)."
        ),
    )
    mode.add_argument(
        "--codex",
        type=Path,
        default=None,
        metavar="CODEX_DIR",
        help=(
            "Lint a project-scoped Codex directory containing config.toml "
            "and rules/magpie.rules against the Codex security invariants "
            "(invariants only — no baseline diff)."
        ),
    )
    mode.add_argument(
        "--antigravity",
        type=Path,
        metavar="PROFILE",
        help=(
            "Lint an Antigravity settings.json (or a directory holding settings.json "
            "and hooks.json) against the Claude baseline's asks and denies "
            "(static checks, not live enforcement)."
        ),
    )
    mode.add_argument(
        "--opensandbox",
        type=Path,
        default=None,
        metavar="REQUEST_JSON",
        help=(
            "Lint an OpenSandbox whole-agent sandbox request JSON against the "
            "OpenSandbox invariants; requires --opensandbox-server."
        ),
    )
    mode.add_argument(
        "--any-harness",
        nargs="?",
        const=True,  # True when flag given without a path → auto-detect framework root
        default=None,  # None when flag not given at all
        metavar="FRAMEWORK_ROOT",
        help=(
            "Validate the harness-neutral security posture for runtimes without "
            "a dedicated settings file (Cursor, Grok, …). "
            "Checks that the OS-level enforcement components (agent-isolation "
            "layer-0 clean-env wrapper and agent-guard layer-3 action guard) "
            "are present. Optionally supply the framework root directory; "
            "default: auto-detected by walking up from the current directory."
        ),
    )
    parser.add_argument(
        "--opensandbox-server",
        type=Path,
        default=None,
        metavar="SERVER_TOML",
        help="With --opensandbox: the OpenSandbox server config TOML to verify runtime and egress mode.",
    )
    parser.add_argument(
        "--guard-from-plugin",
        action="store_true",
        help="Codex only: verify plugin guard registration/trust separately, without requiring a duplicate project hook.",
    )
    args = parser.parse_args(argv)
    if args.guard_from_plugin and args.codex is None:
        parser.error("--guard-from-plugin requires --codex")
    if args.opensandbox_server is not None and args.opensandbox is None:
        parser.error("--opensandbox-server requires --opensandbox")

    if args.opensandbox is not None:
        return _lint_opensandbox(args.opensandbox, args.opensandbox_server)
    if args.antigravity is not None:
        return _lint_antigravity(args.antigravity, args.antigravity_hooks)
    if args.codex is not None:
        return _lint_codex(args.codex, guard_from_plugin=args.guard_from_plugin)
    if args.kiro is not None:
        return _lint_kiro(args.kiro)
    if args.opencode is not None:
        return _lint_opencode(args.opencode)

    if args.any_harness is not None:
        # True → auto-detect; string path → convert to Path
        explicit_root = None if args.any_harness is True else Path(args.any_harness)
        return _lint_any_harness(explicit_root)

    floor = _load_json(args.settings)
    expected = _load_json(args.expected)
    # The template belongs to the project whose settings are linted, never to
    # the current directory: a settings file outside `<root>/.claude/` gets none.
    template_path = args.local_template
    settings_root = _infer_project_root(args.settings)
    if (
        template_path is None
        and settings_root is not None
        and (settings_root / DEFAULT_LOCAL_TEMPLATE).is_file()
    ):
        template_path = settings_root / DEFAULT_LOCAL_TEMPLATE
    split: list[str] = []
    local_errors: list[str] = []
    if settings_root is not None and (settings_root / LOCAL_LIVE_SETTINGS).is_file():
        live_local = _load_json(settings_root / LOCAL_LIVE_SETTINGS)
        local_errors = override_errors(floor, live_local, label=str(LOCAL_LIVE_SETTINGS))
        local_errors += check_invariants(merge_layers(floor, live_local), project_root=settings_root)
    if settings_root is not None and (settings_root / FAMILY_MCP_REGISTRY).is_file():
        split.extend(registry_errors(floor, _load_json(settings_root / FAMILY_MCP_REGISTRY)))
    elif (
        template_path is not None
        and settings_root is not None
        and template_path == settings_root / DEFAULT_LOCAL_TEMPLATE
    ):
        # The framework checkout always carries both; a missing registry must
        # not silently skip the check of the committed MCP allows.
        split.append(f"{FAMILY_MCP_REGISTRY} is missing beside {DEFAULT_LOCAL_TEMPLATE}")
    if template_path is not None:
        template = _load_json(template_path)
        split.extend(split_errors(floor, template))
        # Someone with no local file runs on the floor alone, so every
        # protective setting, not only deny/ask rules, must stay in it.
        split.extend(f"floor alone: {e}" for e in check_invariants(floor, project_root=settings_root))
        settings = merge_layers(floor, template)
    else:
        settings = floor

    project_root = _infer_project_root(args.settings)
    invariant_errors = check_invariants(settings, project_root=project_root)
    diff_errors = deep_diff(settings, expected)
    # Run invariants on the baseline too: if a future PR weakens both
    # files in lockstep, the baseline must still pass on its own.
    baseline_invariant_errors = check_invariants(expected, project_root=project_root)

    if local_errors:
        print(
            f"sandbox-lint: your local {LOCAL_LIVE_SETTINGS} weakens a control the committed floor keeps:",
            file=sys.stderr,
        )
        for e in local_errors:
            print(f"  - {e}", file=sys.stderr)

    if (
        not invariant_errors
        and not diff_errors
        and not baseline_invariant_errors
        and not split
        and not local_errors
    ):
        layered = f" + {template_path}" if template_path is not None else ""
        print(f"sandbox-lint: OK ({args.settings}{layered} matches {args.expected})")
        return 0

    if split:
        layers = f"{args.settings} / {template_path}" if template_path is not None else str(args.settings)
        print(f"sandbox-lint: {layers} split violations:", file=sys.stderr)
        for e in split:
            print(f"  - {e}", file=sys.stderr)

    if invariant_errors:
        print(f"sandbox-lint: invariant violations in {args.settings}:", file=sys.stderr)
        for e in invariant_errors:
            print(f"  - {e}", file=sys.stderr)

    if baseline_invariant_errors:
        print(
            f"sandbox-lint: invariant violations in {args.expected} "
            "(the baseline itself is unsafe — fix the baseline before merging):",
            file=sys.stderr,
        )
        for e in baseline_invariant_errors:
            print(f"  - {e}", file=sys.stderr)

    if diff_errors:
        print(
            f"sandbox-lint: {args.settings} differs from {args.expected}. "
            "Every change to the live sandbox must be mirrored in the baseline "
            "(see docs/security/threat-model.md mitigation M.29):",
            file=sys.stderr,
        )
        for e in diff_errors:
            print(f"  - {e}", file=sys.stderr)

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
