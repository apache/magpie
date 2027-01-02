# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0

"""Static checks for Magpie's user-scope Antigravity profile.

The profile is the user's ``~/.gemini/antigravity-cli/settings.json`` plus the
guard registration in ``~/.gemini/config/hooks.json``; the framework ships both
under ``tools/agent-isolation/antigravity/``. The required ask and deny rules are
derived from the Claude Code reference baseline (``expected.json``), so the two
profiles cannot drift apart. This is not an effective-policy evaluator: it does
not model Antigravity's rule matching, the account's permission preset, or a
running session.
"""

import re
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

TOOL_PERMISSIONS = ("proceed-in-sandbox", "request-review", "strict")
# Since agy 1.5.7 an unset agentMode starts in Auto; "" is the Default mode.
AGENT_MODES = ("", "plan")
GH_API_MUTATION = "command(regex:^gh api( .*)? (-X|-f|-F|--method|--field|--raw-field|--input))"
# The shipped guard command (tools/agent-isolation/antigravity/hooks.json), with
# only the engine path (the same in the check and in PYTHONPATH) and the deny
# reasons free. Antigravity blocks a call only on exit 0 with a deny decision on
# stdout and ignores any other exit, so every other shape is refused rather than
# reasoned about: a command that exits non-zero, skips the guard, switches it off
# or cannot import it fails open. A reason holds no quote, backslash or control
# character, so each fallback prints one valid JSON deny.
_DENY = r"""printf '%s\\n' '\{"decision": "deny", "reason": "[^'"\\\x00-\x1f]+"\}'"""
_ENGINE = r"""(?:\$\{HOME\}|[^"$`\\\x00-\x1f])+"""
GUARD_COMMAND = re.compile(
    r'\[ -x "\$HOME/\.local/bin/magpie-python" \] \|\| \{ ' + _DENY + r"; exit 0; \}; "
    r'\[ -f "(?P<engine>' + _ENGINE + r')/agent_guard/__init__\.py" \] \|\| \{ ' + _DENY + r"; exit 0; \}; "
    r'PYTHONPATH="(?P=engine)" "\$HOME/\.local/bin/magpie-python" -m agent_guard --antigravity \|\| ' + _DENY
)
# Agent-writable files that would let the agent change its own permissions,
# hooks, MCP servers, global skills and rules, or the vetted-ops grants.
CONFIG_WRITE_DENIES = (
    "write_file(~/.gemini/antigravity-cli/settings.json)",
    "write_file(~/.gemini/antigravity-cli/plugins)",
    "write_file(~/.gemini/antigravity-cli/skills)",
    "write_file(~/.gemini/antigravity-cli/rules)",
    "write_file(~/.gemini/config)",
    "write_file(.agents/hooks.json)",
    "write_file(.agents/mcp_config.json)",
    "write_file(.agents/rules.json)",
    "write_file(.agent/hooks.json)",
    "write_file(.agent/mcp_config.json)",
    "write_file(.agent/rules.json)",
    "write_file(~/.aws)",
    "write_file(~/.config/gcloud)",
    "write_file(~/.azure)",
    "write_file(~/.freehand)",
    "write_file(~/.config/apache-magpie/cloud)",
    "write_file(.apache-magpie-overrides/tools/vetted-ops)",
)
ENV_READ_DENIES = ("read_file(.env)", "read_file(.env.local)")
# Command rules match as a literal prefix and cannot express "exactly this command",
# so gh auth status asks: an allow would also run gh auth status --show-token, which
# prints the credential. The Claude baseline allows only the bare command, which has no
# Antigravity equivalent, so this ask is required here rather than mapped.
GH_AUTH_STATUS_ASK = "command(gh auth status)"
_GH_AUTH_STATUS = "gh auth status"
# Wildcard grants that remove a whole approval namespace.
BROAD_ALLOWS = (
    "command(*)",
    "unsandboxed(*)",
    "read_file(*)",
    "write_file(*)",
    "read_url(*)",
    "execute_url(*)",
    "mcp(*)",
)


def _command(rule: str) -> str | None:
    match = re.fullmatch(r"Bash\((.*?)\s?\*?\)", rule)
    return match.group(1).strip() if match else None


def required_rules(baseline: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Map the Claude baseline's denies and asks to Antigravity rule strings.

    ``Read(~/.x/**)`` becomes ``read_file(~/.x)``, ``Bash(cmd *)`` becomes
    ``command(cmd)``; the ``gh api`` mutation forms collapse into one regex
    rule, and Claude-specific vetted-ops paths are skipped.
    """
    permissions = baseline.get("permissions", {})
    deny: list[str] = []
    for rule in permissions.get("deny", []):
        if rule.startswith("Read(~/"):
            deny.append("read_file(" + rule[5:-1].removesuffix("/**") + ")")
        elif (command := _command(rule)) is not None:
            deny.append(f"command({command})")
    deny += [*ENV_READ_DENIES, *CONFIG_WRITE_DENIES]
    ask: list[str] = []
    for rule in permissions.get("ask", []):
        command = _command(rule)
        if command is None or "~/.claude" in command:
            continue
        mapped = (
            GH_API_MUTATION
            if command.startswith("gh api")
            else f"command({re.sub(r' --force(-with-lease)?$', '', command)})"
        )
        if mapped not in ask:
            ask.append(mapped)
    ask.append(GH_AUTH_STATUS_ASK)
    return deny, ask


def _write_path(rule: object) -> str | None:
    """The path of a write_file rule, up to its first wildcard; None for any other rule."""
    if not isinstance(rule, str) or not rule.startswith("write_file(") or not rule.endswith(")"):
        return None
    path = rule[len("write_file(") : -1]
    if "*" in path:
        path = path[: path.index("*")].rpartition("/")[0]
    return path.rstrip("/") or "/"


def _within(path: str, directory: str) -> bool:
    return path == directory or path.startswith(directory.rstrip("/") + "/")


def uncovered_edit_denies(
    allow_rule: object, deny: list[Any], baseline: dict[str, Any], home: str
) -> list[str]:
    """The baseline's Edit denies under the home directory that a write allow opens.

    A write_file rule covers everything below its path, so an allow opens a
    denied path above, at or below its own unless a deny rule holds it closed.
    """
    allowed = _write_path(allow_rule)
    if allowed is None:
        return []
    # An absolute allow may name the home directory or one above it.
    allowed = "~" if allowed == home or _within(home, allowed) else allowed
    closed = [_write_path(r) for r in deny if isinstance(r, str) and "*" not in r]
    opened = []
    for rule in baseline.get("permissions", {}).get("deny", []):
        if not rule.startswith("Edit(~/"):
            continue
        whole = rule[len("Edit(") : -1].removesuffix("/**")
        # For a wildcard such as ~/.cache/p10k-*, the directory that holds the matches.
        fixed = whole[: whole.index("*")].rpartition("/")[0] if "*" in whole else whole
        matches = _within(fixed, allowed) or (
            _within(allowed, whole) if whole == fixed else _matches_below(allowed, whole)
        )
        if matches and not any(c is not None and (_within(fixed, c) or _within(allowed, c)) for c in closed):
            opened.append(rule)
    return opened


def _matches_below(path: str, pattern: str) -> bool:
    """Whether path is, or lies below, a match of a pattern whose wildcards stay in one segment."""
    parts, wanted = path.split("/"), pattern.split("/")
    return len(parts) >= len(wanted) and all(
        fnmatchcase(part, want) for part, want in zip(parts, wanted, strict=False)
    )


def _covers_gh_auth_status(rule: object) -> bool:
    """True for a literal command rule whose prefix matches gh auth status with any arguments."""
    if not isinstance(rule, str) or not rule.startswith("command(") or not rule.endswith(")"):
        return False
    prefix = rule[len("command(") : -1]
    return bool(prefix) and not prefix.startswith("regex:") and _GH_AUTH_STATUS.startswith(prefix)


def _rules(settings: dict[str, Any], key: str, home: str) -> list[Any]:
    permissions = settings.get("permissions")
    values = permissions.get(key) if isinstance(permissions, dict) else None
    if not isinstance(values, list):
        return []
    # The install merge writes absolute home paths; compare in the shipped ~/ form.
    return [v.replace(f"({home}/", "(~/") if isinstance(v, str) else v for v in values]


def check_antigravity_settings(
    settings: dict[str, Any], baseline: dict[str, Any], home: str | None = None, *, live: bool = False
) -> list[str]:
    """Check the sandbox, approval mode, and rule coverage of ``settings.json``.

    ``live`` marks the user's installed profile rather than the shipped
    template. Antigravity matches absolute or workspace-relative paths and
    whether it expands ``~`` is unverified, so a live ``~/`` rule may enforce
    nothing: it is an error there, and only the absolute form satisfies the
    required rules.
    """
    home = home or str(Path.home())
    errors: list[str] = []
    if live:
        permissions = settings.get("permissions")
        for key in ("allow", "ask", "deny"):
            values = permissions.get(key) if isinstance(permissions, dict) else None
            for rule in values if isinstance(values, list) else []:
                if isinstance(rule, str) and "(~/" in rule:
                    errors.append(
                        f"settings.json: permissions.{key} rule {rule} uses ~/; write the absolute path "
                        f"({rule.replace('(~/', f'({home}/')})"
                    )
    if settings.get("enableTerminalSandbox") is not True:
        errors.append("settings.json: enableTerminalSandbox must be true")
    if settings.get("toolPermission") not in TOOL_PERMISSIONS:
        errors.append(f"settings.json: toolPermission must be one of {', '.join(TOOL_PERMISSIONS)}")
    if settings.get("allowNonWorkspaceAccess") is not False:
        errors.append("settings.json: allowNonWorkspaceAccess must be false")
    if settings.get("agentMode") not in AGENT_MODES:
        errors.append(
            'settings.json: agentMode must be "" (Default) or plan; since agy 1.5.7 an unset '
            "agentMode starts in Auto, and accept-edits and auto approve edits or commands "
            "without review"
        )

    allow = _rules(settings, "allow", home)
    ask = _rules(settings, "ask", home)
    deny = _rules(settings, "deny", home)
    for rule in allow:
        if not isinstance(rule, str):
            errors.append("settings.json: permissions.allow entries must be strings")
        elif rule in BROAD_ALLOWS or rule.startswith("unsandboxed("):
            errors.append(f"settings.json: permissions.allow must not grant {rule}")
        elif rule.startswith("command(gh auth") or (
            _covers_gh_auth_status(rule) and not any(_covers_gh_auth_status(r) for r in ask + deny)
        ):
            # Command rules match as a literal prefix, so an allow for gh auth status, or for
            # a shorter prefix such as gh, also runs gh auth status --show-token, which prints
            # the credential, unless an ask or deny rule covers it (Deny > Ask > Allow).
            errors.append(f"settings.json: permissions.allow must not grant {rule}; gh auth commands ask")
        else:
            errors += [
                f"settings.json: permissions.allow {rule} covers a path the baseline denies: {opened}"
                for opened in uncovered_edit_denies(rule, deny, baseline, home)
            ]
    required_deny, required_ask = required_rules(baseline)
    errors += [f"settings.json: permissions.deny is missing {r}" for r in required_deny if r not in deny]
    errors += [f"settings.json: permissions.ask is missing {r}" for r in required_ask if r not in ask]
    return errors


def check_antigravity_hooks(hooks: dict[str, Any]) -> list[str]:
    """Check for exactly one enabled guard registration on ``run_command``."""
    guards = 0
    other = False
    for config in hooks.values():
        if not isinstance(config, dict) or config.get("enabled") is False:
            continue
        for group in config.get("PreToolUse", []) or []:
            if not isinstance(group, dict):
                continue
            matcher = group.get("matcher", "")
            if not isinstance(matcher, str) or not (
                matcher in ("", "*") or re.fullmatch(matcher, "run_command")
            ):
                continue
            for hook in group.get("hooks", []) or []:
                command = hook.get("command") if isinstance(hook, dict) else None
                if not isinstance(command, str):
                    continue
                if GUARD_COMMAND.fullmatch(command.strip()):
                    guards += 1
                elif "agent_guard" in command:
                    other = True
    if guards == 1:
        return []
    hint = (
        "; an entry runs agent_guard in another form (such as the retired agent_guard/__init__.py, "
        "a guard without the fail-closed fallbacks, or one that can exit non-zero), which can let commands run unguarded"
        if other
        else ""
    )
    return [
        (
            f"hooks.json: expected exactly one enabled PreToolUse guard on run_command running the command "
            f"in tools/agent-isolation/antigravity/hooks.json, with only its engine path changed, found {guards}{hint}"
        )
    ]
