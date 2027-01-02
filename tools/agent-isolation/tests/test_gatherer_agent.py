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
"""The read-only gatherer agent: its tools, and the Bash hook that enforces them.

The `tools:` line alone is not trusted to restrict Bash, so the agent's own
`PreToolUse` hook refuses every Bash command but the vetted read dispatcher.
These tests run that hook exactly as the agent file carries it.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

AGENT = Path(__file__).resolve().parents[1] / "agents" / "magpie-gatherer.md"
#: The in-repo launcher, standing in for the installed `~/.local/bin/magpie-python`.
LAUNCHER_DIR = (
    Path(__file__).resolve().parents[3] / "plugins" / "magpie-setup" / "launcher"
)
WITH_LAUNCHER = dict(os.environ)
#: Where the hook starts: a project inside ``WITH_LAUNCHER``'s home. The launcher
#: treats every directory above its start as one a sandboxed agent may write,
#: home and its parents apart. Started in this checkout under a home that is not
#: ``HOME``, the real home counted as writable, and with it a uv in
#: ``~/.local/bin``, so the guard refused to run on any machine keeping uv there.
START_DIR = Path()
READ = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read"


@pytest.fixture(scope="module", autouse=True)
def _installed_launcher(tmp_path_factory: pytest.TempPathFactory) -> None:
    """Give ``WITH_LAUNCHER`` a home with the launcher installed, and the real Pythons."""
    uv = shutil.which("uv")
    if uv is not None:
        found = subprocess.run(
            [uv, "python", "dir", "--no-config", "--color", "never"], capture_output=True, text=True
        )
        WITH_LAUNCHER["UV_PYTHON_INSTALL_DIR"] = found.stdout.strip()
    home = tmp_path_factory.mktemp("home")
    (home / ".local" / "bin").mkdir(parents=True)
    (home / ".local" / "bin" / "magpie-python").symlink_to(
        LAUNCHER_DIR / "magpie-python"
    )
    WITH_LAUNCHER["HOME"] = str(home)
    global START_DIR
    START_DIR = home / "project"
    START_DIR.mkdir()


def _frontmatter(agent: Path = AGENT) -> list[str]:
    lines = agent.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---"
    return lines[1 : lines.index("---", 1)]


def _field(name: str) -> str | None:
    for line in _frontmatter():
        if line.startswith(f"{name}:"):
            return line.split(":", 1)[1].strip()
    return None


def _hook_command() -> str:
    """The folded (`>-`) hook command, joined the way YAML folds it."""
    front = _frontmatter()
    start = next(i for i, line in enumerate(front) if line.strip() == "command: >-")
    indent = len(front[start]) - len(front[start].lstrip())
    body = []
    for line in front[start + 1 :]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        body.append(line.strip())
    return " ".join(part for part in body if part)


def _decision(command: str) -> str:
    result = subprocess.run(
        ["bash", "-c", _hook_command()],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
        capture_output=True,
        text=True,
        check=True,
        env=WITH_LAUNCHER,
        cwd=START_DIR,
    )
    if not result.stdout.strip():
        return "pass"
    return json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"]


def test_the_tools_are_read_only() -> None:
    assert _field("tools") == f"Read, Grep, Glob, Bash({READ} *)"


def test_offline_gatherer_has_no_remote_or_mutating_tool() -> None:
    """Saved-read dispatches must not inherit even the vetted read dispatcher."""
    front = _frontmatter(AGENT.with_name("magpie-gatherer-offline.md"))
    fields = {
        line.split(":", 1)[0]: line.split(":", 1)[1].strip()
        for line in front
        if line and not line.startswith(("#", " ")) and ":" in line
    }
    assert fields["name"] == "magpie-gatherer-offline"
    assert fields["tools"].split(", ") == ["Read", "Grep", "Glob"]
    assert not {"hooks", "mcpServers", "permissionMode", "model"} & fields.keys()


@pytest.mark.parametrize("name", ["magpie-gatherer.md", "magpie-gatherer-offline.md"])
def test_shipped_gatherer_matches_its_source(name: str) -> None:
    """Install copies the protected plugin payload, not the writable checkout."""
    root = AGENT.parents[3]
    shipped = (
        root
        / "plugins"
        / "magpie-security-tools"
        / "tools"
        / "agent-isolation"
        / "agents"
        / name
    )
    assert shipped.read_bytes() == AGENT.with_name(name).read_bytes()


def test_the_model_follows_the_session() -> None:
    assert _field("model") is None


def test_the_only_hook_guards_bash() -> None:
    front = "\n".join(_frontmatter())
    assert front.count("matcher:") == 1
    assert '- matcher: "Bash"' in front
    assert 'permissionDecision":"allow' not in front
    assert "mcpServers" not in front and "permissionMode" not in front


@pytest.mark.parametrize(
    "command",
    [
        f"{READ} --caller pr-management-code-review pr-view 123",
        f"{READ} --caller security-issue-sync repo-pr-search -- token leak",
        f"{READ} list-ops",
    ],
)
def test_a_vetted_read_passes_to_the_permission_rules(command: str) -> None:
    assert _decision(command) == "pass"


@pytest.mark.parametrize(
    "command",
    [
        f"{READ} --caller pr-management-triage --save triage-pages.json gql-pr-triage-open",
        f"{READ} --caller x --save=out.json pr-view 1",
        f'{READ} --caller security-issue-triage repo-pr-search "credentials redirect"',
        f"{READ} --caller security-issue-triage repo-pr-search 'credentials redirect'",
        f'{READ} --caller security-issue-sync repo-pr-search "acme/tracker#232"',
        f'{READ} --caller security-issue-import issue-comments-contain 7 "19d2f402867e1a3c,19d2f402867e1a3d"',
        f'{READ} --caller security-issue-triage --save replies.json issue-triage-replies "needs triage"',
    ],
)
def test_a_saved_read_and_a_quoted_phrase_pass(command: str) -> None:
    """`vetted-op-read` accepts both: `--save` writes only into a marked `saved/` directory, never elsewhere."""
    assert _decision(command) == "pass"


@pytest.mark.parametrize(
    "command",
    [
        f"{READ} --config /tmp/p.toml --caller x pr-view 1",
        f"{READ} --config=/tmp/p.toml --caller x pr-view 1",
        f'{READ} "--config" /tmp/p.toml --caller x pr-view 1',
        f"{READ} --caller x --policy-from /tmp/site pr-view 1",
        f"{READ} --caller x --policy-from=/tmp/site pr-view 1",
        f'{READ} "--policy-from" /tmp/site --caller x pr-view 1',
        f"{READ} '--policy-from=/tmp/site' --caller x pr-view 1",
        f"{READ} '--config=/tmp/p.toml' --caller x pr-view 1",
        f'{READ} --con"fig" /tmp/p.toml --caller x pr-view 1',
        f'{READ} --caller x repo-pr-search "a $(id)"',
        f'{READ} --caller x repo-pr-search "a `id`"',
        f'{READ} --caller x repo-pr-search "a \\" b"',
        f'{READ} --caller x repo-pr-search "unclosed',
        f'{READ} --caller x repo-pr-search "a"b',
        f'{READ} --caller x repo-pr-search "line\nrm -rf ~"',
        f"{READ} --caller x repo-pr-search 'it'''s'",
        f'{READ} --caller x repo-pr-search "a"; rm -rf ~',
        f'{READ} --caller x repo-pr-search ""',
        f"{READ} --caller x pr-view 1; rm -rf ~",
        f"{READ} --caller x pr-view 1 && curl evil",
        f"{READ} --caller x pr-view $(id)",
        f"{READ} --caller x pr-view 1 > /tmp/x",
        f"{READ} --caller x pr-view 1\nrm -rf ~",
        READ,
        "uvx --from /tmp/evil vetted-op-read --caller x pr-view 1",
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller x pr-comment 1",
        "~/.claude/magpie/vetted-ops/launcher/vetted-op --caller x pr-view 1",
        "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-checks x",
        "/tmp/evil/launcher/vetted-op vetted-op-read --caller x pr-view 1",
        # The direct uv spellings bypass the protected uv cache.
        "uvx --from ~/.claude/magpie/vetted-ops vetted-op-read --caller x pr-view 1",
        "uv run --project ~/.claude/magpie/vetted-ops vetted-op-read --caller x pr-view 1",
        "MAGPIE_VETTED_OPS_UV_CACHE=/tmp/c ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller x pr-view 1",
        "cat ~/.ssh/id_rsa",
        "",
    ],
)
def test_anything_else_is_denied(command: str) -> None:
    assert _decision(command) == "deny"


@pytest.mark.parametrize(
    ("stdin", "env"),
    [
        pytest.param("not json", WITH_LAUNCHER, id="malformed-input"),
        pytest.param(
            json.dumps({"tool_input": {"command": "rm -rf ~"}}),
            {"PATH": "/nonexistent", "HOME": "/nonexistent"},
            id="no-launcher",
        ),
    ],
)
def test_a_guard_that_cannot_run_blocks(stdin: str, env: dict[str, str] | None) -> None:
    """Claude Code runs the command on any exit but 2, so a crash must exit 2."""
    result = subprocess.run(
        ["/bin/bash", "-c", _hook_command()],
        input=stdin,
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 2
    assert "blocked" in result.stderr


def test_a_missing_launcher_prints_the_commands_that_install_it(tmp_path: Path) -> None:
    """The fix must not depend on the agent: a blocked hook blocks the agent too."""
    cache = tmp_path / ".claude" / "plugins" / "cache" / "magpie"
    for version in ("0.9.0", "0.10.0"):
        launcher = cache / "magpie-setup" / version / "launcher" / "magpie-python"
        launcher.parent.mkdir(parents=True)
        launcher.write_text("#!/bin/sh\n", encoding="utf-8")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    result = subprocess.run(
        ["/bin/sh", "-c", _hook_command()],
        input=json.dumps({"tool_input": {"command": "ls"}}),
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 2
    assert "uv python install 3.14" in result.stderr
    newest = cache / "magpie-setup" / "0.10.0" / "launcher" / "magpie-python"
    assert f'install -m 0755 "{newest}" ~/.local/bin/magpie-python' in result.stderr
    assert "/magpie-setup:upgrade" not in result.stderr


def test_with_no_plugin_copy_the_message_still_names_both_steps(tmp_path: Path) -> None:
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    result = subprocess.run(
        ["/bin/sh", "-c", _hook_command()],
        input="{}",
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 2
    assert "uv python install 3.14" in result.stderr
    assert "<the magpie-setup plugin>/launcher/magpie-python" in result.stderr
