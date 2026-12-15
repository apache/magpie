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
"""Claude Code ``PreToolUse`` adapter (no argument): the hook schema Codex also
reuses, and the vetted-git check, which only Claude Code can apply because it
reads Claude Code's sandbox settings and its hook can ask."""

import json
import os
import sys
from pathlib import Path
from typing import Any

from .. import (
    _REDIRECTION_RE,
    ALLOW_EXIT,
    Segment,
    Verdict,
    _find_repo_root,
    _git_start_dir,
    _run,
    evaluate,
    git_subcommand_index,
    guarded_head,
    policy_source,
    split_segments,
)
from ..layers import main_worktree, personal_layers

# --------------------------------------------------------------------------- #
# vetted-git-redirect: a plain branch-moving `git` command inside the sandbox
#
# The sandbox keeps the harness files read-only (`.claude/` settings, hooks and
# skills, the other harnesses' skill directories, `.mcp.json`, plugin
# manifests, the vetted-ops policy and its `harness_paths`). A rebase, merge,
# pull, switch or branch checkout whose new commit changes one of them fails
# half-way: git has already rewritten the rest of the working tree, and HEAD
# and the index stay behind. `vetted-op-git` runs the same moves outside the
# sandbox, so the guard names it before the plain command runs.
# --------------------------------------------------------------------------- #

VETTED_GIT_OVERRIDE = "MAGPIE_ALLOW_SANDBOXED_GIT"
VETTED_GIT_LAUNCH = "uvx --from ~/.claude/magpie/vetted-ops vetted-op-git --caller <skill>"
#: Where Claude Code reads managed settings, highest precedence first.
CLAUDE_MANAGED_DIRS = (Path("/Library/Application Support/ClaudeCode"), Path("/etc/claude-code"))
#: Options that act on a rebase / merge already under way, not start one.
_GIT_IN_PROGRESS = {
    "rebase": frozenset({"--abort", "--quit", "--continue", "--skip", "--edit-todo", "--show-current-patch"}),
    "merge": frozenset({"--abort", "--quit", "--continue"}),
}
_GIT_HELP = frozenset({"-h", "--help"})
_SWITCH_CREATE = frozenset({"-c", "-C", "--create", "--force-create", "--orphan"})
_CHECKOUT_CREATE = frozenset({"-b", "-B", "--orphan"})
#: `git checkout` forms that restore files, never move HEAD.
_CHECKOUT_RESTORE = frozenset({"-p", "--patch"})
_CHECKOUT_VALUE_OPTIONS = frozenset({"-b", "-B", "--orphan", "--pathspec-from-file"})


def _read_json_file(path: Path) -> dict[str, object]:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except OSError, ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def claude_settings_layers(
    project_dir: Path, home: Path, managed_dirs: tuple[Path, ...] | None = None
) -> list[dict[str, object]]:
    """Claude Code's settings files that exist, highest precedence first.

    Managed settings (a `managed-settings.json` and its `managed-settings.d/`
    drop-ins), then the project's `settings.local.json` and `settings.json`,
    then the user's. A file that is missing or not valid JSON counts as empty.
    """
    paths: list[Path] = []
    for managed in CLAUDE_MANAGED_DIRS if managed_dirs is None else managed_dirs:
        paths.append(managed / "managed-settings.json")
        drop_ins = managed / "managed-settings.d"
        if drop_ins.is_dir():
            paths.extend(sorted(drop_ins.glob("*.json"), reverse=True))
    user_dir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")
    paths += [
        project_dir / ".claude" / "settings.local.json",
        project_dir / ".claude" / "settings.json",
        user_dir / "settings.json",
    ]
    return [layer for layer in (_read_json_file(p) for p in paths) if layer]


def _sandbox_setting(layers: list[dict[str, object]], key: str) -> object:
    """The first value of ``sandbox.<key>`` in ``layers``, or None when no layer sets it."""
    for layer in layers:
        sandbox = layer.get("sandbox")
        if isinstance(sandbox, dict) and key in sandbox:
            return sandbox[key]
    return None


def _excluded_patterns(layers: list[dict[str, object]]) -> list[str]:
    """Every `sandbox.excludedCommands` entry: Claude Code merges the lists of all layers."""
    found: list[str] = []
    for layer in layers:
        sandbox = layer.get("sandbox")
        entries = sandbox.get("excludedCommands") if isinstance(sandbox, dict) else None
        if isinstance(entries, list):
            found += [e for e in entries if isinstance(e, str)]
    return found


def _excluded_match(pattern: str, command: str) -> bool:
    """Whether the `excludedCommands` entry ``pattern`` names ``command``."""
    import fnmatch

    pattern = pattern.strip()
    if pattern.endswith(":*"):
        prefix = pattern[:-2]
        return command == prefix or command.startswith(prefix + " ")
    if "*" in pattern:
        return fnmatch.fnmatchcase(command, pattern) or (pattern.endswith(" *") and command == pattern[:-2])
    return command == pattern or command.startswith(pattern + " ")


def _runs_excluded(segments: list[Segment], patterns: list[str]) -> bool:
    """Whether Claude Code would run this line outside the sandbox through `excludedCommands`.

    An exclusion applies only to a line every part of which is `cd …` or an
    excluded command, with no redirection; anything else runs sandboxed.
    """
    if not patterns:
        return False
    for seg in segments:
        if any(_REDIRECTION_RE.fullmatch(tok) for tok in seg.argv[1:]) or seg.wrapped or seg.env:
            return False
        if seg.argv[:1] == ["cd"]:
            continue
        text = " ".join(seg.argv)
        if not any(_excluded_match(p, text) for p in patterns):
            return False
    return True


def claude_sandboxed(
    command: str,
    tool_input: dict[str, object],
    project_dir: Path,
    home: Path,
    managed_dirs: tuple[Path, ...] | None = None,
) -> bool:
    """Whether Claude Code would run ``command`` inside its sandbox.

    The sandbox must be enabled in the settings; a `dangerouslyDisableSandbox`
    call runs outside it unless `sandbox.allowUnsandboxedCommands` is false;
    and a line `sandbox.excludedCommands` covers runs outside it too.
    """
    layers = claude_settings_layers(project_dir, home, managed_dirs)
    if _sandbox_setting(layers, "enabled") is not True:
        return False
    if tool_input.get("dangerouslyDisableSandbox") is True and (
        _sandbox_setting(layers, "allowUnsandboxedCommands") is not False
    ):
        return False
    return not _runs_excluded(split_segments(command), _excluded_patterns(layers))


def _approved_git_policy(root: Path, home: Path) -> bool:
    """Whether `vetted-op-git` would act on the policy discovered from ``root``, with `[git]` values.

    The policy is found the way the dispatcher finds it (`policy_source.discover_optional`:
    the committed layer, then a protected personal layer) and must be, byte for byte,
    the checkout's own approved copy in `~/.config/apache-magpie/vetted-ops/`, as the
    write entry points require (`policy_source.is_approved`): an unapproved policy makes every
    vetted operation refuse, so naming one would send the agent to a command that
    fails too. It must also give git operations values: a `[git]` table, or the
    operator's own `operator-git.toml` table for its upstream. Anything missing,
    unreadable or tampered with counts as no: this guard only advises.
    """
    ps = policy_source
    if ps is None:
        return False
    try:
        found = ps.discover_optional(root, personal_layers(root))
    except ps.ConfigError, ps.TamperedPath, OSError:
        return False
    if found is None:
        return False
    data = found[1]
    approved = ps.approved_dir(home)
    checkout = ps.checkout_root(root, main_worktree=main_worktree)
    if not ps.is_approved(data, approved, checkout):
        return False
    try:
        raw = ps.parse_toml(data, "the vetted-ops policy")
        if isinstance(raw.get("git"), dict):
            return True
        upstream = ps.upstream_of(raw)
        table = ps.read_regular_file(approved / ps.OPERATOR_GIT_FILE)
        if table is None:
            return False
        return isinstance(ps.parse_toml(table, ps.OPERATOR_GIT_FILE).get(upstream), dict)
    except ps.ConfigError, ps.TamperedPath, OSError:
        return False


def _checkout_target(argv: list[str], idx: int, cwd: str | None) -> str | None:
    """`create` or `switch` for a `git checkout` that moves HEAD, None for a file restore."""
    rest = argv[idx + 1 :]
    if "--" in rest or any(t in _CHECKOUT_RESTORE or t.startswith("--pathspec-from-file") for t in rest):
        return None
    if any(t in _CHECKOUT_CREATE for t in rest):
        return "create"
    positionals: list[str] = []
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok in _CHECKOUT_VALUE_OPTIONS:
            i += 2
            continue
        if not tok.startswith("-") or tok == "-":
            positionals.append(tok)
        i += 1
    if "--detach" in rest and len(positionals) <= 1:
        return "switch"
    if len(positionals) != 1:
        return None  # nothing to switch to, or `<tree-ish> <path>…`: a file restore
    target = positionals[0]
    if target == "-":
        return "switch"
    # One word is a branch or commit when git resolves it as one, else a path.
    start = str(_git_start_dir(argv, idx, cwd))
    if _run(["git", "rev-parse", "--verify", "--quiet", f"{target}^{{commit}}"], cwd=start):
        return "switch"
    return None


def _vetted_git_op(seg: Segment, cwd: str | None) -> tuple[str, str] | None:
    """The plain command ``seg`` runs and the vetted operation to use instead, or None."""
    idx = git_subcommand_index(seg.argv)
    if idx is None:
        return None
    sub = seg.argv[idx]
    rest = seg.argv[idx + 1 :]
    if any(t in _GIT_HELP for t in rest):
        return None
    if sub in _GIT_IN_PROGRESS and any(t in _GIT_IN_PROGRESS[sub] for t in rest):
        return None
    if sub == "rebase":
        return (
            "git rebase",
            (
                "`git-rebase <worktree> <onto> <expected>` (`onto` a full SHA on upstream's `pr_base`, "
                "`expected` the branch's current full SHA; finish a conflicting one with `git-cherry-pick`)"
            ),
        )
    if sub == "merge":
        return (
            "git merge",
            (
                "`git-merge-upstream <worktree> <onto> <expected> <pr>` to merge upstream's `pr_base` "
                "into a topic branch (`pr` a pull request number, or `none` for your own branch)"
            ),
        )
    if sub == "pull":
        return (
            "git pull",
            (
                "`git-fetch <checkout> <branch>` and then `git-rebase <worktree> <onto> <expected>` for a topic "
                "branch, or `git-worktree-sync <worktree> <commit>` to move a clean worktree to the fetched commit"
            ),
        )
    if sub == "switch":
        if any(t in _SWITCH_CREATE for t in rest):
            return (
                "git switch -c",
                "`git-switch-create <worktree> <branch>` (the new branch starts at upstream's `pr_base`)",
            )
        if not [t for t in rest if not t.startswith("-") or t == "-"]:
            return None  # `git switch` alone switches nothing
        return "git switch", "`git-switch <worktree> <branch>`"
    if sub == "checkout":
        kind = _checkout_target(seg.argv, idx, cwd)
        if kind == "create":
            return (
                "git checkout -b",
                "`git-switch-create <worktree> <branch>` (the new branch starts at upstream's `pr_base`)",
            )
        if kind == "switch":
            return "git checkout <branch>", "`git-switch <worktree> <branch>`"
    return None


def vetted_git_ask(
    command: str,
    cwd: str | None,
    tool_input: dict[str, object],
    *,
    home: str | None = None,
    project_dir: str | None = None,
    managed_dirs: tuple[Path, ...] | None = None,
) -> str | None:
    """A reason to confirm a plain branch-moving `git` command Claude Code would run sandboxed, or None.

    It asks only when the line runs inside the sandbox and the project's
    vetted-ops policy is approved and configures git operations, so the
    vetted operation it names is one that can run here.
    """
    segments = split_segments(command)
    found: list[tuple[Segment, str, str]] = []
    for seg in segments:
        if not seg.argv or guarded_head(seg.argv) != "git":
            continue
        op = _vetted_git_op(seg, cwd)
        if op is not None and not seg.override(VETTED_GIT_OVERRIDE):
            found.append((seg, *op))
    if not found:
        return None
    root_home = Path(home or os.path.expanduser("~"))
    base = Path(cwd) if cwd else Path.cwd()
    session = Path(project_dir or os.environ.get("CLAUDE_PROJECT_DIR") or _find_repo_root(base) or base)
    if not claude_sandboxed(command, tool_input, session, root_home, managed_dirs):
        return None
    for seg, plain, vetted in found:
        idx = git_subcommand_index(seg.argv)
        start = _git_start_dir(seg.argv, idx, cwd) if idx is not None else base
        root = _find_repo_root(start)
        if root is None or not _approved_git_policy(root, root_home):
            continue
        return (
            f"agent-guard[vetted-git-redirect]: `{plain}` would run inside the sandbox, which keeps the "
            "harness files read-only (`.claude/` settings, hooks and skills, the other harnesses' skill "
            "directories, `.mcp.json`, plugin manifests, the vetted-ops policy and its `harness_paths`). "
            "If the new commit changes one of them, git fails half-way and leaves the working tree out of "
            "step with HEAD and the index. Use the vetted operation instead, which runs outside the sandbox: "
            f"`{VETTED_GIT_LAUNCH} …` with {vetted}; `vetted-op-git list-ops` lists them all. "
            "Confirm the plain command only if no harness file differs between the two commits. "
            f"Override: {VETTED_GIT_OVERRIDE}=1."
        )
    return None


def _emit_deny(reason: str) -> None:
    _emit_decision("deny", reason)


def _emit_decision(decision: str, reason: str) -> None:
    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        },
        sys.stdout,
    )
    sys.stdout.write("\n")


def _bash_event(event: object) -> tuple[str, str | None, dict[str, Any]] | None:
    """The command, cwd and tool input of a Claude-shaped ``Bash`` event, or None."""
    if not isinstance(event, dict) or event.get("tool_name") != "Bash":
        return None
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    cwd = event.get("cwd")
    return str(tool_input.get("command", "")), cwd if isinstance(cwd, str) else None, tool_input


def _claude_event(event: object) -> int:
    """Handle one parsed Claude Code ``PreToolUse`` event."""
    parsed = _bash_event(event)
    if parsed is None:
        return ALLOW_EXIT
    command, cwd, tool_input = parsed
    transcript = event.get("transcript_path") if isinstance(event, dict) else None
    verdict = evaluate(
        command, cwd, can_ask=True, transcript_path=transcript if isinstance(transcript, str) else None
    )
    if verdict is None:
        # Claude Code's own settings say whether the line runs sandboxed.
        try:
            ask = vetted_git_ask(command, cwd, tool_input)
        except Exception:
            ask = None  # an advisory check: never break the shell
        if ask:
            verdict = Verdict("ask", ask)
    if verdict:
        _emit_decision(verdict.decision, verdict.reason)
    return ALLOW_EXIT


def main() -> int:
    """Claude Code ``PreToolUse`` entry point."""
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError, ValueError:
        return ALLOW_EXIT
    return _claude_event(event)
