#!/usr/bin/env magpie-python
# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""Validate the marketplace plugins against the skills' `family:` frontmatter —
the source of truth.

Checks that every plugin is properly defined:

- every ecosystem manifest that declares the framework version
  (`.claude-plugin/plugin.json`, the Agent Plugins 1.0 `plugin.json`,
  `.codex-plugin/plugin.json`) mirrors
  `pyproject.toml`'s `project.version` verbatim — including a `.devN` suffix;
- `magpie-setup`'s manifest wires the `hooks/check-upgrade.sh` SessionStart
  hook (which must exist) -- it rides on the one plugin the recommended floor
  always installs. For Codex, `plugins/magpie-setup/.codex-plugin/plugin.json`
  (a complete manifest with the same shared metadata) names
  `hooks/codex-hooks.json`, which wires the same script in the
  `{description, hooks}` shape Codex parses; the root `.codex-plugin/plugin.json`
  wires no hook, since nothing installs the repo root as a Codex plugin;
- every hook definition a plugin in the Codex catalogue exposes (its manifest's
  `hooks` entry, else `hooks/hooks.json`) has no top-level key but
  `description` and `hooks` -- Codex rejects the whole file otherwise, so a
  Claude Code mod's `$schema` / `modules` there silently drops its hooks;
- every plugin's Claude Code `hooks/hooks.json` carries a `hooks` object, even
  an empty `{}` -- Claude Code releases inside the `claude-code` floor reject a
  file without one (a mod's file with only `$schema` / `modules`): `claude
  plugin validate` fails on the plugin and `claude plugin list` reports it as
  failed to load;
- the root `plugin.json` conforms to Agent Plugins 1.0 — the pinned `$schema`,
  the name pattern, the closed ten-field set (so a Claude-only component path
  never leaks in), and the same shared metadata as the Claude manifest;
- every `.claude-plugin/marketplace.json` entry resolves to a matching,
  uniquely-named `plugin.json` and carries the root manifest's version;
- the Codex and Copilot catalogs (`.agents/plugins/marketplace.json`,
  `marketplace.json`) list every family plugin and no all-in-one, with
  `magpie-setup` and `magpie-vetted-ops` installed by default and the rest opt-in;
- for every family declared in a skill's `family:` frontmatter there is a
  `plugins/magpie-<family>/` plugin whose manifest is well-formed, inherits the
  root manifest's shared metadata (version, author, homepage, repository,
  license), and whose `skills/` directory contains exactly that family's skills
  as real directories named by their alias, each mirrored by a single-hop
  `skills/<skill>` -> `../plugins/magpie-<family>/skills/<alias>` symlink in
  the flat tree;
- the skill → family map generated into the pre-flight checker
  (`setup_preflight/families.py`, which decides whether a family's first-run
  welcome guide applies) matches the frontmatter and the `skills/` mirror;
- the standalone harness detector's project targets match the setup registry
  in `setup/agents.md`.
- every *substrate* plugin (`SUBSTRATE_PLUGINS` — a framework tool published as
  its own plugin rather than a family of skills) has a well-formed manifest that
  inherits the same shared metadata, declares the exact hook wiring the framework
  expects, and reaches its tool through a symlink that actually resolves.

Drift — a new skill, a changed family, a stale symlink, a malformed or
mis-named manifest, a dangling marketplace entry, a family manifest left behind
at the previous release's version — fails the check.

Run with `--fix` to propagate the version from `pyproject.toml` and regenerate
the family plugins + symlinks + marketplace entries from the frontmatter. A
release bump therefore has one edit point: `pyproject.toml`, then `--fix`.
"""

import argparse
import functools
import json
import os
import re
import runpy
import shutil
import stat
import subprocess
import sys
import tomllib
from pathlib import Path

SKILLS = Path("skills")
PLUGINS = Path("plugins")
# The plugin icon (the Magpie mark from assets/badge.json, on a dark tile), copied
# into every plugin's `.claude-plugin/`, where `claude plugin validate --strict`
# looks for it (ICON_MISSING fails the check-claude-mods hook otherwise).
PLUGIN_ICON_SOURCE = Path("assets/plugin-icon.png")
PLUGIN_ICON = Path(".claude-plugin/icon.png")
MARKETPLACE = Path(".claude-plugin/marketplace.json")
ROOT_MANIFEST = Path(".claude-plugin/plugin.json")  # version + shared metadata anchor
UPGRADE_HOOK = Path("plugins/magpie-setup/hooks/check-upgrade.sh")  # magpie-setup SessionStart
# The wiring that fires it. It rides on magpie-setup because that plugin is the
# recommended floor -- always installed -- and is the one that performs the
# upgrade. Claude Code merges hooks from every enabled plugin, so exactly one
# owner keeps it firing once per session however many families are enabled.
SETUP_HOOKS = {
    "SessionStart": [
        {
            "matcher": "startup",
            "hooks": [
                {
                    "type": "command",
                    "command": '/bin/bash -p "${CLAUDE_PLUGIN_ROOT}/hooks/check-upgrade.sh"',
                    "timeout": 10,
                }
            ],
        }
    ]
}
# Claude Code plugin options (`userConfig`), per family plugin: the values a
# plugin's hooks module receives as `register(on, options)`, stored in settings
# under `pluginConfigs["<plugin>@apache-magpie"].options`. magpie-utilities'
# `attribution_hook` lets `setup-upgrade` turn its `attribution.text` hook off
# where Claude Code's built-in sec-default mod answers that event first.
USER_CONFIG = {
    "magpie-utilities": {
        "attribution_hook": {
            "type": "boolean",
            "title": "Commit attribution hook",
            "description": (
                "Answer Claude Code's attribution.text with the project's commit-attribution "
                "trailer. The setup upgrade skill turns it off where Claude Code's built-in "
                "sec-default mod answers that event (it then sets attribution.commit instead)."
            ),
            "default": True,
        }
    }
}
# The root plugin's Codex manifest. Nothing installs the repo root as a Codex
# plugin (the Codex catalogue lists the family and substrate plugins only), so
# it declares no `hooks`: the upgrade check is wired on magpie-setup, below.
ROOT_CODEX_MANIFEST = Path(".codex-plugin/plugin.json")
# Codex loads a plugin's hooks from its manifest's `hooks` entry when there is
# one, else from `hooks/hooks.json`, and parses either as a strict
# `{description, hooks}` object: any other top-level key rejects the file, so
# Codex reports a load warning and runs none of its hooks. A family plugin's
# `hooks/hooks.json` belongs to Claude Code and carries `$schema` and `modules`
# for its mods, so such a plugin gets its own `.codex-plugin/plugin.json` --
# which Codex reads in preference to `.claude-plugin/plugin.json`, as the whole
# manifest rather than an overlay -- pointing at a Codex-clean hook file.
# Claude Code reads neither file and keeps using `hooks/hooks.json` alone.
CODEX_HOOK_KEYS = frozenset({"description", "hooks"})
CODEX_HOOKS_FILE = Path("hooks/codex-hooks.json")  # relative to the plugin root
# The exact content of each such plugin's Codex hook file. magpie-setup carries
# the upgrade check, wired as for Claude Code (`startup` only, the fixed
# `/bin/bash -p`); Codex's `PLUGIN_ROOT` is the plugin's own root, where the
# script finds its manifests and `skills/setup`. magpie-utilities has no Codex
# hook: its file exists so Codex does not fall back to the Claude-only
# `hooks/hooks.json` and warn about it on every start.
CODEX_FAMILY_HOOKS = {
    "magpie-contributor-growth": {
        "description": "Apache Magpie — no Codex hooks. hooks.json holds Claude Code mods only.",
        "hooks": {},
    },
    "magpie-setup": {
        "description": "Apache Magpie — the upgrade check, for Codex. Claude Code reads hooks.json.",
        "hooks": {
            "SessionStart": [
                {
                    "matcher": "startup",
                    "hooks": [
                        {
                            "type": "command",
                            "command": '/bin/bash -p "${PLUGIN_ROOT}/hooks/check-upgrade.sh"',
                            "timeout": 10,
                        }
                    ],
                }
            ]
        },
    },
    "magpie-issue": {
        "description": "Apache Magpie — no Codex hooks. hooks.json holds Claude Code mods only.",
        "hooks": {},
    },
    "magpie-mentoring": {
        "description": "Apache Magpie — no Codex hooks. hooks.json holds Claude Code mods only.",
        "hooks": {},
    },
    "magpie-pairing": {
        "description": "Apache Magpie — no Codex hooks. hooks.json holds Claude Code mods only.",
        "hooks": {},
    },
    "magpie-pr-management": {
        "description": "Apache Magpie — no Codex hooks. hooks.json holds Claude Code mods only.",
        "hooks": {},
    },
    "magpie-release-management": {
        "description": "Apache Magpie — no Codex hooks. hooks.json holds Claude Code mods only.",
        "hooks": {},
    },
    "magpie-repo-health": {
        "description": "Apache Magpie — no Codex hooks. hooks.json holds Claude Code mods only.",
        "hooks": {},
    },
    "magpie-security": {
        "description": "Apache Magpie — no Codex hooks. hooks.json holds Claude Code mods only.",
        "hooks": {},
    },
    "magpie-utilities": {
        "description": "Apache Magpie — no Codex hooks. hooks.json holds Claude Code mods only.",
        "hooks": {},
    },
}
# Every skill's pre-flight runs `setup_preflight`, and `setup config` installs it
# from the plugin on a marketplace install, so the package has to be inside
# magpie-setup's root: a symlink out to `tools/` would put magpie-setup, which the
# Codex and Copilot catalogs list, in breach of Agent Plugins 1.0 §4.1. The
# `tools/setup-preflight` workspace member reaches it through the inward link.
SETUP_PREFLIGHT_PACKAGE = Path("plugins/magpie-setup/skills/setup/setup_preflight")
SETUP_PREFLIGHT_MIRROR = Path("tools/setup-preflight/src/setup_preflight")
SETUP_PREFLIGHT_MIRROR_TARGET = Path("../../../plugins/magpie-setup/skills/setup/setup_preflight")
MIRROR_TARGET = "../plugins/{plugin}/skills/{alias}"  # relative to skills/

# A family plugin advertises each skill under its plugin *directory* name, and
# that name is where the family prefix comes off: `magpie-security` +
# `security-issue-triage` would otherwise be invoked as
# `/magpie-security:security-issue-triage`, saying "security" twice. The flat
# `skills/<name>` mirror keeps the prefix. The alias is also the skill's
# frontmatter `name:` (the Agent Skills spec requires `name:` to match the
# directory, and Claude Code and Codex invoke plugin skills by it).
#
# Skills whose mechanical alias is worse than the name it replaces.
ALIAS_OVERRIDES = {
    # Stripping "setup-" leaves nothing; `/magpie-setup:setup` is the install skill.
    "setup": "setup",
    # "to-committer" does not read as the name of anything.
    "contributor-to-committer": "contributor-to-committer",
    # The alias is also the skill's frontmatter `name:`, and Antigravity turns
    # every skill into a slash command in one flat namespace, so aliases must be unique across every
    # family, not just within one. `magpie-issue` keeps `triage` / `stale-sweep`.
    "pr-management-triage": "pr-triage",
    "pr-stale-sweep": "pr-stale-sweep",
}
TOOL_SYMLINK_TARGET = "../../../tools/{tool}"  # relative to plugins/magpie-<p>/tools/
# `setup config` scaffolds adopter configuration from these templates, so on a
# marketplace install they have to ship inside magpie-setup's root; the Codex
# and Copilot catalogs list magpie-setup, and Agent Plugins 1.0 §4.1 forbids a
# link out of it. `projects/_template` keeps resolving through the inward link.
SETUP_TEMPLATES = Path("plugins/magpie-setup/templates")
SETUP_TEMPLATES_MIRROR = Path("projects/_template")
SETUP_TEMPLATES_MIRROR_TARGET = Path("../plugins/magpie-setup/templates")

# The vendor-neutral Agent Plugins 1.0 manifest for the repository itself.
# It lives at the repo root (the spec permits no alternative location) and is
# read by VS Code / Copilot, which auto-detect the format from the root manifest
# and treat the `$schema` value as the AP1 marker. Its schema is *closed*: only
# the ten fields below are permitted, so component paths (`skills`, `hooks`)
# must NOT appear — AP1 fixes skills at `skills/` and defines no hook component.
AP1_MANIFEST = Path("plugin.json")
AP1_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
AP1_FIELDS = frozenset(
    {
        "$schema",
        "name",
        "version",
        "description",
        "author",
        "homepage",
        "repository",
        "license",
        "keywords",
        "extensions",
    }
)
AP1_AUTHOR_FIELDS = frozenset({"name", "email", "url"})

# The non-Claude catalogs list the ten family plugins. They could not, until
# each family owned its skills as real directories: a plugin whose skills were
# symlinks out to the flat tree installs on Codex with *zero* skills — it does
# not fail, it silently ships nothing, which was measured, not inferred.
# Reversing the direction fixed it without vendoring anything (PRINCIPLES §14):
# the flat `skills/<name>` tree is now the mirror, pointing inward.
# The all-in-one plugin is gone; installing everything was never the advice.
CODEX_SUBSTRATES = frozenset({"magpie-agent-guard", "magpie-vetted-ops", "magpie-security-tools"})
CODEX_CATALOG = Path(".agents/plugins/marketplace.json")  # Codex CLI repo marketplace
CLIENT_CATALOGS = (
    CODEX_CATALOG,
    Path("marketplace.json"),  # GitHub Copilot / VS Code
)

# Codex's per-plugin `policy` block. Both enums are closed and SCREAMING_SNAKE,
# and Codex parses the catalogue strictly: an unknown variant is not a
# mis-labelled plugin but a rejected *file* — `codex plugin marketplace add`
# fails with `unknown variant`, so nothing in the marketplace installs at all.
# This catalogue shipped with the invented values `manual` / `none` for a
# release, because every check here read names and versions and none read the
# policy values. Verified against codex 0.154.0.
#
# `installation` decides whether adding the marketplace also installs the
# plugin. Every family stays AVAILABLE — a machine that adds the marketplace
# gets the catalogue, not ten families' worth of always-on skills. The two
# exceptions are INSTALLED_BY_DEFAULT: `magpie-setup`, the floor the framework
# recommends to everyone, so arriving already installed is the point; and
# `magpie-vetted-ops`, the dispatcher the family skills run their forge
# operations through, which adds no always-on context. `authentication` is optional and names *when* a
# plugin asks the user to authenticate; Magpie asks for no credential of its
# own, so it is absent rather than set to a "no auth" value, which the enum
# has no way to spell.
CODEX_POLICY_ENUMS = {
    "installation": frozenset({"NOT_AVAILABLE", "AVAILABLE", "INSTALLED_BY_DEFAULT"}),
    "authentication": frozenset({"ON_INSTALL", "ON_USE"}),
}
CODEX_REQUIRED_INSTALLATION = "AVAILABLE"
CODEX_ALWAYS_INSTALLED = frozenset({"magpie-setup", "magpie-vetted-ops"})
# `name`: 1–64 chars, lowercase alphanumeric plus `-`/`.`, no `--`/`..`,
# alphanumeric at both ends.
AP1_NAME_RE = re.compile(r"^(?!.*(?:--|\.\.))[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$")

# `pyproject.toml` is the single authority for the framework version — it is what
# the post-release `chore: bump version` commit edits. Every ecosystem manifest
# mirrors that string verbatim (including a `.devN` suffix), so `release-prepare`
# can bump them all with one literal search/replace. Dev versions are never
# published to a marketplace, so a PEP 440 suffix never reaches a consumer.
PYPROJECT = Path("pyproject.toml")
ECOSYSTEM_MANIFESTS = (
    ROOT_MANIFEST,
    AP1_MANIFEST,
    ROOT_CODEX_MANIFEST,
)
# Substituted rather than re-serialised: these manifests are hand-authored, and a
# json.dumps() round-trip would reformat them (escaping em-dashes, expanding
# inline objects) far beyond the one string being bumped.
JSON_VERSION_RE = re.compile(r'("version"[ \t]*:[ \t]*")[^"]*(")')

# Metadata the per-family plugins and the marketplace entries inherit verbatim
# from the root manifest, so a release bump has exactly one edit point.
# `version` + `author` are what `claude plugin validate --strict` warns about
# when absent; the rest carry attribution into a marketplace listing.
INHERITED = ("version", "author", "homepage", "repository", "license")

# Per-family descriptions used when (re)generating manifests. Keep in sync with
# the family README; `check` does not enforce these (only structure/symlinks).
DESC = {
    "security": "Security reports: import through CVE publication, triage, sync, deduplication and invalidation. Maintainer-only.",
    "release-management": "Releases: ASF release planning, RC preparation and signing, voting, promotion, announcements, archives and audits.",
    "setup": "Framework setup: installation, updates, verification, project rules, agent isolation and shared configuration.",
    "pr-management": "Pull requests: triage, statistics, code review, stack review, merge candidates, thread mentoring and reviewer routing.",
    "issue": "Issue management: triage, reproduction, fix drafting, reassessment, stale sweeps, deduplication and backlog statistics.",
    "repo-health": "Repository health: CI, workflow security, dependency vulnerabilities, licenses and flaky-test audits, plus fixes for audit findings.",
    "contributor-growth": "Committer readiness and onboarding: activity, calibration, nominations, sentiment and post-vote onboarding.",
    "utilities": "Skill tools: skill discovery, authoring, optimization, maintenance and framework bug reporting.",
    "mentoring": "Mentoring: newcomer welcomes, issue explanations, good-first-issue authoring and discovery.",
    "pairing": "Local code review: structured self-review or independent adversarial review of a local change.",
}


# Substrate plugins are *not* derived from any skill's `family:` frontmatter:
# they publish a framework tool as its own plugin so the tool runs from the
# installed plugin root, with nothing copied into a consumer repository. Each
# declares the hook wiring the framework expects and reaches its tool through a
# narrow symlink (the whole `tools/` tree is deliberately not exposed).
#
# A substrate plugin is a plugin of its own rather than a hook on some shared
# plugin because Claude Code merges hooks from *every* enabled plugin:
# wiring the guard into each family plugin would run it once per enabled family
# on every single Bash call. One dedicated owner runs it exactly once, whatever
# else is installed.
AGENT_GUARD_ENGINE = "tools/agent-guard/src/agent_guard/__init__.py"
# The launcher every hook starts Python through, copied into the plugin so a
# hook that finds none installed can name an install source the sandbox cannot
# have written (the plugin directory).
LAUNCHER = "plugins/magpie-setup/launcher/magpie-python"
# The /magpie-skills mod runs list_skills.py through this plugin-local copy,
# just as magpie-setup's mods do. A marketplace install has no repository copy.
FAMILY_COPIES = {"magpie-utilities": {"launcher/magpie-python": LAUNCHER}}
_GUARD_ROOT = "${GROK_PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}"
# The launcher is started from the path it is installed at, never looked up on
# PATH, which can hold directories of the project.
# Fail closed: a missing launcher blocks the call (exit 2) and prints the two
# install commands itself, since the blocked agent cannot run a skill for them.
# Kept on one line, so the check and its fix read together (check-no-bare-python tests this).
_LAUNCHER_MISSING = '[ -x "$HOME/.local/bin/magpie-python" ] || { printf \'agent-guard: blocked, the Magpie launcher (~/.local/bin/magpie-python) is not installed. Run these in your own terminal, then retry:\\n    uv python install 3.14\\n    install -m 0755 %s ~/.local/bin/magpie-python\\n\' "@LAUNCHER@" >&2; exit 2; }; '
# Fail closed on an engine failure too: Claude Code and Codex run the command on any
# exit but 2, so only the engine's own 0 or 2 passes and anything else blocks (#3106).
_ENGINE_FAILED = "rc=$?; case $rc in 0|2) exit $rc;; esac; printf 'agent-guard: blocked, the guard engine failed to run (exit %s)\\n' \"$rc\" >&2; exit 2"
AGENT_GUARD_HOOK_COMMAND = (
    _LAUNCHER_MISSING.replace("@LAUNCHER@", f"{_GUARD_ROOT}/launcher/magpie-python")
    + f'PYTHONPATH="{_GUARD_ROOT}/tools/agent-guard/src" "$HOME/.local/bin/magpie-python" -m agent_guard; '
    + _ENGINE_FAILED
)
# The dispatcher's entry point. `vetted-ops` publishes no hook — it is invoked
# from a skill's Bash call — but it is a substrate plugin for the *other* half of
# the reason: the tool must live where the agent cannot rewrite it. An agent that
# can edit `ops.py` has defeated the whole design, so the catalogue has to sit in
# the installed plugin tree rather than in a consumer repository.
VETTED_OPS_ENTRY = "tools/vetted-ops/src/vetted_ops/cli.py"
PLUGIN_LINKS = "tools/plugin-links.sh"
# How the link hooks below are started: a fixed bash in privileged mode, never
# one found on PATH, as for magpie-setup's hooks. NixOS has no /bin/bash, so
# there it is the one of the system profile.
_LINK_HOOK_BASH = "b=/bin/bash; [ -x $b ] || b=/run/current-system/sw/bin/bash; $b -p"
VETTED_OPS_LINK_HOOK = "tools/vetted-ops/hooks/link-stable-path.sh"
# The launchers of the tools that run outside the sandbox. Each has to work as a
# single file, in whatever directory the tool was copied to, so the code they
# share is copied into the others from the first one rather than sourced.
VETTED_OPS_LAUNCHER = "tools/vetted-ops/launcher/vetted-op"
ADVERSARIAL_REVIEW_LAUNCHER = "tools/adversarial-review/launcher/adversarial-review"
CVE_TOOL_LAUNCHER = "tools/cve-tool/launcher/cve-tool"
SHARED_LAUNCHERS = (ADVERSARIAL_REVIEW_LAUNCHER, CVE_TOOL_LAUNCHER)
_LAUNCHER_BEGIN = "# --- BEGIN shared launcher code ---\n"
_LAUNCHER_END = "# --- END shared launcher code ---\n"
# The write lock the posting batch skills take, shipped beside the dispatcher.
SKILL_LOCK_ENTRY = "tools/skill-lock/src/skill_lock/__init__.py"
# Adversarial review runs other models' CLIs outside the sandbox (they need
# network and their own credentials), so like vetted-ops it has to run from the
# installed plugin tree, where the agent calling it cannot rewrite it.
ADVERSARIAL_REVIEW_ENTRY = "tools/adversarial-review/src/adversarial_review/cli.py"
ADVERSARIAL_REVIEW_LINK_HOOK = "tools/adversarial-review/hooks/link-stable-path.sh"
# The tools the security skills run as `<framework>/tools/<tool>`. A marketplace
# install has no framework checkout, so this plugin carries copies and its hook
# materialises them, per version, under `~/.cache/apache-magpie/framework/` with
# `current` pointing at the live one: a writable tree, so the skills' usual
# `uv run --project <framework>/tools/<tool>` works there.
SECURITY_TOOLS_LINK_HOOK = "tools/security-management/hooks/link-framework-path.sh"
SECURITY_TOOLS = {
    # tool directory: its package under src/
    "tools/security-management": "security_management",
    "tools/github-body-field": "github_body_field",
    "tools/github-rollup": "github_rollup",
    "tools/vcs": "magpie_vcs",
    "tools/cve-tool-vulnogram/generate-cve-json": "generate_cve_json",
    "tools/cve-tool-vulnogram/oauth-api": "vulnogram_api",
    # The CVE-tool interface the skills call; it runs the adapter above.
    "tools/cve-tool": "cve_tool",
    "tools/privacy-llm/checker": "checker",
    "tools/asf-security-dash": "magpie_asf_security_dash",
    "tools/gmail/oauth-draft": "oauth_draft",
    # The Maildir drafting backend the security skills file reporter drafts with
    # (tools/gmail/draft-backends.md) when `drafting.backend` resolves to `maildir`.
    "tools/maildir": "maildir_draft",
    # The tracker backends `setup config` and the Subversion fix flow call through
    # `<framework>`; magpie-vetted-ops carries its own copies beside the dispatcher.
    "tools/local-tracker": "magpie_local_tracker",
    "tools/jira": "jira_bridge",
    # Every other family's `<framework>/tools/<tool>`. The plugin keeps its
    # historical name, since renaming it would break installs; it is the
    # framework-tools companion of every family that runs one of these
    # (setup_preflight COMPANIONS).
    "tools/pr-management": "pr_management",
    "tools/typed-decision": "typed_decision",
    "tools/release-config": "release_config",
    "tools/release-management": "release_management",
    "tools/release-verify": "release_verify",
    # verify-rc's JVM paste recipe (release_management/verify_rc/jvm.py MAVEN_VERIFY).
    "tools/maven-artifact-verify": "maven_artifact_verify",
    # rc-cut looks for it beside the framework root (rc_cut/render.py REPRO_TOOL).
    "tools/reproducible-archive": "reproducible_archive",
    "tools/contributor-metrics": "contributor_metrics",
    "tools/permission-audit": "permission_audit",
    "tools/privacy-llm/redactor": "redactor",
    # The eval runner `optimize-agents-md` and `optimize-skill` prove a pass
    # with, run as `<framework>/tools/skill-evals` on an adopter's own suites
    # under `.apache-magpie-overrides/evals/`. Its stdlib-only package is all
    # an adopter needs; the framework's suites stay out.
    "tools/skill-evals": "skill_evals",
    # The comdev MCP checkout check `isolated-setup-update` check 5 hands the
    # operator, run from their own terminal (it reads ~/.claude.json).
    "tools/comdev-mcp-check": "comdev_mcp_check",
    # The repository-hardening audit: its catalogue and profile selection, and
    # the `repo_health.hardening` config loader it reads first.
    "tools/repo-hardening": "repo_hardening",
    "tools/repo-health-config": "repo_health_config",
    # The rules `issue-board-sync` plans by.
    "tools/board-sync": "board_sync",
}
SECURITY_STATS_DASHBOARD_FILES = (
    "run.sh",
    "fetch_bodies.py",
    "fetch_events.py",
    "fetch_issues.py",
    "fetch_prs.py",
    "fetch_roster.py",
    "gh_retry.py",
    "private_files.py",
    "render.py",
    "default-config.yaml",
    "src/security_tracker_stats_dashboard",
    "pyproject.toml",
    "README.md",
)


# Tool documents a skill reads while it runs, not background reading: comment
# templates it fills in and posts, credit and allocation rules it applies, and
# the parser template it copies. A marketplace install has no framework
# checkout, so without a copy the step that needs one cannot run.
SKILL_READ_TOOL_DOCS = (
    "tools/cve-tool-vulnogram/allocation.md",
    "tools/cve-tool-vulnogram/bot-credits-policy.md",
    "tools/cve-tool-vulnogram/finder-credit-policy.md",
    "tools/cve-tool-vulnogram/record.md",
    "tools/cve-tool-vulnogram/release-manager-handoff-comment.md",
    "tools/cve-tool-vulnogram/release-manager-handoff-comment-oauth-pushed.md",
    "tools/cve-tool-vulnogram/release-manager-publication-comment.md",
    "tools/cve-tool-vulnogram/release-manager-publication-comment-oauth-pushed.md",
    "tools/cve-tool-vulnogram/release-manager-wrap-up-comment.md",
    "tools/cve-tool-vulnogram/remediation-developer-fill-fields-comment.md",
    "tools/body-field-contract/contract.md",
    "tools/body-field-contract/formats/README.md",
    "tools/body-field-contract/formats/_template.py",
    "tools/body-field-contract/formats/_template.cases.jsonl",
    "tools/github/issue-template.md",
    "tools/github/operations.md",
    "tools/github/project-board.md",
    "tools/github/status-rollup.md",
    "tools/gmail/draft-backends.md",
    "tools/gmail/operations.md",
    "tools/gmail/search-queries.md",
    "tools/gmail/threading.md",
    "tools/ponymail/tool.md",
    "tools/privacy-llm/wiring.md",
)


# The scripts the secure setup copies into the user scope (~/.claude/scripts/,
# ~/.claude/bin/, ~/.config/apache-magpie/): every framework source under
# *Plain content diffs* in isolated-setup-update/script-inventory.md. Shipped
# so a marketplace install reaches them at
# ~/.claude/magpie/security-tools/agent-isolation/<script>, the link the
# plugin's session hook keeps on the plugin cache, which the sandbox cannot
# write, as it does for the gatherer agents above them.
USER_SCOPE_SCRIPTS = (
    "tools/agent-isolation/agent-iso.sh",
    "tools/agent-isolation/claude-term-bg.sh",
    "tools/agent-isolation/container-gateway-hook.sh",
    "tools/agent-isolation/gpg-touch-overlay.sh",
    "tools/agent-isolation/gpg-touch-overlay-window.py",
    "tools/agent-isolation/gpg-touch-overlay-window-macos.py",
    "tools/agent-isolation/gpg-touch-overlay-describe.py",
    "tools/agent-isolation/hook-manager-shim.sh",
    "tools/agent-isolation/sandbox-add-project-root.sh",
    "tools/agent-isolation/sandbox-bypass-warn.sh",
    "tools/agent-isolation/sandbox-error-hint.sh",
    "tools/agent-isolation/sandbox-status-line.sh",
)
CONTAINER_GATEWAY_PACKAGE = "tools/container-gateway/src/container_gateway"


def _launcher_parts(path: str) -> tuple[str, str, str]:
    """A launcher's text before, inside and after its shared section."""
    text = Path(path).read_text(encoding="utf-8")
    if text.count(_LAUNCHER_BEGIN) != 1 or text.count(_LAUNCHER_END) != 1:
        raise ValueError(f"{path}: needs one pair of 'shared launcher code' markers")
    before, _, rest = text.partition(_LAUNCHER_BEGIN)
    shared, _, after = rest.partition(_LAUNCHER_END)
    return before, shared, after


def sync_launchers(*, write: bool) -> list[str]:
    """Copy the shared section of the vetted-op launcher into the others, or report drift."""
    errors: list[str] = []
    try:
        shared = _launcher_parts(VETTED_OPS_LAUNCHER)[1]
        for path in SHARED_LAUNCHERS:
            before, have, after = _launcher_parts(path)
            if have == shared:
                continue
            if write:
                Path(path).write_text(
                    before + _LAUNCHER_BEGIN + shared + _LAUNCHER_END + after, encoding="utf-8"
                )
            else:
                errors.append(f"{path}: its shared section differs from {VETTED_OPS_LAUNCHER} (run --fix)")
    except (OSError, ValueError) as exc:
        errors.append(str(exc))
    return errors


def _security_tool_copies() -> dict[str, str]:
    copies = {
        SECURITY_TOOLS_LINK_HOOK: SECURITY_TOOLS_LINK_HOOK,
        PLUGIN_LINKS: PLUGIN_LINKS,
        # A directory, so the copy keeps the launcher's mode.
        "tools/cve-tool/launcher": "tools/cve-tool/launcher",
    }
    for tool, package in SECURITY_TOOLS.items():
        for part in (f"src/{package}", "pyproject.toml", "README.md"):
            copies[f"{tool}/{part}"] = f"{tool}/{part}"
    # The forwarder registry `issue-import-via-forwarder` reads, the shipping
    # adapter's doc its README row names, and the scan-format contract
    # `issue-import-from-scan` reads (adapters, email-delivered scans), and the
    # report-store contract its Step D publishes through.
    for path in (
        "tools/forwarder-relay/README.md",
        "tools/gmail/asf-relay.md",
        "tools/scan-format/README.md",
        "tools/report-store/README.md",
        *SKILL_READ_TOOL_DOCS,
        # The read-only gatherer agent `setup-isolated-setup-install` Step V.2
        # copies into ~/.claude/agents/. On a marketplace install it is copied
        # from the installed plugin (~/.claude/magpie/security-tools/...), never
        # from the sandbox-writable `<framework>` tree: its hook runs unsandboxed.
        "tools/agent-isolation/agents/magpie-gatherer.md",
        "tools/agent-isolation/agents/magpie-gatherer-offline.md",
        *USER_SCOPE_SCRIPTS,
        # The helper that copies a user-scope file out of a framework checkout
        # (isolated-setup-update/script-inventory.md). An agent runs only this
        # shipped copy, which the sandbox cannot write: the checkout's own copy
        # is code the agent can edit, so it cannot vouch for that checkout.
        "tools/agent-isolation/verified-copy.sh",
        # The root-owned managed-settings dispatcher, installed with sudo from
        # this shipped copy.
        "tools/agent-isolation/container-gateway-dispatch.sh",
        # The SHA-256 of every released version of those scripts, which the
        # upgrade reads to tell an older shipped copy from local edits.
        "tools/agent-isolation/shipped-hashes.json",
        # audit-report's default schema, read framework-relative
        # (release_management/audit_report/record.py DEFAULT_SCHEMA).
        "plugins/magpie-release-management/skills/audit-report/audit-record-schema.md",
        # detect-harness runs the same self-contained detector as setup.
        "plugins/magpie-setup/skills/setup/setup_preflight/harness.py",
        # The workflow template `release-prepare` passes as `--template` when it
        # proposes ASF automated signing (prepare/automated-signing.md).
        "plugins/magpie-setup/templates/workflows/release-candidate.yml",
    ):
        copies[path] = path
    # The organization manifests `release_config.org_manifest_chain` reads
    # framework-relative, so a project inheriting a key from its organization
    # (`cve_authority.tool`, `release_process.automated_signing`) resolves it on a
    # marketplace install too; the session hook copies them under `<framework>`.
    # Globbed from the repository root, not the working directory: this runs at
    # import time, and the tests import the module from tools/dev.
    repo = Path(__file__).resolve().parents[2]
    for manifest in sorted((repo / "organizations").glob("*/organization.md")):
        if manifest.parent.name != "_template":
            rel = manifest.relative_to(repo).as_posix()
            copies[rel] = rel
    for name in SECURITY_STATS_DASHBOARD_FILES:
        path = f"tools/security-tracker-stats-dashboard/{name}"
        copies[path] = path
    # Every skill's `scripts/`: a skill runs them as
    # `<framework>/plugins/magpie-<family>/skills/<alias>/scripts/…`, never from
    # `<skill-dir>`, because on a marketplace install the skill directory sits in
    # the plugin cache, which the sandbox cannot read; the session hook puts this
    # copy under `<framework>`, which it can.
    # Script files only: a README beside them links into the framework tree,
    # where the copy cannot follow.
    for script in sorted((repo / "plugins").glob("magpie-*/skills/*/scripts/**/*")):
        if script.is_file() and script.suffix != ".md" and "__pycache__" not in script.parts:
            rel = script.relative_to(repo).as_posix()
            copies[rel] = rel
    # The gateway package `container-gateway-hook.sh` runs, which the install
    # copies to ~/.claude/scripts/container-gateway/src/ beside the hook.
    copies[CONTAINER_GATEWAY_PACKAGE] = CONTAINER_GATEWAY_PACKAGE
    return copies


SUBSTRATE_PLUGINS: dict[str, dict] = {
    "magpie-agent-guard": {
        "description": (
            "Apache Magpie \u2014 deterministic pre-execution command guard: a PreToolUse hook "
            "that denies shell commands which would break a hard framework rule. Runs from "
            "the installed plugin, so no repository or worktree needs a local copy."
        ),
        # Materialize the runtime package inside the plugin. Marketplace clients
        # may drop symlinks whose targets escape the plugin root.
        "copies": {
            "tools/agent-guard/src/agent_guard": "tools/agent-guard/src/agent_guard",
            "launcher/magpie-python": LAUNCHER,
        },
        "links": {},
        # Files that must exist inside the generated plugin for the hook to fire.
        "must_resolve": (AGENT_GUARD_ENGINE, "launcher/magpie-python"),
        "hook_config": {
            "description": "Apache Magpie agent guard",
            "hooks": {
                "PreToolUse": [
                    {
                        "matcher": "Bash",
                        "hooks": [
                            {
                                "type": "command",
                                "command": AGENT_GUARD_HOOK_COMMAND,
                                "timeout": 30,
                            }
                        ],
                    },
                    # Claude Code's other shell tools, and Grok's `monitor`, which Grok does not
                    # map from `Monitor`; apart from `Bash`, since Grok reads this file too
                    {
                        "matcher": "Monitor|PowerShell|monitor",
                        "hooks": [
                            {
                                "type": "command",
                                "command": AGENT_GUARD_HOOK_COMMAND,
                                "timeout": 30,
                            }
                        ],
                    },
                ]
            },
        },
    },
    "magpie-vetted-ops": {
        "description": (
            "Apache Magpie \u2014 vetted-ops: a dispatcher for fixed, policy-scoped forge "
            "operations, so a session needs one allowlist entry instead of a dozen wildcard "
            "`ask` rules. Runs from the installed plugin, which is what keeps the operation "
            "catalogue out of reach of the agent that calls it."
        ),
        "links": {},
        "copies": {
            "tools/vetted-ops/src/vetted_ops": "tools/vetted-ops/src/vetted_ops",
            PLUGIN_LINKS: PLUGIN_LINKS,
            "tools/vetted-ops/hooks": "tools/vetted-ops/hooks",
            "tools/vetted-ops/pyproject.toml": "tools/vetted-ops/pyproject.toml",
            "tools/vetted-ops/README.md": "tools/vetted-ops/README.md",
            "tools/vetted-ops/launcher": "tools/vetted-ops/launcher",
            # Fixed Discussions reads use the adapter shipped beside the dispatcher.
            "tools/mail-archive-github-discussions/src/magpie_github_discussions": (
                "tools/mail-archive-github-discussions/src/magpie_github_discussions"
            ),
            "tools/mail-archive-github-discussions/pyproject.toml": "tools/mail-archive-github-discussions/pyproject.toml",
            "tools/mail-archive-github-discussions/README.md": "tools/mail-archive-github-discussions/README.md",
            # The security-tracker backends vetted-ops runs beside itself
            # (tracker_backends.backend_dir): real copies, not links, so a
            # self-contained install (Codex, a plugin cache) carries them.
            "tools/jira/src/jira_bridge": "tools/jira/src/jira_bridge",
            "tools/jira/pyproject.toml": "tools/jira/pyproject.toml",
            "tools/jira/README.md": "tools/jira/README.md",
            "tools/local-tracker/src/magpie_local_tracker": "tools/local-tracker/src/magpie_local_tracker",
            "tools/local-tracker/pyproject.toml": "tools/local-tracker/pyproject.toml",
            "tools/local-tracker/README.md": "tools/local-tracker/README.md",
            # The Vulnogram CVE-tool client the cve-* operations run beside
            # vetted-ops (cve_tool.tool_dir), for the same reason: a copy the
            # agent cannot write, so the out-of-sandbox command is the shipped one.
            "tools/cve-tool-vulnogram/oauth-api/src/vulnogram_api": (
                "tools/cve-tool-vulnogram/oauth-api/src/vulnogram_api"
            ),
            "tools/cve-tool-vulnogram/oauth-api/pyproject.toml": "tools/cve-tool-vulnogram/oauth-api/pyproject.toml",
            "tools/cve-tool-vulnogram/oauth-api/README.md": "tools/cve-tool-vulnogram/oauth-api/README.md",
            # The write lock every posting batch skill takes. It ships here, not
            # in magpie-security-tools, because this plugin is on every install;
            # the hook copies it to ~/.cache, where the sandboxed skills can read it.
            "tools/skill-lock/src/skill_lock": "tools/skill-lock/src/skill_lock",
            "tools/skill-lock/pyproject.toml": "tools/skill-lock/pyproject.toml",
            "tools/skill-lock/README.md": "tools/skill-lock/README.md",
            # The launcher the session-start hook publishes through, and the
            # install source its missing-launcher message names.
            "launcher/magpie-python": LAUNCHER,
        },
        # The entry points skills invoke, and the hook that keeps the fixed paths
        # permission rules name (~/.claude/magpie/vetted-ops, ~/.claude/magpie/skill-lock)
        # on this version.
        "must_resolve": (VETTED_OPS_ENTRY, SKILL_LOCK_ENTRY, VETTED_OPS_LINK_HOOK, VETTED_OPS_LAUNCHER),
        "hook_config": {
            "description": "Apache Magpie vetted operations",
            "hooks": {
                "SessionStart": [
                    {
                        "hooks": [
                            {
                                "type": "command",
                                "command": f'{_LINK_HOOK_BASH} "${{CLAUDE_PLUGIN_ROOT}}/{VETTED_OPS_LINK_HOOK}"',
                                "timeout": 10,
                            }
                        ],
                    }
                ]
            },
        },
    },
    "magpie-security-tools": {
        "description": (
            "Apache Magpie \u2014 the framework tools the skills run as <framework>/tools/<tool> "
            "(security tracker edits and CVE JSON, PR and release management, contributor "
            "metrics, the privacy gate, setup's permission audit), shipped so a marketplace "
            "install needs no framework checkout. The name is historical: every family that "
            "runs one of these tools needs this plugin."
        ),
        "links": {},
        "copies": _security_tool_copies(),
        "must_resolve": (
            "tools/security-management/src/security_management/cli.py",
            SECURITY_TOOLS_LINK_HOOK,
            CVE_TOOL_LAUNCHER,
        ),
        "hook_config": {
            "description": "Apache Magpie security tools",
            "hooks": {
                "SessionStart": [
                    {
                        "hooks": [
                            {
                                "type": "command",
                                "command": f'{_LINK_HOOK_BASH} "${{CLAUDE_PLUGIN_ROOT}}/{SECURITY_TOOLS_LINK_HOOK}"',
                                "timeout": 10,
                            }
                        ],
                    }
                ]
            },
        },
    },
    "magpie-adversarial-review": {
        "description": (
            "Apache Magpie \u2014 adversarial review: runs other models' CLIs (Codex, Copilot, "
            "Antigravity, Pi, Grok, Goose, Claude) read-only over a change before its PR is created, and "
            "merges their findings. Runs from the installed plugin, so no repository needs a copy."
        ),
        "copies": {PLUGIN_LINKS: PLUGIN_LINKS},
        # The Claude Code command is a generated file in the tool (pinned there by a
        # test against the generator), published at the plugin's `commands/`.
        "links": {
            "tools/adversarial-review": "adversarial-review",
            "commands/adversarial-review.md": "adversarial-review/commands/adversarial-review.md",
        },
        # The entry point, the published command, and the hook that keeps the
        # fixed path the sandbox exclusion names (~/.claude/magpie/adversarial-review)
        # on this version.
        "must_resolve": (
            ADVERSARIAL_REVIEW_ENTRY,
            "commands/adversarial-review.md",
            ADVERSARIAL_REVIEW_LINK_HOOK,
            ADVERSARIAL_REVIEW_LAUNCHER,
        ),
        "hooks": {
            "SessionStart": [
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": f'{_LINK_HOOK_BASH} "${{CLAUDE_PLUGIN_ROOT}}/{ADVERSARIAL_REVIEW_LINK_HOOK}"',
                            "timeout": 10,
                        }
                    ],
                }
            ]
        },
    },
}


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, ValueError) as exc:
        return None, f"{path}: cannot read/parse ({exc})"


def validate_manifest(path: Path, expected_name: str, inherited: dict | None = None) -> list[str]:
    """A plugin.json must exist, be valid JSON, name itself correctly, and
    declare its skills + a description. Per-family manifests additionally carry
    the root manifest's shared metadata (`inherited`) verbatim."""
    if not path.is_file():
        return [f"{path}: missing plugin manifest"]
    data, err = load_json(path)
    if err:
        return [err]
    errors: list[str] = []
    if data.get("name") != expected_name:
        errors.append(f"{path}: name is {data.get('name')!r}, expected {expected_name!r}")
    if data.get("skills") != "./skills":
        errors.append(f"{path}: 'skills' is {data.get('skills')!r}, expected './skills'")
    if not str(data.get("description", "")).strip():
        errors.append(f"{path}: missing/empty 'description'")
    for key, want in (inherited or {}).items():
        if data.get(key) != want:
            errors.append(
                f"{path}: {key!r} is {data.get(key)!r}, expected {want!r} (inherited from {ROOT_MANIFEST})"
            )
    return errors


def substrate_manifest(name: str, shared: dict) -> dict:
    """The manifest `--fix` writes for a substrate plugin — the single source of
    truth `check` compares the on-disk file against."""
    spec = SUBSTRATE_PLUGINS[name]
    manifest = {"name": name, "description": spec["description"], **shared}
    # Some substrate plugins still publish inline manifest hooks. Others, such
    # as magpie-agent-guard, use hook_config so Claude and Grok share a single
    # hooks/hooks.json registration source.
    if "hooks" in spec:
        manifest["hooks"] = spec["hooks"]
    return manifest


def check_setup_templates() -> list[str]:
    """magpie-setup ships the project templates as real files, and
    `projects/_template` mirrors them rather than holding a second copy."""
    errors: list[str] = []
    index = SETUP_TEMPLATES / "project.md"
    if SETUP_TEMPLATES.is_symlink() or not index.is_file():
        errors.append(
            f"{SETUP_TEMPLATES}: must be a real directory holding {index.name} — "
            f"a marketplace install of magpie-setup would ship no templates to scaffold from"
        )
    if not SETUP_TEMPLATES_MIRROR.is_symlink():
        errors.append(f"{SETUP_TEMPLATES_MIRROR}: expected a symlink to {SETUP_TEMPLATES_MIRROR_TARGET}")
    elif SETUP_TEMPLATES_MIRROR.readlink() != SETUP_TEMPLATES_MIRROR_TARGET:
        errors.append(
            f"{SETUP_TEMPLATES_MIRROR} -> {SETUP_TEMPLATES_MIRROR.readlink()} "
            f"(expected {SETUP_TEMPLATES_MIRROR_TARGET})"
        )
    return errors


def _root_exclude_newer() -> str:
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    value = data["tool"]["uv"]["exclude-newer"]
    if not isinstance(value, str) or not value:
        raise ValueError(f"{PYPROJECT}: [tool.uv] exclude-newer must be a non-empty string")
    return value


def _with_exclude_newer(text: str) -> str:
    key = f"exclude-newer = {json.dumps(_root_exclude_newer())}"
    table = re.search(r"(?ms)^\[tool\.uv\][ \t]*\n(.*?)(?=^\[|\Z)", text)
    if table:
        block = table.group(0)
        if re.search(r"(?m)^exclude-newer[ \t]*=", block):
            block = re.sub(r"(?m)^exclude-newer[ \t]*=.*$", key, block, count=1)
        else:
            block = block.replace("\n", f"\n{key}\n", 1)
        return text[: table.start()] + block + text[table.end() :]
    if re.search(r"(?m)^\[tool\.uv\.", text):
        return re.sub(r"(?m)^(?=\[tool\.uv\.)", f"[tool.uv]\n{key}\n\n", text, count=1)
    return text.rstrip("\n") + f"\n\n[tool.uv]\n{key}\n"


def _packaged_pyproject(src: Path, copies: dict[str, str]) -> bytes:
    """A copied tool's pyproject, made to resolve inside the plugin.

    The workspace root's `[tool.uv.sources]` does not ship, so the `dev` group
    (which names a workspace member) is dropped, and every dependency that is
    another copied tool gets a path source to that copy.
    """
    shipped: dict[str, Path] = {}
    for src_rel in copies.values():
        candidate = Path(src_rel)
        if candidate.name == "pyproject.toml" and candidate.is_file():
            data = tomllib.loads(candidate.read_text(encoding="utf-8"))
            shipped[str(data.get("project", {}).get("name", ""))] = candidate.parent
    text = src.read_text(encoding="utf-8")
    text = re.sub(r"(?ms)^\[dependency-groups\]\n.*?(?=^\[|\Z)", "", text).rstrip("\n") + "\n"
    # The shared ruff base (`tools/dev/shared/ruff.toml`) does not ship either,
    # and ruff fails on an `extend` it cannot read. The copy is linted at its
    # source, so it needs none of those settings.
    text = re.sub(r'(?m)^extend = "[^"\n]*dev/shared/ruff\.toml"\n', "", text)
    deps = tomllib.loads(text).get("project", {}).get("dependencies", [])
    names = [re.split(r"[\s<>=!~;\[]", dep, maxsplit=1)[0] for dep in deps]
    local = {n: shipped[n] for n in names if n in shipped}
    if local:
        rel = {n: os.path.relpath(path, src.parent) for n, path in local.items()}
        # A tool that declares its own `[tool.uv.sources]` names a sibling as
        # `{ workspace = true }`, which resolves only inside the workspace the
        # plugin does not ship. Drop that line for every shipped dependency;
        # the path source below replaces it.
        for name in rel:
            text = re.sub(rf"(?m)^{re.escape(name)}\s*=\s*\{{\s*workspace\s*=\s*true\s*\}}[ \t]*\n", "", text)
        lines = "".join(f'{n} = {{ path = "{p}" }}\n' for n, p in sorted(rel.items()))
        if re.search(r"(?m)^\[tool\.uv\.sources\][ \t]*$", text):
            text = re.sub(
                r"(?m)^(\[tool\.uv\.sources\][ \t]*\n)", lambda m: m.group(1) + lines, text, count=1
            )
        else:
            text += "\n[tool.uv.sources]\n" + lines
    text = _with_exclude_newer(text)
    return text.encode()


# A link target a comment template leaves for the skill to fill in, such as
# `RECORD_URL`: not a path, so it ships as it is.
TEMPLATE_URL_RE = re.compile(r"[A-Z][A-Z_]*_URL")


@functools.cache
def _copied_sources(root: Path, rels: tuple[str, ...]) -> tuple[frozenset[Path], frozenset[Path]]:
    """Every copied source under *root*, resolved, and the directories among them.

    Kept for the run: resolving them again for each link was most of its time.
    """
    resolved = frozenset((root / rel).resolve() for rel in rels)
    return resolved, frozenset(source for source in resolved if source.is_dir())


def packaged_file_bytes(src: Path, copies: dict[str, str]) -> bytes:
    """Keep shipped links local and point framework links at their public source."""
    if src.name == "pyproject.toml":
        return _packaged_pyproject(src, copies)
    if src.suffix != ".md":
        return src.read_bytes()

    root = Path.cwd().resolve()
    sources, source_dirs = _copied_sources(root, tuple(copies.values()))

    def rebase(match: re.Match[str]) -> str:
        target, title = match.group(1), match.group(2) or ""
        if ":" in target or target.startswith(("#", "/", "<")):
            return match.group(0)
        path, sep, fragment = target.partition("#")
        if TEMPLATE_URL_RE.fullmatch(path):
            return match.group(0)
        resolved = (src.parent / path).resolve()
        if resolved in sources or not source_dirs.isdisjoint(resolved.parents):
            # Every copied tree preserves its layout beneath the tool root.
            # Current runtime README links are relative to that same root.
            return match.group(0)
        try:
            relative = resolved.relative_to(root).as_posix()
        except ValueError:
            # An outside-repository link has no public framework equivalent.
            # Preserve it for the link checker to report against the source.
            return match.group(0)
        return f"](https://github.com/apache/magpie/blob/main/{relative}{sep}{fragment}{title})"

    output: list[str] = []
    fence: tuple[str, int] | None = None
    for line in src.read_text(encoding="utf-8").splitlines(keepends=True):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = (token[0], len(token))
            elif token[0] == fence[0] and len(token) >= fence[1]:
                fence = None
            output.append(line)
        elif fence is not None:
            output.append(line)
        else:
            output.append(re.sub(r"\]\(([^)\s]+)(\s+\"[^\"]*\"|\s+'[^']*')?\)", rebase, line))
    return "".join(output).encode()


def check_family_copies(name: str) -> list[str]:
    """Report missing or stale generated files and mode mismatches in a family plugin."""
    copies = FAMILY_COPIES.get(name, {})
    errors = []
    for dest_rel, src_rel in copies.items():
        pdir = PLUGINS / name
        dest_rel_path = Path(dest_rel)
        dest = pdir / dest_rel_path
        src = Path(src_rel)
        if not src.is_file():
            errors.append(f"{name}: source {src} for {dest} is missing")
            continue
        for depth in range(1, len(dest_rel_path.parts)):
            ancestor = pdir.joinpath(*dest_rel_path.parts[:depth])
            if ancestor.is_symlink():
                errors.append(
                    f"{name}: generated copy {dest} has symlink ancestor {ancestor} (regenerate with --fix)"
                )
                break
        else:
            if not dest.is_file() or dest.is_symlink():
                errors.append(f"{name}: missing generated copy {dest} (regenerate with --fix)")
            elif dest.read_bytes() != packaged_file_bytes(src, copies):
                errors.append(f"{name}: {dest} is out of sync with {src} (regenerate with --fix)")
            elif (dest_mode := stat.S_IMODE(dest.stat().st_mode)) & 0o111 != (
                src_mode := stat.S_IMODE(src.stat().st_mode)
            ) & 0o111:
                errors.append(
                    f"{name}: {dest} mode {oct(dest_mode)} differs from {src} {oct(src_mode)} "
                    "(regenerate with --fix)"
                )
    return errors


def family_copy_source_errors() -> list[str]:
    """Report missing sources before ``--fix`` mutates the repository."""
    return [
        f"{name}: source {src_rel} for {dest_rel} is missing"
        for name, copies in FAMILY_COPIES.items()
        for dest_rel, src_rel in copies.items()
        if not Path(src_rel).is_file()
    ]


def write_family_copies(name: str) -> None:
    """Write the generated files a family plugin must carry in its own root."""
    copies = FAMILY_COPIES.get(name, {})
    for dest_rel, src_rel in copies.items():
        pdir = PLUGINS / name
        dest_rel_path = Path(dest_rel)
        dest = pdir / dest_rel_path
        src = Path(src_rel)
        if not src.is_file():
            continue

        for depth in range(1, len(dest_rel_path.parts)):
            ancestor = pdir.joinpath(*dest_rel_path.parts[:depth])
            if ancestor.is_symlink():
                ancestor.unlink()
                break

        if dest.exists() or dest.is_symlink():
            if dest.is_symlink() or dest.is_file():
                dest.unlink()
            else:
                shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(packaged_file_bytes(src, copies))
        shutil.copymode(src, dest)


def check_substrate(name: str, shared: dict) -> list[str]:
    """A substrate plugin's manifest, hook wiring, and tool symlinks.

    Unlike a family plugin it declares no `skills`, so it gets its own checks
    rather than `validate_manifest`'s.
    """
    spec = SUBSTRATE_PLUGINS[name]
    pdir = PLUGINS / name
    path = pdir / ".claude-plugin" / "plugin.json"
    if not path.is_file():
        return [f"{path}: missing plugin manifest"]
    data, err = load_json(path)
    if err:
        return [err]

    errors: list[str] = []
    if data.get("name") != name:
        errors.append(f"{path}: name is {data.get('name')!r}, expected {name!r}")
    if not str(data.get("description", "")).strip():
        errors.append(f"{path}: missing/empty 'description'")
    if "skills" in data:
        errors.append(f"{path}: substrate plugins ship a tool, not skills — drop 'skills'")
    hook_config = spec.get("hook_config")
    if hook_config is not None and "hooks" in data:
        errors.append(f"{path}: substrate hook wiring belongs in hooks/hooks.json, not the manifest")
    elif hook_config is None and data.get("hooks") != spec.get("hooks"):
        errors.append(
            f"{path}: 'hooks' does not match the wiring the framework expects (regenerate with --fix)"
        )

    hook_path = pdir / "hooks" / "hooks.json"
    if hook_config is not None:
        if not hook_path.is_file():
            errors.append(f"{hook_path}: missing substrate hook configuration")
        else:
            hook_data, hook_err = load_json(hook_path)
            if hook_err:
                errors.append(hook_err)
            elif hook_data != hook_config:
                errors.append(
                    f"{hook_path}: hook wiring does not match the framework expectation "
                    "(regenerate with --fix)"
                )
    for key, want in (shared or {}).items():
        if data.get(key) != want:
            errors.append(
                f"{path}: {key!r} is {data.get(key)!r}, expected {want!r} (inherited from {ROOT_MANIFEST})"
            )

    for link_path, tool in spec["links"].items():
        link = pdir / link_path
        want = Path(TOOL_SYMLINK_TARGET.format(tool=tool))
        if not link.is_symlink():
            errors.append(f"{name}: {link} is missing or not a symlink (expected -> {want})")
        elif link.readlink() != want:
            errors.append(f"{name}: {link} -> {link.readlink()} (expected {want})")

    for dest_rel, src_rel in spec.get("copies", {}).items():
        dest = pdir / dest_rel
        src = Path(src_rel)
        if src.is_file():
            if not dest.is_file() or dest.read_bytes() != packaged_file_bytes(src, spec.get("copies", {})):
                errors.append(f"{name}: copied runtime file {dest} is out of sync (regenerate with --fix)")
            continue
        if not dest.is_dir():
            errors.append(f"{name}: {dest} is missing copied runtime tree")
        elif not src.is_dir():
            errors.append(f"{name}: source runtime tree {src} is missing")
        else:
            src_files = sorted(
                path.relative_to(src)
                for path in src.rglob("*")
                if path.is_file() and "__pycache__" not in path.parts
            )
            dest_files = sorted(
                path.relative_to(dest)
                for path in dest.rglob("*")
                if path.is_file() and "__pycache__" not in path.parts
            )
            if dest_files != src_files:
                errors.append(f"{name}: copied runtime tree {dest} is out of sync (regenerate with --fix)")
            else:
                for rel in src_files:
                    if (dest / rel).read_bytes() != (src / rel).read_bytes():
                        errors.append(
                            f"{name}: copied runtime file {dest / rel} is out of sync (regenerate with --fix)"
                        )

    # A manifest and its packaged runtime can both look right while the hook is dead if
    # the file the command names is not reachable from the plugin root.
    for rel in spec["must_resolve"]:
        if not (pdir / rel).is_file():
            consequence = (
                "the hook command names it, so the guard cannot execute"
                if "hook_config" in spec
                else "the tool's entry point names it, so every call would fail to start"
            )
            errors.append(f"{name}: {pdir / rel} does not resolve — {consequence}")
        elif rel in (VETTED_OPS_LAUNCHER, *SHARED_LAUNCHERS) and not os.access(pdir / rel, os.X_OK):
            errors.append(f"{name}: {pdir / rel} is not executable, so the command skills run cannot start")
    return errors


def write_substrate(name: str, shared: dict) -> None:
    """(Re)generate a substrate plugin dir: manifest + tool symlinks."""
    spec = SUBSTRATE_PLUGINS[name]
    pdir = PLUGINS / name
    (pdir / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    for link_path, tool in spec["links"].items():
        link = pdir / link_path
        link.parent.mkdir(parents=True, exist_ok=True)
        want = TOOL_SYMLINK_TARGET.format(tool=tool)
        if link.is_symlink():
            if link.readlink() == Path(want):
                continue
            link.unlink()
        link.symlink_to(want)

    for dest_rel, src_rel in spec.get("copies", {}).items():
        dest_rel_path = Path(dest_rel)
        dest = pdir / dest_rel_path
        src = Path(src_rel)

        # A previous substrate layout may have exposed this destination through
        # a symlink whose target lives outside the plugin. Remove that ancestor
        # symlink itself before touching any descendant, otherwise rmtree()
        # would follow it and delete source files in the framework checkout.
        for depth in range(1, len(dest_rel_path.parts)):
            ancestor = pdir.joinpath(*dest_rel_path.parts[:depth])
            if ancestor.is_symlink():
                ancestor.unlink()
                break

        if dest.exists() or dest.is_symlink():
            if dest.is_symlink() or dest.is_file():
                dest.unlink()
            else:
                shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.is_file():
            dest.write_bytes(packaged_file_bytes(src, spec.get("copies", {})))
            continue
        shutil.copytree(
            src,
            dest,
            ignore=shutil.ignore_patterns(
                "__pycache__",
                "*.pyc",
                ".pytest_cache",
                ".ruff_cache",
                ".mypy_cache",
            ),
        )

    (pdir / ".claude-plugin" / "plugin.json").write_text(
        json.dumps(substrate_manifest(name, shared), indent=2) + "\n", encoding="utf-8"
    )
    if hook_config := spec.get("hook_config"):
        hook_dir = pdir / "hooks"
        hook_dir.mkdir(parents=True, exist_ok=True)
        (hook_dir / "hooks.json").write_text(json.dumps(hook_config, indent=2) + "\n", encoding="utf-8")


def pyproject_version() -> tuple[str | None, list[str]]:
    """The framework version — the single authority every manifest mirrors."""
    try:
        version = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]
    except (OSError, ValueError, KeyError) as exc:
        return None, [f"{PYPROJECT}: cannot read project.version ({exc})"]
    return str(version), []


def manifest_version(path: Path) -> tuple[str | None, str | None]:
    """Read the version out of a manifest."""
    data, err = load_json(path)
    if err:
        return None, err
    return data.get("version"), None


def write_manifest_version(path: Path, version: str) -> list[str]:
    """Rewrite a manifest's version in place, touching nothing else."""
    text = path.read_text(encoding="utf-8")
    new, n = JSON_VERSION_RE.subn(rf"\g<1>{version}\g<2>", text, count=1)
    if n != 1:
        return [f"{path}: no 'version' declaration to rewrite"]
    path.write_text(new, encoding="utf-8")
    # The substitution is textual — confirm it produced the intended value.
    have, err = manifest_version(path)
    if err:
        return [err]
    if have != version:
        return [f"{path}: rewrite produced {have!r}, expected {version!r}"]
    return []


def check_ecosystem_versions(version: str) -> list[str]:
    """Every ecosystem manifest mirrors `pyproject.toml`'s version verbatim."""
    errors: list[str] = []
    for path in ECOSYSTEM_MANIFESTS:
        if not path.is_file():
            errors.append(f"{path}: missing (declares the framework version)")
            continue
        have, err = manifest_version(path)
        if err:
            errors.append(err)
        elif have != version:
            errors.append(f"{path}: version is {have!r}, expected {version!r} (from {PYPROJECT})")
    return errors


def validate_ap1_manifest(inherited: dict | None = None) -> list[str]:
    """The root `plugin.json` conforms to Agent Plugins 1.0.

    Enforced here rather than by a JSON-Schema dependency: the schema is small,
    closed, and the failure we actually care about is someone copying a
    Claude-only field (`skills`, `hooks`, `mcpServers`) into it, which AP1
    clients reject as a fatal manifest error rather than ignore.
    """
    if not AP1_MANIFEST.is_file():
        return [f"{AP1_MANIFEST}: missing (Agent Plugins 1.0 manifest)"]
    data, err = load_json(AP1_MANIFEST)
    if err:
        return [err]
    errors: list[str] = []

    if data.get("$schema") != AP1_SCHEMA:
        errors.append(
            f"{AP1_MANIFEST}: '$schema' is {data.get('$schema')!r}, expected {AP1_SCHEMA!r} "
            f"(without it, VS Code/Copilot fall back to the legacy format)"
        )
    name = data.get("name")
    if name != "magpie":
        errors.append(f"{AP1_MANIFEST}: name is {name!r}, expected 'magpie'")
    elif not AP1_NAME_RE.match(name):
        errors.append(f"{AP1_MANIFEST}: name {name!r} violates the AP1 name pattern")

    extra = sorted(set(data) - AP1_FIELDS)
    if extra:
        errors.append(
            f"{AP1_MANIFEST}: {', '.join(repr(k) for k in extra)} not permitted — "
            f"the AP1 manifest schema is closed to {len(AP1_FIELDS)} fields "
            f"(client-specific data belongs in 'extensions' or the client's own manifest)"
        )

    author = data.get("author")
    if author is not None:
        if not isinstance(author, dict):
            errors.append(f"{AP1_MANIFEST}: 'author' must be an object")
        else:
            bad = sorted(set(author) - AP1_AUTHOR_FIELDS)
            if bad:
                errors.append(
                    f"{AP1_MANIFEST}: author has {', '.join(repr(k) for k in bad)}; "
                    f"AP1 permits only {', '.join(sorted(AP1_AUTHOR_FIELDS))}"
                )

    # AP1 fixes the skills location; there is no manifest field to point
    # elsewhere, so the real `skills/` tree is what any AP1 client will load.
    if not SKILLS.is_dir():
        errors.append(f"{SKILLS}: missing — AP1 clients discover skills only here")

    for key, want in (inherited or {}).items():
        if data.get(key) != want:
            errors.append(
                f"{AP1_MANIFEST}: {key!r} is {data.get(key)!r}, expected {want!r} "
                f"(inherited from {ROOT_MANIFEST})"
            )
    return errors


def check_client_catalogs() -> list[str]:
    """The Codex and Copilot catalogs list every family plugin, and no all-in-one."""
    errors: list[str] = []
    for path in CLIENT_CATALOGS:
        if not path.is_file():
            errors.append(f"{path}: missing (client plugin catalog)")
            continue
        data, err = load_json(path)
        if err:
            errors.append(err)
            continue
        entries = data.get("plugins")
        if not isinstance(entries, list):
            errors.append(f"{path}: 'plugins' is missing or not a list")
            continue
        names = [e.get("name") for e in entries if isinstance(e, dict)]
        if "magpie" in names:
            errors.append(
                f"{path}: lists an all-in-one 'magpie' plugin. There is no all-in-one: "
                f"installing all ten families was never the advice, and the entry is what "
                f"forced every non-Claude client to take everything or nothing."
            )
        listed = {n for n in names if n}
        on_disk = {
            d.name
            for d in PLUGINS.glob("magpie-*")
            if d.is_dir() and d.name not in SUBSTRATE_PLUGINS and (d / "skills").is_dir()
        }
        if path == CODEX_CATALOG:
            on_disk |= CODEX_SUBSTRATES
        for fam in sorted(on_disk - listed):
            errors.append(f"{path}: missing family plugin entry '{fam}'")
        for extra in sorted(listed - on_disk - {"magpie"}):
            errors.append(f"{path}: lists '{extra}', which has no family plugin on disk")
        if path == CODEX_CATALOG:
            errors.extend(check_codex_policy(path, entries))
    return errors


def check_codex_policy(path: Path, entries: list) -> list[str]:
    """Codex `policy` values are closed enums; an unknown one rejects the file."""
    errors: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name", "?")
        policy = entry.get("policy")
        if policy is None:
            continue
        if not isinstance(policy, dict):
            errors.append(f"{path}: '{name}' has a 'policy' that is not an object")
            continue
        for field, allowed in CODEX_POLICY_ENUMS.items():
            if field not in policy:
                continue
            value = policy[field]
            if value not in allowed:
                errors.append(
                    f"{path}: '{name}' policy.{field} is {value!r} — Codex accepts only "
                    f"{', '.join(sorted(allowed))}. An unknown variant makes "
                    f"`codex plugin marketplace add` reject the whole catalogue"
                )
        if unknown := sorted(set(policy) - set(CODEX_POLICY_ENUMS)):
            errors.append(f"{path}: '{name}' policy has unknown field(s) {', '.join(unknown)}")
        # magpie-setup is the floor every adopter gets: it carries the
        # secure-isolation skills and the SessionStart upgrade check, so it
        # installs by default, and so does the vetted-ops dispatcher the
        # family skills call. Every other family is opt-in -- taking all ten
        # is the thing this framework argues against.
        installation = policy.get("installation")
        want = "INSTALLED_BY_DEFAULT" if name in CODEX_ALWAYS_INSTALLED else CODEX_REQUIRED_INSTALLATION
        if installation is not None and installation != want:
            errors.append(
                f"{path}: '{name}' policy.installation is {installation!r}, expected "
                f"{want!r}"
                + (
                    f" — {name} is always installed"
                    if name in CODEX_ALWAYS_INSTALLED
                    else " — every other family is opt-in, one problem at a time"
                )
            )
    return errors


def catalog_installation(name: str) -> str:
    """The `policy.installation` every client catalogue gives a plugin."""
    return "INSTALLED_BY_DEFAULT" if name in CODEX_ALWAYS_INSTALLED else CODEX_REQUIRED_INSTALLATION


def copilot_catalog_entry(name: str) -> dict:
    """A plugin entry for the GitHub Copilot / VS Code catalogue."""
    return {
        "name": name,
        "source": f"./plugins/{name}",
        "category": "maintenance",
        "policy": {"installation": catalog_installation(name)},
    }


def codex_catalog_entry(name: str) -> dict:
    """A plugin entry for the Codex catalogue."""
    return {
        "name": name,
        "source": {"source": "local", "path": f"./plugins/{name}"},
        "category": "maintenance",
        "policy": {"installation": catalog_installation(name)},
    }


def write_client_catalogs(fam: dict[str, set[str]]) -> list[str]:
    """Rebuild the `plugins` list of both non-Claude client catalogues from the family map.

    These catalogues are checked by `check_client_catalogs`, but `--fix` used to
    leave their family entries to hand editing: it repaired only the Codex
    substrates, reported success, and the next check failed with the same
    missing entry. Deriving both lists from the family map closes that loop.
    The whole `plugins` list is replaced, so a hand-added entry does not survive
    the next `--fix`.
    """
    families = [f"magpie-{family}" for family in sorted(fam)]
    errors: list[str] = []
    copilot = Path("marketplace.json")  # GitHub Copilot / VS Code
    if copilot.is_file():
        catalog, err = load_json(copilot)
        if err:
            errors.append(err)
        else:
            catalog["plugins"] = [copilot_catalog_entry(name) for name in families]
            copilot.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")
    if CODEX_CATALOG.is_file():
        catalog, err = load_json(CODEX_CATALOG)
        if err:
            errors.append(err)
        else:
            names = [*sorted(CODEX_SUBSTRATES), *families]
            catalog["plugins"] = sorted(
                (codex_catalog_entry(name) for name in names), key=lambda e: e["name"]
            )
            CODEX_CATALOG.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")
    return errors


def codex_family_manifest(name: str, description: str, shared: dict) -> dict:
    """The `.codex-plugin/plugin.json` `--fix` writes for a plugin in `CODEX_FAMILY_HOOKS`.

    A complete manifest, not an overlay: Codex reads it *instead of*
    `.claude-plugin/plugin.json`, so it repeats that manifest's name,
    description, shared metadata and skills path, and adds only `hooks`.
    """
    return {
        "name": name,
        "description": description,
        **shared,
        "skills": "./skills",
        "hooks": f"./{CODEX_HOOKS_FILE.as_posix()}",
    }


def check_codex_family_hooks(shared: dict) -> list[str]:
    """magpie-setup's upgrade check reaches Codex; the root Codex manifest wires no hook."""
    errors: list[str] = []
    root, err = load_json(ROOT_CODEX_MANIFEST)
    if err:
        errors.append(err)
    elif isinstance(root, dict) and "hooks" in root:
        errors.append(
            f"{ROOT_CODEX_MANIFEST}: declares 'hooks', but no catalogue installs the repo root "
            f"as a Codex plugin; the upgrade check is wired in "
            f"{PLUGINS / 'magpie-setup' / CODEX_HOOKS_FILE} (remove it, or run --fix)"
        )
    # A manifest outside CODEX_FAMILY_HOOKS is never regenerated, so it keeps the
    # version it was written with and a release would ship it stale.
    for path in sorted(PLUGINS.glob("*/.codex-plugin/plugin.json")):
        if path.parent.parent.name not in CODEX_FAMILY_HOOKS:
            errors.append(
                f"{path}: not generated, so a version bump leaves it behind -- "
                f"add {path.parent.parent.name} to CODEX_FAMILY_HOOKS and run --fix"
            )
    for name, want_hooks in sorted(CODEX_FAMILY_HOOKS.items()):
        pdir = PLUGINS / name
        claude, claude_err = load_json(pdir / ".claude-plugin" / "plugin.json")
        if claude_err:
            errors.append(claude_err)
            continue
        path = pdir / ".codex-plugin" / "plugin.json"
        if not path.is_file():
            errors.append(
                f"{path}: missing -- without it Codex reads hooks/hooks.json, which it cannot "
                "parse (regenerate with --fix)"
            )
        else:
            data, data_err = load_json(path)
            want = codex_family_manifest(name, claude.get("description", ""), shared)
            if data_err:
                errors.append(data_err)
            elif shared and data != want:
                errors.append(
                    f"{path}: does not match the Codex manifest the framework expects -- "
                    f"{pdir / '.claude-plugin' / 'plugin.json'}'s name, description and shared "
                    f"metadata, './skills', and 'hooks': './{CODEX_HOOKS_FILE.as_posix()}' "
                    "(regenerate with --fix)"
                )
        hooks_path = pdir / CODEX_HOOKS_FILE
        hooks, hooks_err = load_json(hooks_path)
        if hooks_err:
            errors.append(hooks_err)
        elif hooks != want_hooks:
            errors.append(
                f"{hooks_path}: does not match the Codex hook wiring the framework expects "
                "(regenerate with --fix)"
            )
    return errors


def write_codex_family_hooks(name: str, description: str, shared: dict) -> None:
    """(Re)generate a plugin's `.codex-plugin/plugin.json` and its Codex hook file."""
    pdir = PLUGINS / name
    (pdir / ".codex-plugin").mkdir(parents=True, exist_ok=True)
    (pdir / ".codex-plugin" / "plugin.json").write_text(
        json.dumps(codex_family_manifest(name, description, shared), indent=2) + "\n", encoding="utf-8"
    )
    (pdir / CODEX_HOOKS_FILE).parent.mkdir(parents=True, exist_ok=True)
    (pdir / CODEX_HOOKS_FILE).write_text(
        json.dumps(CODEX_FAMILY_HOOKS[name], indent=2) + "\n", encoding="utf-8"
    )


def codex_hook_sources(pdir: Path) -> list[tuple[str, object]]:
    """The hook definitions Codex loads for the plugin at `pdir`, as (label, value).

    Mirrors Codex's own resolution: the first of `.codex-plugin/plugin.json` and
    `.claude-plugin/plugin.json` (no plugin here carries an Agent Plugins root
    manifest), then its `hooks` entry -- a path, a list of paths, an inline
    object, or a list of them -- or, with none, `hooks/hooks.json` if present.
    A value that is not JSON comes back as an error string.
    """
    manifest = None
    for rel in (".codex-plugin/plugin.json", ".claude-plugin/plugin.json"):
        if (pdir / rel).is_file():
            manifest = pdir / rel
            break
    if manifest is None:
        return []
    data, err = load_json(manifest)
    if err:
        return [(str(manifest), err)]
    hooks = data.get("hooks") if isinstance(data, dict) else None
    if hooks is None:
        default = pdir / "hooks" / "hooks.json"
        hooks = [] if not default.is_file() else ["./hooks/hooks.json"]
    entries = hooks if isinstance(hooks, list) else [hooks]
    sources: list[tuple[str, object]] = []
    for index, entry in enumerate(entries):
        if isinstance(entry, str):
            path = pdir / entry.removeprefix("./")
            value, value_err = load_json(path)
            sources.append((str(path), value_err if value_err else value))
        else:
            sources.append((f"{manifest}#hooks[{index}]", entry))
    return sources


def check_codex_hook_files() -> list[str]:
    """Every hook definition a Codex-catalogued plugin exposes parses as Codex's `HooksFile`.

    Codex deserialises each with unknown fields denied, so a Claude-Code-only key
    (`$schema`, `modules`) is not ignored: it rejects the file and every hook in it.
    """
    catalog, err = load_json(CODEX_CATALOG)
    if err or not isinstance(catalog, dict):
        return []  # reported by check_client_catalogs
    errors: list[str] = []
    for entry in catalog.get("plugins", []):
        source = entry.get("source") if isinstance(entry, dict) else None
        rel = source.get("path") if isinstance(source, dict) else None
        if not isinstance(rel, str):
            continue
        for label, value in codex_hook_sources(Path(rel.removeprefix("./"))):
            if isinstance(value, str):
                errors.append(value)
            elif not isinstance(value, dict):
                errors.append(f"{label}: Codex expects a hooks object, found {type(value).__name__}")
            elif extra := sorted(set(value) - CODEX_HOOK_KEYS):
                errors.append(
                    f"{label}: top-level key(s) {', '.join(extra)} -- Codex accepts only "
                    f"{', '.join(sorted(CODEX_HOOK_KEYS))} and rejects the whole file, so none "
                    f"of its hooks run. Give the plugin a .codex-plugin/plugin.json whose "
                    f"'hooks' names a clean file (see CODEX_FAMILY_HOOKS)"
                )
    return errors


def check_claude_hook_files() -> list[str]:
    """Every plugin's `hooks/hooks.json` carries a `hooks` object, even an empty one.

    Claude Code releases inside the `claude-code` floor (`min_version` in
    `tools/agent-isolation/pinned-versions.toml`) require it: 2.1.220 rejects a
    mod's file that has only `$schema`, `description` and `modules` with
    "hooks: Invalid input: expected record, received undefined", so `claude
    plugin validate` fails on the plugin and `claude plugin list` reports it as
    failed to load, although a session still loads its skills. Later releases
    accept the file with or without the key, so an empty `"hooks": {}` costs
    nothing there. `check-claude-floor` catches this in CI; this check catches
    it on every commit without downloading Claude Code.
    """
    errors: list[str] = []
    for path in sorted(PLUGINS.glob("*/hooks/hooks.json")):
        data, err = load_json(path)
        if err:
            errors.append(err)
        elif not isinstance(data, dict) or not isinstance(data.get("hooks"), dict):
            errors.append(
                f"{path}: no 'hooks' object -- Claude Code releases inside the claude-code floor "
                "reject the file, so `claude plugin validate` fails and `claude plugin list` "
                'reports the plugin as failed to load. Add "hooks": {} next to "modules"'
            )
    return errors


def root_metadata() -> tuple[dict, list[str]]:
    """The subset of the root manifest that the family plugins inherit."""
    data, err = load_json(ROOT_MANIFEST)
    if err:
        return {}, [err]
    missing = [k for k in INHERITED if not data.get(k)]
    if missing:
        return {}, [f"{ROOT_MANIFEST}: missing {', '.join(repr(k) for k in missing)}"]
    return {k: data[k] for k in INHERITED}, []


def plugin_alias(skill: str, family: str) -> str:
    """The name a family plugin advertises ``skill`` under.

    Strips the longest leading family token the skill name repeats — the family
    itself (``pr-management-triage`` -> ``triage``) or its first segment
    (``release-vote-tally`` under ``release-management`` -> ``vote-tally``) —
    leaving the name alone when the remainder would be empty or when
    :data:`ALIAS_OVERRIDES` says the mechanical result reads badly.

    Aliases must be unique across every family, not only within one: the alias
    is also the skill's frontmatter ``name:``, and harnesses that keep skills in
    one flat namespace (Antigravity slash commands) would otherwise collide them. ``check``
    enforces that; :data:`ALIAS_OVERRIDES` resolves a repeat.
    """
    if skill in ALIAS_OVERRIDES:
        return ALIAS_OVERRIDES[skill]
    for prefix in sorted({family, family.split("-")[0]}, key=len, reverse=True):
        if skill.startswith(prefix + "-") and skill[len(prefix) + 1 :]:
            return skill[len(prefix) + 1 :]
    return skill


def aliases_for(family: str, skills: set[str]) -> dict[str, str]:
    """``{alias: skill}`` for one family, rejecting a within-family collision."""
    out: dict[str, str] = {}
    for skill in sorted(skills):
        alias = plugin_alias(skill, family)
        if alias in out:
            raise SystemExit(
                f"alias collision in magpie-{family}: '{skill}' and '{out[alias]}' "
                f"both reduce to '{alias}' — add an ALIAS_OVERRIDES entry"
            )
        out[alias] = skill
    return out


def families_from_frontmatter() -> dict[str, set[str]]:
    fam: dict[str, set[str]] = {}
    for path in sorted(SKILLS.glob("*/SKILL.md")):
        m = re.search(r"^family:\s*(\S+)", path.read_text(encoding="utf-8"), re.M)
        if m:
            fam.setdefault(m.group(1), set()).add(path.parent.name)
    return fam


#: AP1 manifest fields copied from the root `plugin.json` into each generated
#: family package; `name` and `description` are replaced per family.
AP1_FAMILY_COPIED_FIELDS = (
    "$schema",
    "version",
    "author",
    "homepage",
    "repository",
    "license",
    "keywords",
    "extensions",
)
#: Untracked / local-only artefacts never copied into a generated family package.
_MATERIALIZE_SKIP_NAMES = frozenset({"__pycache__", ".pytest_cache", ".DS_Store"})
_MATERIALIZE_SKIP_SUFFIXES = (".pyc", ".pyo")


def ap1_family_manifest(family: str, root_ap1: dict) -> dict:
    """The AP1 `plugin.json` for one family, derived from the root manifest."""
    manifest = {key: root_ap1[key] for key in AP1_FAMILY_COPIED_FIELDS if key in root_ap1}
    manifest["name"] = f"magpie-{family}"
    manifest["description"] = f"Apache Magpie — {DESC.get(family, family + ' family skills')}"
    ordered = {
        "$schema": manifest.pop("$schema"),
        "name": manifest.pop("name"),
        "version": manifest.pop("version"),
        "description": manifest.pop("description"),
    }
    ordered.update(manifest)
    return ordered


def _materialize_source_errors(sources: list[tuple[str, str, Path]]) -> list[str]:
    errors: list[str] = []
    for name, alias, src in sources:
        if not (src / "SKILL.md").is_file():
            errors.append(f"{name}: no skill directory '{alias}' for '{src}'")
            continue
        for path in sorted(src.rglob("*")):
            rel = path.relative_to(src)
            if any(part in _MATERIALIZE_SKIP_NAMES for part in rel.parts):
                continue
            if path.is_symlink():
                errors.append(f"{src}: symlink {rel} is not allowed in a materialised family package")
            elif not path.is_dir() and not path.is_file():
                errors.append(f"{src}: unsupported file type at {rel}")
    return errors


def _copy_materialized_tree(src: Path, dest: Path) -> None:
    for path in sorted(src.rglob("*")):
        rel = path.relative_to(src)
        if any(part in _MATERIALIZE_SKIP_NAMES for part in rel.parts):
            continue
        if path.name.endswith(_MATERIALIZE_SKIP_SUFFIXES):
            continue
        target = dest / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            shutil.copymode(path, target)


MATERIALIZED_CODEX_MARKETPLACE = "apache-magpie-families"
MATERIALIZED_CODEX_DISPLAY_NAME = "Apache Magpie family packages"


def _is_owned_materialized_catalog(agents: Path) -> bool:
    """Whether ``.agents`` holds only the catalogue this script writes."""
    if not agents.is_dir() or agents.is_symlink():
        return False
    for path in agents.rglob("*"):
        if path.is_symlink():
            return False
        rel = path.relative_to(agents).as_posix()
        if path.is_dir():
            if rel != "plugins":
                return False
        elif rel != "plugins/marketplace.json":
            return False
    return True


def _write_materialized_codex_catalog(dest: Path, names: list[str]) -> None:
    """Write the Codex marketplace that installs from the materialised directories."""
    catalog = {
        "name": MATERIALIZED_CODEX_MARKETPLACE,
        "interface": {"displayName": MATERIALIZED_CODEX_DISPLAY_NAME},
        "plugins": [
            {
                "name": name,
                "source": {"source": "local", "path": f"./{name}"},
                "category": "maintenance",
                "policy": {"installation": catalog_installation(name)},
            }
            for name in sorted(names)
        ],
    }
    path = dest / CODEX_CATALOG
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")


def materialize_family_plugins(dest: Path, fam: dict[str, set[str]] | None = None) -> list[str]:
    """Write self-contained AP1 family plugin directories under ``dest``.

    Each ``magpie-<family>/`` gets a closed-field AP1 ``plugin.json`` derived
    from the root manifest and real copies of its skills, with no symlinks.
    A Codex marketplace under ``.agents/plugins/`` points at those directories,
    so the output is itself an installable local marketplace with every family
    opt-in. Existing output is replaced only when ``dest`` holds nothing but
    the entries this run owns.
    """
    fam = fam if fam is not None else families_from_frontmatter()
    root_ap1, err = load_json(AP1_MANIFEST)
    if err:
        return [err]
    errors: list[str] = []
    if root_ap1.get("$schema") != AP1_SCHEMA:
        errors.append(f"{AP1_MANIFEST}: $schema is {root_ap1.get('$schema')!r}, expected {AP1_SCHEMA!r}")
    extra = sorted(set(root_ap1) - AP1_FIELDS)
    if extra:
        errors.append(f"{AP1_MANIFEST}: fields not permitted by AP1: {', '.join(extra)}")
    missing = [
        key for key in ("version", "author", "homepage", "repository", "license") if not root_ap1.get(key)
    ]
    if missing:
        errors.append(f"{AP1_MANIFEST}: missing {', '.join(missing)}")
    if errors:
        return errors

    expected_names = {f"magpie-{family}" for family in fam}
    catalog_root = CODEX_CATALOG.parts[0]
    dest_resolved = dest.resolve()
    plugins_resolved = PLUGINS.resolve()
    if dest_resolved == plugins_resolved or plugins_resolved in dest_resolved.parents:
        return [f"{dest}: refusing to write inside {PLUGINS}/"]
    if dest.exists():
        if not dest.is_dir():
            return [f"{dest}: output path exists and is not a directory"]
        unexpected = sorted(
            path.name
            for path in dest.iterdir()
            if path.name not in expected_names
            and not (path.name == catalog_root and _is_owned_materialized_catalog(path))
        )
        if unexpected:
            return [f"{dest}: refusing to replace unexpected entries: {', '.join(unexpected)}"]

    sources: list[tuple[str, str, Path]] = []
    for family, skills in sorted(fam.items()):
        name = f"magpie-{family}"
        for alias, _skill in sorted(aliases_for(family, skills).items()):
            sources.append((name, alias, PLUGINS / name / "skills" / alias))
    source_errors = _materialize_source_errors(sources)
    if source_errors:
        return source_errors

    if dest.exists():
        for child in sorted(dest.iterdir()):
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()
    dest.mkdir(parents=True, exist_ok=True)
    for family, skills in sorted(fam.items()):
        name = f"magpie-{family}"
        plugin_dir = dest / name
        skills_dir = plugin_dir / "skills"
        skills_dir.mkdir(parents=True)
        (plugin_dir / "plugin.json").write_text(
            json.dumps(ap1_family_manifest(family, root_ap1), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        for alias, _skill in sorted(aliases_for(family, skills).items()):
            _copy_materialized_tree(PLUGINS / name / "skills" / alias, skills_dir / alias)
    _write_materialized_codex_catalog(dest, sorted(expected_names))
    return []


def check_setup_preflight_package() -> list[str]:
    """magpie-setup ships `setup_preflight` as real files, and the workspace
    member's `src/` mirrors them rather than holding a second copy."""
    errors: list[str] = []
    entry = SETUP_PREFLIGHT_PACKAGE / "__main__.py"
    if SETUP_PREFLIGHT_PACKAGE.is_symlink() or not entry.is_file():
        errors.append(
            f"{SETUP_PREFLIGHT_PACKAGE}: must be a real directory holding {entry.name} — "
            f"a marketplace install of magpie-setup would ship no pre-flight checker"
        )
    if not SETUP_PREFLIGHT_MIRROR.is_symlink():
        errors.append(f"{SETUP_PREFLIGHT_MIRROR}: expected a symlink to {SETUP_PREFLIGHT_MIRROR_TARGET}")
    elif SETUP_PREFLIGHT_MIRROR.readlink() != SETUP_PREFLIGHT_MIRROR_TARGET:
        errors.append(
            f"{SETUP_PREFLIGHT_MIRROR} -> {SETUP_PREFLIGHT_MIRROR.readlink()} "
            f"(expected {SETUP_PREFLIGHT_MIRROR_TARGET})"
        )
    return errors


def project_targets(*, fix: bool = False) -> list[str]:
    """Embed the setup registry so harness.py can run alone under -I."""
    harness = SETUP_PREFLIGHT_PACKAGE / "harness.py"
    if not harness.is_file():  # A test fixture without the detector.
        return []
    collector = SETUP_PREFLIGHT_PACKAGE.parent.parent / "status/scripts/collect_status.py"
    for path in (collector, harness):
        if not path.is_file() or path.resolve() != Path.cwd() / path:
            return [f"{path}: expected a regular file in the setup plugin"]

    rows, source = runpy.run_path(str(collector))["load_agent_targets"]()
    if source != "agents.md" or [key for key, _, kind, _ in rows if kind == "canonical"] != ["universal"]:
        return ["setup/agents.md: expected a readable registry with universal as its only canonical target"]
    targets = {}
    for key, directory, _, _ in rows:
        # Relays point two levels up. Never embed a path that can escape the project.
        if key in targets or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", key):
            return [f"setup/agents.md: duplicate or invalid target id {key!r}"]
        if not re.fullmatch(r"\.[\w-]+/skills", directory):
            return [f"setup/agents.md: invalid project skills directory {directory!r}"]
        targets[key] = directory

    body = "".join(f'    "{key}": "{path}",\n' for key, path in targets.items())
    text = harness.read_text(encoding="utf-8")
    updated, count = re.subn(
        r"(?m)^PROJECT_TARGETS = \{\n(?:    .*\n)*\}$", "PROJECT_TARGETS = {\n" + body + "}", text
    )
    if count != 1:
        return [f"{harness}: expected one PROJECT_TARGETS block"]
    if updated == text:
        return []
    if not fix:
        return [f"{harness}: PROJECT_TARGETS differs from setup/agents.md (regenerate with --fix)"]
    harness.write_text(updated, encoding="utf-8")
    return []


def welcome_families(action: str) -> list[str]:
    """Run `setup_preflight.welcome` `check-constant` or `write-constant` here.

    The family map is a pure function of the frontmatter, so it is checked and
    regenerated with the rest of this script's frontmatter-derived output.
    A tree without the checker package (a test fixture) has nothing to check.
    """
    if not (SETUP_PREFLIGHT_PACKAGE / "welcome.py").is_file():
        return []
    result = subprocess.run(
        [sys.executable, "-m", "setup_preflight.welcome", action],
        capture_output=True,
        text=True,
        env={"PYTHONPATH": str(SETUP_PREFLIGHT_PACKAGE.parent), "PYTHONDONTWRITEBYTECODE": "1"},
        check=False,
    )
    if result.returncode == 0 or (action == "write-constant" and result.returncode == 1):
        return []
    detail = (result.stderr or result.stdout).strip()
    return [f"{SETUP_PREFLIGHT_PACKAGE}/families.py: {detail} (regenerate with --fix)"]


def _plugin_dirs(fam: dict[str, set[str]]) -> list[Path]:
    return [PLUGINS / name for name in sorted({f"magpie-{f}" for f in fam} | set(SUBSTRATE_PLUGINS))]


def check_icons(fam: dict[str, set[str]]) -> list[str]:
    """Every plugin carries the shared icon, byte for byte."""
    if not PLUGIN_ICON_SOURCE.is_file():
        return [f"{PLUGIN_ICON_SOURCE}: missing (the icon every plugin ships)"]
    want = PLUGIN_ICON_SOURCE.read_bytes()
    errors = []
    for pdir in _plugin_dirs(fam):
        icon = pdir / PLUGIN_ICON
        if not icon.is_file() or icon.read_bytes() != want:
            errors.append(f"{icon}: missing or differs from {PLUGIN_ICON_SOURCE} (regenerate with --fix)")
    return errors


def write_icons(fam: dict[str, set[str]]) -> None:
    want = PLUGIN_ICON_SOURCE.read_bytes()
    for pdir in _plugin_dirs(fam):
        icon = pdir / PLUGIN_ICON
        icon.parent.mkdir(parents=True, exist_ok=True)
        if not icon.is_file() or icon.read_bytes() != want:
            icon.write_bytes(want)


def check(fam: dict[str, set[str]]) -> list[str]:
    errors: list[str] = []

    market, err = load_json(MARKETPLACE)
    if err:
        return [err]
    entries = market.get("plugins", [])
    listed = {p.get("name") for p in entries}

    shared, meta_errs = root_metadata()
    errors += meta_errs
    errors += check_icons(fam)
    errors += sync_launchers(write=False)

    # 0) Every ecosystem manifest mirrors pyproject.toml's version.
    version, verr = pyproject_version()
    errors += verr
    if version is not None:
        errors += check_ecosystem_versions(version)

    # 1) The root manifest conforms to AP1, no catalogue lists an all-in-one,
    #    and magpie-setup's SessionStart hook script is present + referenced.
    errors += validate_ap1_manifest(shared)
    errors += check_client_catalogs()
    if "magpie" in listed:
        errors.append(f"{MARKETPLACE}: lists an all-in-one 'magpie' plugin; there is no all-in-one")
    # Upgrade detection rides on magpie-setup, which the recommended floor always
    # installs and which is the skill that performs the upgrade. It lived on the
    # all-in-one until that plugin was removed.
    if not UPGRADE_HOOK.is_file():
        errors.append(f"{UPGRADE_HOOK}: missing (magpie-setup's SessionStart upgrade check)")
    setup_manifest = PLUGINS / "magpie-setup" / ".claude-plugin" / "plugin.json"
    setup_hooks_manifest = PLUGINS / "magpie-setup" / "hooks" / "hooks.json"
    setup_types = PLUGINS / "magpie-setup" / "hooks" / "types.d.ts"
    setup_data, _setup_err = load_json(setup_manifest)
    if setup_types.is_file() and setup_data is not None and setup_data.get("types") != "./hooks/types.d.ts":
        errors.append(f"{setup_manifest}: 'types' must declare './hooks/types.d.ts'")
    if setup_hooks_manifest.is_file():
        hooks_data, hooks_err = load_json(setup_hooks_manifest)
        if hooks_err:
            errors.append(f"{setup_hooks_manifest}: {hooks_err}")
        elif hooks_data is not None:
            if not isinstance(hooks_data, dict):
                errors.append(f"{setup_hooks_manifest}: expected a JSON object")
            else:
                if not isinstance(hooks_data.get("modules"), list) or not hooks_data.get("modules"):
                    errors.append(f"{setup_hooks_manifest}: 'modules' is missing or not a non-empty list")
                if "check-upgrade.sh" not in json.dumps(hooks_data.get("hooks", {})):
                    errors.append(
                        f"{setup_hooks_manifest}: SessionStart hook does not reference check-upgrade.sh"
                    )
        if setup_data is not None and "hooks" in setup_data:
            errors.append(
                f"{setup_manifest}: declares inline 'hooks' while {setup_hooks_manifest} is present; "
                "drop inline 'hooks' to avoid duplicate hooks collision in Claude Code"
            )
    else:
        if setup_data is not None and "check-upgrade.sh" not in json.dumps(setup_data.get("hooks", {})):
            errors.append(f"{setup_manifest}: SessionStart hook does not reference check-upgrade.sh")
    errors += check_codex_family_hooks(shared)
    errors += check_codex_hook_files()
    errors += check_claude_hook_files()
    errors += check_setup_preflight_package()
    errors += project_targets()
    errors += welcome_families("check-constant")

    errors += check_setup_templates()

    # 2) Every marketplace entry resolves to a matching, uniquely-named manifest.
    seen: set[str] = set()
    for ent in entries:
        name = ent.get("name")
        source = ent.get("source")
        if not name or not source:
            errors.append(f"{MARKETPLACE}: entry missing 'name'/'source': {ent}")
            continue
        if name in seen:
            errors.append(f"{MARKETPLACE}: duplicate plugin entry '{name}'")
        seen.add(name)
        manifest = ROOT_MANIFEST if source == "." else Path(source) / ".claude-plugin" / "plugin.json"
        if not manifest.is_file():
            errors.append(f"{MARKETPLACE}: '{name}' source '{source}' has no {manifest}")
            continue
        data, jerr = load_json(manifest)
        if jerr is None and data.get("name") != name:
            errors.append(f"{MARKETPLACE}: '{name}' resolves to plugin.json named {data.get('name')!r}")
        if shared and ent.get("version") != shared["version"]:
            errors.append(
                f"{MARKETPLACE}: '{name}' version is {ent.get('version')!r}, "
                f"expected {shared['version']!r} (from {ROOT_MANIFEST})"
            )

    # 3) Per-family plugins: manifest well-formed + symlinks match the frontmatter.
    for family, skills in sorted(fam.items()):
        name = f"magpie-{family}"
        pdir = PLUGINS / name
        errors += check_family_copies(name)
        manifest_errs = validate_manifest(
            pdir / ".claude-plugin" / "plugin.json", name, inherited=shared or None
        )
        errors += manifest_errs
        if manifest_errs:
            continue
        if name not in listed:
            errors.append(f"{MARKETPLACE}: missing entry for '{name}'")

        sdir = pdir / "skills"
        # A family plugin OWNS its skills as real directories. Anything else
        # here is the pre-0.2 layout, where these were symlinks into the flat
        # tree — a shape Codex silently installs with zero skills.
        have: dict[str, Path] = {}
        for entry in sorted(sdir.iterdir()) if sdir.is_dir() else []:
            if entry.is_symlink():
                errors.append(
                    f"{name}: {entry} is a symlink; a family plugin must contain "
                    f"its skills as real directories"
                )
            elif entry.is_dir():
                have[entry.name] = entry
                if not (entry / "SKILL.md").is_file():
                    errors.append(f"{name}: {entry} has no SKILL.md")

        # Keyed on the advertised alias, not the flat name: the directory name
        # here is what the plugin invokes the skill as.
        want_links = aliases_for(family, skills)
        for alias in sorted(set(want_links) - set(have)):
            errors.append(
                f"{name}: missing skill directory '{alias}' for '{want_links[alias]}' (family={family})"
            )
        for alias in sorted(set(have) - set(want_links)):
            errors.append(f"{name}: stale skill directory '{alias}' — no family={family} skill claims it")

        # The flat tree is the mirror: skills/<flat> points back in here, so
        # every path that has always said skills/<flat> keeps resolving.
        for alias, flat in sorted(want_links.items()):
            mirror = SKILLS / flat
            want = Path(f"../plugins/{name}/skills/{alias}")
            if not mirror.is_symlink():
                errors.append(f"{mirror}: expected a symlink to {want}")
            elif mirror.readlink() != want:
                errors.append(f"{mirror} -> {mirror.readlink()} (expected {want})")

    # 3b) Aliases are unique across *all* families. The alias is the skill's
    #     frontmatter `name:`, and Antigravity registers skills by that name in
    #     one flat slash-command namespace, so a repeat across two families is a collision.
    owners: dict[str, list[str]] = {}
    for family, skills in sorted(fam.items()):
        for alias in aliases_for(family, skills):
            owners.setdefault(alias, []).append(f"magpie-{family}")
    for alias, plugins in sorted(owners.items()):
        if len(plugins) > 1:
            errors.append(
                f"alias '{alias}' is used by {', '.join(plugins)} — skill names must be "
                f"unique across families; add an ALIAS_OVERRIDES entry"
            )

    # 4) Substrate plugins: manifest + hook wiring + tool symlinks that resolve.
    for name in sorted(SUBSTRATE_PLUGINS):
        errors += check_substrate(name, shared)
        if name not in listed:
            errors.append(f"{MARKETPLACE}: missing entry for '{name}'")

    # 5) No orphan plugin dirs (a magpie-<x> that is neither a family nor substrate).
    for pdir in sorted(PLUGINS.glob("magpie-*")):
        if pdir.name in SUBSTRATE_PLUGINS:
            continue
        family = pdir.name[len("magpie-") :]
        if family not in fam:
            errors.append(f"orphan plugin '{pdir.name}': no skill declares family '{family}'")

    return errors


def unowned_entries(pdir: Path) -> list[str]:
    """Anything in a plugin dir that `--fix` did not generate.

    A blanket `rmtree` is safe only for as long as these directories hold
    nothing but a generated manifest and symlinks. The moment a family grows a
    `commands/`, an `agents/`, or a README, a blanket delete would silently
    discard it. So enumerate what regeneration owns and report anything else,
    so the operator gets an error naming the file instead of a quiet loss.
    """
    if not pdir.is_dir():
        return []
    mdir = pdir / ".claude-plugin"
    # A substrate plugin owns its generated tool parents instead of `skills/`.
    hook_dir = None
    if spec := SUBSTRATE_PLUGINS.get(pdir.name):
        owned = {mdir} | {pdir / Path(link).parts[0] for link in spec["links"]}
        owned |= {pdir / Path(dest).parts[0] for dest in spec.get("copies", {})}
        link_dirs = [pdir / Path(link).parent for link in spec["links"]]
        if "hook_config" in spec:
            hook_dir = pdir / "hooks"
            owned.add(hook_dir)
    else:
        owned = {mdir, pdir / "skills"}
        owned |= {pdir / Path(dest).parts[0] for dest in FAMILY_COPIES.get(pdir.name, {})}
        link_dirs = [pdir / "skills"]

    unexpected = sorted(p for p in pdir.iterdir() if p not in owned)

    if mdir.is_dir():
        unexpected += sorted(p for p in mdir.iterdir() if p.name not in ("plugin.json", PLUGIN_ICON.name))

    for sdir in link_dirs:
        if sdir.is_dir():
            unexpected += sorted(p for p in sdir.iterdir() if not p.is_symlink())

    if hook_dir is not None and hook_dir.is_dir():
        unexpected += sorted(p for p in hook_dir.iterdir() if p.name != "hooks.json")
    if not unexpected:
        return []
    return [
        (
            f"{pdir}: refusing to regenerate — not generated by --fix: "
            f"{', '.join(str(p) for p in unexpected)} "
            f"(move it out, or teach --fix to generate it)"
        )
    ]


def fix(fam: dict[str, set[str]]) -> int:
    # Regenerate the detector before write_substrate copies it into magpie-security-tools.
    if copy_errs := family_copy_source_errors() or project_targets(fix=True):
        for e in copy_errs:
            print(f"  - {e}", file=sys.stderr)
        return 1

    if launcher_errs := sync_launchers(write=True):
        for e in launcher_errs:
            print(f"  - {e}", file=sys.stderr)
        return 1

    # Propagate the authoritative version outward before reading the root
    # manifest's metadata, so a bump in pyproject.toml alone is enough.
    version, verr = pyproject_version()
    if verr or version is None:
        for e in verr or [f"{PYPROJECT}: no project.version"]:
            print(f"  - {e}", file=sys.stderr)
        return 1
    for path in ECOSYSTEM_MANIFESTS:
        if not path.is_file():
            print(f"  - {path}: missing (declares the framework version)", file=sys.stderr)
            return 1
        have, err = manifest_version(path)
        if err:
            print(f"  - {err}", file=sys.stderr)
            return 1
        if have != version:
            if write_errs := write_manifest_version(path, version):
                for e in write_errs:
                    print(f"  - {e}", file=sys.stderr)
                return 1
            print(f"{path}: version {have} -> {version}")

    shared, meta_errs = root_metadata()
    if meta_errs:
        for e in meta_errs:
            print(f"  - {e}", file=sys.stderr)
        print(
            f"\nCannot regenerate: the family plugins inherit {', '.join(INHERITED)} from {ROOT_MANIFEST}.",
            file=sys.stderr,
        )
        return 1

    # A plugin directory now holds the *canonical* skill directories, so the
    # old regenerate-from-scratch pass would destroy source. `--fix` rewrites
    # manifests and catalogue entries in place; the only directories it may
    # delete are orphans — a `magpie-<x>` that no skill's `family:` frontmatter
    # and no substrate spec claims any more.
    live = {f"magpie-{family}" for family in fam} | set(SUBSTRATE_PLUGINS)
    orphans = [p for p in sorted(PLUGINS.glob("magpie-*")) if p.name not in live]
    # Check every orphan *before* deleting any of them, so a stray file in the
    # last one does not leave the earlier ones already destroyed.
    if rm_errs := [e for pdir in orphans for e in unowned_entries(pdir)]:
        for e in rm_errs:
            print(f"  - {e}", file=sys.stderr)
        return 1
    for pdir in orphans:
        if any((pdir / "skills").glob("*/SKILL.md")):
            print(
                f"refusing to remove {pdir}: it contains real skills. "
                f"Move them out first — --fix will not delete source.",
                file=sys.stderr,
            )
            return 1
        shutil.rmtree(pdir)
    for name in sorted(SUBSTRATE_PLUGINS):
        write_substrate(name, shared)
    for family, skills in sorted(fam.items()):
        name = f"magpie-{family}"
        pdir = PLUGINS / name
        sdir = pdir / "skills"
        (pdir / ".claude-plugin").mkdir(parents=True, exist_ok=True)
        sdir.mkdir(parents=True, exist_ok=True)
        # Skill directories are source and are never generated: a family plugin
        # owns them, and the flat skills/<name> tree mirrors them back. --fix
        # regenerates manifests and catalog entries only.
        for alias, skill in sorted(aliases_for(family, skills).items()):
            if not (sdir / alias / "SKILL.md").is_file():
                print(
                    f"{name}: no skill directory '{alias}' for '{skill}'. Move "
                    f"skills/{skill} to {sdir / alias} and leave a symlink behind.",
                    file=sys.stderr,
                )
        manifest = {
            "name": name,
            "description": f"Apache Magpie — {DESC.get(family, family + ' family skills')}",
            **shared,
        }
        if (pdir / "hooks" / "types.d.ts").is_file():
            manifest["types"] = "./hooks/types.d.ts"
        manifest["skills"] = "./skills"
        if name == "magpie-setup" and not (pdir / "hooks" / "hooks.json").is_file():
            manifest["hooks"] = SETUP_HOOKS
        if name in USER_CONFIG:
            manifest["userConfig"] = USER_CONFIG[name]
        (pdir / ".claude-plugin" / "plugin.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
        if name in CODEX_FAMILY_HOOKS:
            write_codex_family_hooks(name, manifest["description"], shared)
        write_family_copies(name)

    write_icons(fam)

    # Nothing installs the repo root as a Codex plugin, so its manifest wires no hook.
    root_codex, root_codex_err = load_json(ROOT_CODEX_MANIFEST)
    if root_codex_err:
        print(f"  - {root_codex_err}", file=sys.stderr)
        return 1
    if isinstance(root_codex, dict) and "hooks" in root_codex:
        del root_codex["hooks"]
        ROOT_CODEX_MANIFEST.write_text(
            json.dumps(root_codex, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

    market, market_err = load_json(MARKETPLACE)
    if market_err:
        print(f"  - {market_err}", file=sys.stderr)
        return 1
    # Every entry is derived: the substrate plugins from their specs, the
    # families from `family:` frontmatter. Nothing is carried over — with the
    # all-in-one gone there is no entry left that `--fix` cannot reconstruct.
    if not isinstance(market.get("plugins"), list):
        print(f"  - {MARKETPLACE}: 'plugins' is missing or not a list", file=sys.stderr)
        return 1
    keep: list[dict] = []
    for name in sorted(SUBSTRATE_PLUGINS):
        keep.append(
            {
                "name": name,
                "source": f"./plugins/{name}",
                "version": shared["version"],
                "description": SUBSTRATE_PLUGINS[name]["description"],
            }
        )
    for family, skills in sorted(fam.items()):
        keep.append(
            {
                "name": f"magpie-{family}",
                "source": f"./plugins/magpie-{family}",
                "version": shared["version"],
                "description": f"Apache Magpie {family} family ({len(skills)} skills).",
            }
        )
    market["plugins"] = keep
    MARKETPLACE.write_text(json.dumps(market, indent=2) + "\n", encoding="utf-8")
    # Both non-Claude client catalogues are derived the same way. The Codex one
    # lists the self-contained substrate packages as well as the families:
    # outward symlinks are not installed there.
    if catalog_errs := write_client_catalogs(fam):
        for e in catalog_errs:
            print(f"  - {e}", file=sys.stderr)
        return 1
    if welcome_errs := welcome_families("write-constant"):
        for e in welcome_errs:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print("Regenerated per-family plugins + marketplace entries from frontmatter.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fix", action="store_true", help="regenerate plugins from frontmatter")
    ap.add_argument(
        "--fail-on-change",
        action="store_true",
        help="with --fix, exit 1 when drift was found (catches newly created untracked files under prek)",
    )
    ap.add_argument(
        "--materialize-dir",
        type=Path,
        metavar="DIR",
        help="write self-contained AP1 family plugin packages under DIR and exit",
    )
    ap.add_argument("files", nargs="*", help="(ignored; present for pre-commit)")
    args = ap.parse_args(argv)

    if args.materialize_dir is not None:
        if args.fix or args.fail_on_change:
            ap.error("--materialize-dir cannot be combined with --fix or --fail-on-change")
        errors = materialize_family_plugins(args.materialize_dir)
        if errors:
            for e in errors:
                print(f"  - {e}", file=sys.stderr)
            return 1
        print(f"Materialized AP1 family plugins under {args.materialize_dir}")
        return 0

    fam = families_from_frontmatter()
    if args.fix:
        before = check(fam) if args.fail_on_change else []
        rc = fix(fam)
        if rc != 0:
            return rc
        if args.fail_on_change and before:
            print("Family plugins were out of sync and have been regenerated:", file=sys.stderr)
            for e in before:
                print(f"  - {e}", file=sys.stderr)
            print("\nRe-stage any new or updated files and commit again.", file=sys.stderr)
            return 1
        return 0

    errors = check(fam)
    if errors:
        print("Family plugins are out of sync with skills' `family:` frontmatter:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        print("\nRun `magpie-python tools/dev/check-family-plugins.py --fix` to regenerate.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
