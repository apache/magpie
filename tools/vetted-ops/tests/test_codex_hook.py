# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
import importlib.util
import io
import json
import os
import shlex
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from vetted_ops.codex import render_hook, render_rules

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "codex-expand-stable-path.py"
_spec = importlib.util.spec_from_file_location("codex_expand_stable_path", HOOK)
assert _spec and _spec.loader
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)

ABS = "/home/alice/.claude/magpie/vetted-ops"
LAUNCHER = "~/.claude/magpie/vetted-ops/launcher/vetted-op"
ABS_LAUNCHER = f"{ABS}/launcher/vetted-op"


@pytest.mark.parametrize(
    "command,expected",
    [
        (
            f"{LAUNCHER} vetted-op-read pr-view --caller x 1",
            f"{ABS_LAUNCHER} vetted-op-read pr-view --caller x 1",
        ),
        (
            f"{LAUNCHER} vetted-op-read q --title 'a b' --body \"c d\"",
            f"{ABS_LAUNCHER} vetted-op-read q --title 'a b' --body \"c d\"",
        ),
        (
            f"  {LAUNCHER} vetted-op-read  ",
            f"{ABS_LAUNCHER} vetted-op-read",
        ),
    ],
)
def test_rewrites_a_lone_read_call(command: str, expected: str) -> None:
    assert hook.rewrite(command, ABS) == expected


@pytest.mark.parametrize(
    "command",
    [
        # Cloud reads and write entry points must always prompt. Never emit an allow.
        f"{LAUNCHER} vetted-op-cloud --caller audit aws-iam-list-roles",
        f"{LAUNCHER} vetted-op x",
        f"{LAUNCHER} vetted-op-tracker status",
        f"{LAUNCHER} --caller x pr-comment 1",
        # The in-sandbox checks runner is not a read call.
        f"{LAUNCHER} vetted-op-checks x",
        # Anything beyond one plain read call.
        f"{LAUNCHER} vetted-op-read x; rm -rf ~",
        f"{LAUNCHER} vetted-op-read x && touch /outside",
        f"cd /repo && {LAUNCHER} vetted-op-read x",
        f"{LAUNCHER} vetted-op-read x | sh",
        f"{LAUNCHER} vetted-op-read x > out",
        f'{LAUNCHER} vetted-op-read "$(id)"',
        f"{LAUNCHER} vetted-op-read `id`",
        f"{LAUNCHER} vetted-op-read $HOME",
        f"{LAUNCHER} vetted-op-read ~/x",
        f"{LAUNCHER} vetted-op-read x\nrm -rf ~",
        f"cat > run.sh <<'EOF'\n{LAUNCHER} vetted-op-read x\nEOF",
        f"MAGPIE_VETTED_OPS_UV_CACHE=/tmp/c {LAUNCHER} vetted-op-read x",
        # Other spellings of the path or launcher.
        "'~/.claude/magpie/vetted-ops/launcher/vetted-op' vetted-op-read x",
        '"~/.claude/magpie/vetted-ops/launcher/vetted-op" vetted-op-read x',
        f'echo "{LAUNCHER} vetted-op-read x"',
        "\\~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read x",
        "~/.claude/magpie/vetted-ops-evil/launcher/vetted-op vetted-op-read x",
        "~/.claude/magpie/vetted-ops/../planted/launcher/vetted-op vetted-op-read x",
        "~/.claude/magpie/vetted-ops/launcher/vetted-opx vetted-op-read x",
        "~other/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read x",
        f"x{LAUNCHER} vetted-op-read x",
        f"sh {LAUNCHER} vetted-op-read x",
        f"{LAUNCHER} vetted-op-reader x",
        # The direct uv spellings bypass the protected cache: never rewritten.
        "uv run --project ~/.claude/magpie/vetted-ops vetted-op-read x",
        "uvx --from ~/.claude/magpie/vetted-ops vetted-op-read x",
    ],
)
def test_leaves_everything_else_alone(command: str) -> None:
    assert hook.rewrite(command, ABS) == command


def test_home_comes_from_passwd_not_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    pwd = pytest.importorskip("pwd")
    monkeypatch.setenv("HOME", "/tmp/planted")
    expected = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".claude/magpie/vetted-ops")
    assert hook.stable_path() == expected
    assert "/tmp/planted" not in hook.rewrite(f"{LAUNCHER} vetted-op-read x")


def test_a_home_with_spaces_is_quoted() -> None:
    rewritten = hook.rewrite(f"{LAUNCHER} vetted-op-read x", "/home/a b/v")
    assert shlex.split(rewritten)[0] == "/home/a b/v/launcher/vetted-op"


def _run_main(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], stdin: str) -> str:
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    assert hook.main([]) == 0
    return capsys.readouterr().out


def test_hook_output_carries_only_the_rewrite(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    command = f"{LAUNCHER} vetted-op-read x"
    event = {
        "tool_name": "Bash",
        "turn_id": "turn-1",
        "model": "gpt",
        "tool_input": {"command": command},
    }
    out = json.loads(_run_main(monkeypatch, capsys, json.dumps(event)))
    specific = out["hookSpecificOutput"]
    assert set(out) == {"hookSpecificOutput"}
    assert specific["hookEventName"] == "PreToolUse"
    assert specific["permissionDecision"] == "allow"
    assert specific["updatedInput"] == {"command": hook.rewrite(command)}


@pytest.mark.parametrize(
    "stdin",
    [
        json.dumps({"turn_id": "t", "model": "m", "tool_input": {"command": "ls ~/.claude"}}),
        # A Claude Code event (no turn_id/model): never emit, since Claude Code
        # would read the "allow" as a permission grant for the whole command.
        json.dumps(
            {
                "session_id": "s",
                "transcript_path": "/t",
                "permission_mode": "default",
                "tool_name": "Bash",
                "tool_input": {"command": f"{LAUNCHER} vetted-op-read x; rm -rf ~"},
            }
        ),
        json.dumps({"tool_input": {"command": ["uv", "run"]}}),
        json.dumps({"tool_name": "Bash"}),
        "not json",
    ],
)
def test_hook_is_silent_when_there_is_nothing_to_rewrite(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], stdin: str
) -> None:
    assert _run_main(monkeypatch, capsys, stdin) == ""


def test_rendered_stable_path_is_what_the_hook_writes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    root = tmp_path / "home" / ".claude/magpie/vetted-ops"
    command = tomllib.loads(render_hook(root))["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    argv = shlex.split(command)[2:]
    assert argv == ["--stable-path", str(root)]
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(
            json.dumps(
                {
                    "turn_id": "t",
                    "model": "m",
                    "tool_input": {"command": f"{LAUNCHER} vetted-op-read x"},
                }
            )
        ),
    )
    assert hook.main(argv) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["hookSpecificOutput"]["updatedInput"] == {
        "command": f"{shlex.quote(str(root / 'launcher' / 'vetted-op'))} vetted-op-read x"
    }


def test_render_hook_names_the_absolute_script(tmp_path: Path) -> None:
    text = render_hook(tmp_path / "stable path")
    command = tomllib.loads(text)["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert str(tmp_path / "stable path" / "hooks" / "codex-expand-stable-path.py") in command
    assert '"^Bash$"' in text
    assert "~" not in text.replace("# ", "")


def test_render_hook_refuses_a_relative_root() -> None:
    with pytest.raises(ValueError):
        render_hook(Path("relative"))


@pytest.mark.skipif(shutil.which("codex") is None, reason="native Codex evaluator unavailable")
def test_rewritten_read_matches_the_absolute_allow_rule(tmp_path: Path) -> None:
    base = tmp_path / ".claude/magpie/vetted-ops"
    rules = tmp_path / "vetted.rules"
    rules.write_text(render_rules(base))
    skill_command = f"{LAUNCHER} vetted-op-read --caller test viewer"

    def check(tokens: list[str]) -> str | None:
        proc = subprocess.run(
            ["codex", "execpolicy", "check", "--rules", str(rules), "--", *tokens],
            text=True,
            capture_output=True,
            check=True,
        )
        return json.loads(proc.stdout).get("decision")

    assert check(shlex.split(skill_command)) is None
    assert check(shlex.split(hook.rewrite(skill_command, str(base)))) == "allow"
