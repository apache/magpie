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

"""Standalone harness detection and project registration."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from setup_preflight import harness

CANONICAL = Path(".agents/skills/magpie-setup")
SOURCE = Path("plugins/magpie-setup/skills/setup")
DETECTOR = CANONICAL.with_name("magpie-setup-detect-harness")
_VERSIONED_CLAUDE = "claude-code_2-1-354_agent"


def _session(name: str, **env: str):
    return env, {"harness": name, "source": "session"}


def _hint(name: str, **env: str):
    return env, {"harness": name, "source": "hint"}


def _unknown(source: str = "absent", **env: str):
    return env, {"harness": "unknown", "source": source}


def _conflict(*names: str, **env: str):
    return env, {"harness": "unknown", "source": "ambiguous", "candidates": list(names)}


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        # Session markers and weaker signals from the same tools.
        _session("codex", CODEX_THREAD_ID="abc"),
        _session("codex", CODEX_SESSION_ID="abc"),
        _session("codex", CODEX_SESSION_ID="abc", CODEX_THREAD_ID="xyz"),
        _hint("codex", CODEX_SANDBOX="seatbelt", CLAUDECODE="1"),
        _session("codex", AI_AGENT="pi", PI_CODING_AGENT="true", CODEX_THREAD_ID="t"),
        _session("codex", OMPCODE="1", CLAUDECODE="1", CODEX_THREAD_ID="t"),
        _session("codex", FREEHAND_SESSION="/tmp/session", CODEX_THREAD_ID="t"),
        _session("copilot", COPILOT_CLI="1"),
        _hint("copilot", COPILOT_AGENT_SESSION_ID="s"),
        _unknown("unsupported", AI_AGENT="github_copilot_app_agent", COPILOT_CLI="1"),
        _session("antigravity", ANTIGRAVITY_CONVERSATION_ID="abc"),
        _hint("antigravity", ANTIGRAVITY_AGENT="1", ANTIGRAVITY_TRAJECTORY_ID="abc"),
        _session("gemini", GEMINI_SESSION_ID="s"),
        _session("gemini", GEMINI_CLI="1", GEMINI_CLI_IN_SHELL="1"),
        _hint("gemini", GEMINI_CLI="1"),
        _session("opencode", OPENCODE="1", AGENT="1", AI_AGENT="outer", OPENCODE_SESSION_ID="s"),
        _session("opencode", OPENCODE="1", CLAUDECODE="1", OPENCODE_SESSION_ID="s"),
        _session("opencode", OPENCODE="1", OPENCODE_SESSION_ID="s", AI_AGENT=_VERSIONED_CLAUDE),
        _hint("cursor", CURSOR_EXTENSION_HOST_ROLE="agent-exec"),
        _hint("cursor", CURSOR_AGENT="1", CURSOR_TRACE_ID="abc"),
        _session("grok", GROK_SESSION_ID="abc", CURSOR_AGENT="1"),
        _session("pi", PI_SESSION_ID="abc", AGENT_SESSION_ID="abc"),
        _session("goose", AGENT="goose", GOOSE_TERMINAL="1", CLAUDECODE="1"),
        # Claude markers can be inherited by another harness.
        _session("claude", AI_AGENT="claude-code", CLAUDECODE="1"),
        _session("claude", CLAUDE_CODE_SESSION_ID="s", CLAUDECODE="1", KIRO_SESSION_ID="parent"),
        _conflict("claude", "kiro", AI_AGENT=_VERSIONED_CLAUDE, CLAUDECODE="1", KIRO_SESSION_ID="k"),
        _conflict("claude", "codex", CLAUDE_CODE_SESSION_ID="s", CLAUDECODE="1", CODEX_THREAD_ID="t"),
        # Names, aliases and other hints without a confirmed session.
        *(_hint(name, AI_AGENT=name) for name in harness.SUPPORTED_HARNESSES),
        *(_hint(name, AI_AGENT=f"{name}_1-2-3_agent") for name in harness.SUPPORTED_HARNESSES),
        _hint("codex", AI_AGENT=" codex "),
        _hint("claude", AI_AGENT="Claude-Code", AGENT="claude"),
        _hint("claude", AI_AGENT=_VERSIONED_CLAUDE),
        _hint("claude", AI_AGENT=_VERSIONED_CLAUDE, CLAUDECODE="1", AGENT_SESSION_ID="s"),
        _hint("goose", CLAUDE_CODE_SESSION_ID="c", CLAUDECODE="1", AGENT_SESSION_ID="s"),
        _hint("copilot-vscode", AI_AGENT="github_copilot_vscode_agent", COPILOT_AGENT="1"),
        _hint("copilot-cloud", AI_AGENT="github_copilot_cloud_agent", COPILOT_CLI="1"),
        _hint("copilot", AI_AGENT="github-copilot"),
        _hint("copilot", AI_AGENT="github-copilot-cli"),
        _hint("copilot", AI_AGENT="copilot-cli"),
        _hint("freehand", FREEHAND_SESSION="custom-session"),
        _hint("goose", AGENT="goose", CLAUDECODE="1"),
        _hint("goose", GOOSE_TERMINAL="1"),
        _hint("junie", JUNIE_SESSION_ID="resume-option", AI_AGENT="junie-cli", CLAUDECODE="1"),
        _hint("kiro", AI_AGENT=" ", AGENT="kiro-cli"),
        _hint("kiro", KIRO_SESSION_ID="parent"),
        _hint("opencode", AGENT="1", AI_AGENT="opencode"),
        _hint("pi", PI_CODING_AGENT="true", CLAUDECODE="1"),
        # Inactive, incomplete or unrelated markers.
        _unknown(),
        _unknown(CLAUDECODE="1"),
        _unknown(CLAUDE_CODE_SESSION_ID="compat"),
        _unknown(CODEX_THREAD_ID=" ", GROK_SESSION_ID=""),
        _unknown(CODEX_HOME="/installed", CODEX_COMPANION_SESSION_ID="x", MODEL="claude"),
        _unknown(CODEX_SANDBOX="0", COPILOT_CLI="true", PI_CODING_AGENT="false"),
        _unknown(ANTIGRAVITY_AGENT="1"),
        _unknown(ANTIGRAVITY_TRAJECTORY_ID="abc"),
        _unknown(FREEHAND_HOME="/home/test"),
        *(_unknown(FREEHAND_SESSION=flag) for flag in ("1", "off", " ")),
        _unknown(JUNIE_SESSION_ID="resume-option"),
        _unknown(OPENCODE_SESSION_ID="stale"),
        _unknown(AGENT="1"),
        _unknown(CURSOR_TRACE_ID="terminal"),
        _unknown(CURSOR_AGENT="0", CURSOR_EXTENSION_HOST_ROLE="terminal"),
        _unknown(GOOSE_PROVIDER="example"),
        # Unsupported names and malformed version suffixes.
        _unknown("unsupported", AGENT="CLI-Unknown", CLAUDECODE="1"),
        _unknown("unsupported", AI_AGENT="unsupported", AGENT_SESSION_ID="generic"),
        _unknown("unsupported", AI_AGENT="codex-extra"),
        _unknown("unsupported", AI_AGENT="pine_1-2-3_agent"),
        _unknown("unsupported", AI_AGENT="claude-code_junk", CLAUDECODE="1"),
        _unknown("unsupported", AI_AGENT="claude-code_2-1-354_agent_extra"),
        _unknown("unsupported", AI_AGENT="\N{KELVIN SIGN}iro", CLAUDECODE="1"),
        _unknown("unsupported", AGENT="\N{KELVIN SIGN}iro", CLAUDECODE="1"),
        _unknown("unsupported", AI_AGENT="pi_" + "1" * 52 + "-2-3_agent"),  # 65 characters
        _unknown("unsupported", AGENT="pi_1-2-3_agent"),
        # Competing sessions or hints.
        _conflict("codex", "opencode", OPENCODE="1", OPENCODE_SESSION_ID="s", CODEX_THREAD_ID="t"),
        _conflict("codex", "copilot", CODEX_THREAD_ID="abc", COPILOT_CLI="1", CLAUDECODE="1"),
        _conflict("codex", "goose", GOOSE_TERMINAL="1", AGENT="goose", CODEX_THREAD_ID="t"),
        _unknown("unsupported", GOOSE_TERMINAL="1", AGENT="not-goose"),
        _conflict("codex", "pi", AI_AGENT="pi", AGENT="codex"),
        _conflict("codex", "pi", AI_AGENT="codex", PI_CODING_AGENT="true"),
        _conflict("codex", "freehand", AI_AGENT="codex", FREEHAND_SESSION="/tmp/session"),
        _unknown("unsupported", AGENT="unrecognized", AI_AGENT="codex"),
        # Oh My Pi can also set Pi and Claude markers.
        _unknown("unsupported", OMPCODE="1", PI_SESSION_ID="s", CODEX_THREAD_ID="t"),
        _unknown("unsupported", OMPCODE="1", CLAUDECODE="1", AI_AGENT=_VERSIONED_CLAUDE),
        _unknown("unsupported", OMPCODE="1", CLAUDECODE="1", PI_SESSION_ID="s"),
    ],
    ids=lambda data: data.get("source") or "+".join(f"{k}={v!r}" for k, v in data.items()) or "empty",
)
def test_detection(env: dict[str, str], expected: dict[str, object]) -> None:
    assert harness.session_detection(env).report() == expected
    assert harness.detect_harness(env, require_session=True) == (
        expected["harness"] if expected["source"] == "session" else None
    )
    assert harness.validate_result(0, json.dumps(expected).encode()) == expected


_INVALID = {"harness": "unknown", "source": "invalid"}


@pytest.mark.parametrize(
    "output",
    [
        b"invalid",
        b'{"harness":"codex"}',
        b'{"harness":"pi","harness":"codex","source":"session"}',
        b'{"harness":"codex","source":"session","thread_id":"private"}',
        b'{"harness":"private","source":"session"}',
        b'{"harness":["codex"],"source":"hint"}',
        b'{"harness":"unknown","source":"session"}',
        b'{"harness":"codex","source":"hint","candidates":["codex","pi"]}',
        b'{"harness":"unknown","source":"ambiguous"}',
        b'{"harness":"unknown","source":"ambiguous","candidates":["pi"]}',
        b'{"harness":"unknown","source":"ambiguous","candidates":["pi","codex"]}',
        b'{"harness":"unknown","source":"ambiguous","candidates":["pi","pi"]}',
        b'{"harness":"unknown","source":"ambiguous","candidates":["codex","private"]}',
    ],
)
def test_reject_invalid_report(output: bytes) -> None:
    assert harness.validate_result(0, output) == _INVALID


@pytest.fixture
def cli(tmp_path: Path):
    """The marketplace copy must work alone, outside a checkout or configured home."""
    script = tmp_path / "harness.py"
    script.write_bytes(Path(harness.__file__).read_bytes())
    project = tmp_path / "first-run"
    project.mkdir()

    def run(*args: str, env: dict[str, str] | None = None, stdin: str = "") -> dict[str, object]:
        result = subprocess.run(
            [sys.executable, "-I", script, *args],
            cwd=project,
            env={"HOME": str(project), **(env or {})},
            input=stdin,
            capture_output=True,
            text=True,
            check=True,
        )
        assert result.stderr == ""
        return json.loads(result.stdout)

    yield run
    assert not any(project.iterdir())


def test_standalone_command(cli) -> None:
    session = {"AI_AGENT": _VERSIONED_CLAUDE, "CLAUDECODE": "1"}
    hint = {"FREEHAND_SESSION": "/tmp/session"}
    claude = {"harness": "claude", "source": "session"}
    assert cli(env=session) == claude
    assert cli("--require-session", env=session) == claude
    assert cli(env=hint) == {"harness": "freehand", "source": "hint"}
    assert cli("--require-session", env=hint) == {"harness": "unknown", "source": "hint"}
    conflict = {"harness": "unknown", "source": "ambiguous", "candidates": ["codex", "pi"]}
    assert cli(env={"PI_SESSION_ID": "p", "CODEX_THREAD_ID": "c"}) == conflict


def test_validate_result_command(cli) -> None:
    report = '{"harness":"freehand","source":"hint"}'
    assert cli("--validate-result", "0", stdin=report) == json.loads(report)
    assert cli("--validate-result", "1", stdin=report) == _INVALID
    assert cli("--validate-result", "0", stdin=f"{report}\n{report}") == _INVALID
    assert cli("--validate-result", "0", stdin=report + " " * 16384) == _INVALID


_UNIVERSAL = {"universal": ".agents/skills"}
_WITH_GITHUB = {**_UNIVERSAL, "github": ".github/skills"}


@pytest.mark.parametrize(
    ("active", "recognized", "targets", "valid"),
    [
        ("codex", ["claude", "codex"], None, True),
        ("codex", ["claude", "codex"], {}, True),
        ("unknown", ["claude", "codex"], _WITH_GITHUB, True),
        ("codex", None, {}, False),
        ("unknown", [], {}, False),
        ("codex", ["codex"], {"github": ".github/skills"}, False),
        ("codex", ["pi"], {}, False),
        ("codex", ["codex", "private"], {}, False),
        ("codex", ["codex"], ["universal"], False),
        ("codex", ["codex"], {**_UNIVERSAL, "codex": None}, False),
        ("codex", ["codex"], {**_UNIVERSAL, "github": ".claude/skills"}, False),
    ],
)
def test_validate_project_report(active, recognized, targets, valid) -> None:
    report = {
        "harness": active,
        "source": "absent" if active == "unknown" else "session",
        "registered_targets": targets,
    }
    if recognized is not None:
        report["recognized_harnesses"] = recognized
    expected = report if valid else _INVALID
    assert harness.validate_result(0, json.dumps(report).encode(), project=True) == expected


def test_project_report_keeps_source_and_validates_candidates(cli) -> None:
    env, conflict = _conflict("codex", "pi", AI_AGENT="codex", AGENT="pi")
    report = cli("--project-root", ".", env=env)
    assert report == {
        **conflict,
        "recognized_harnesses": list(harness.SUPPORTED_HARNESSES),
        "registered_targets": {},
    }
    assert cli("--validate-result", "0", "--project-root", ".", stdin=json.dumps(report)) == report
    assert cli("--validate-result", "0", stdin=json.dumps(report)) == _INVALID
    report["recognized_harnesses"] = ["codex"]
    assert cli("--validate-result", "0", "--project-root", ".", stdin=json.dumps(report)) == _INVALID
    masked = cli("--project-root", ".", "--require-session", env={"AI_AGENT": "codex"})
    assert masked["harness"] == "unknown" and masked["source"] == "hint"


def bootstrap(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text("---\nname: setup\nfamily: setup\n---\n", encoding="utf-8")


def link(path: Path, destination: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(destination, target_is_directory=True)


def relay(project: Path, agent: str, entry: Path = CANONICAL) -> None:
    link(project / f".{agent}/skills" / entry.name, Path("../..") / entry)


def test_adopter_bootstrap_and_only_wired_relays(project: Path) -> None:
    bootstrap(project / CANONICAL)
    assert harness.registered_targets(project) == _UNIVERSAL
    for agent in ("windsurf", "claude", "github"):
        relay(project, agent)
    (project / ".kiro/skills").mkdir(parents=True)
    bootstrap(project / ".grok/skills/unrelated")
    assert harness.registered_targets(project) == {
        **_WITH_GITHUB,
        "claude-code": ".claude/skills",
        "windsurf": ".windsurf/skills",
    }


@pytest.mark.parametrize("has_bootstrap", [False, True])
def test_new_worktree_target_can_relay_the_detector_without_a_setup_relay(
    tmp_path: Path, has_bootstrap: bool
) -> None:
    project = tmp_path / "worktree"
    if has_bootstrap:
        bootstrap(project / CANONICAL)
    else:
        relay(project, "github")
    relay(project, "kiro", DETECTOR)
    expected = _UNIVERSAL if has_bootstrap else {}
    assert harness.registered_targets(project) == expected
    link(project / DETECTOR, Path("../../.apache-magpie/skills/setup-detect-harness"))
    snapshot = project / ".apache-magpie"
    link(snapshot, Path(".apache-magpie"))
    assert harness.registered_targets(project) == expected
    snapshot.unlink()
    # Registration records the relay, even if the shared checkout is offline.
    link(snapshot, tmp_path / "main/.apache-magpie")
    assert harness.registered_targets(project) == {**_UNIVERSAL, "kiro": ".kiro/skills"}


@pytest.mark.parametrize("snapshot", [False, True])
def test_detector_link_requires_a_live_source(project: Path, snapshot: bool) -> None:
    source = SOURCE.with_name("detect-harness")
    entry = Path(".apache-magpie/skills/setup-detect-harness") if snapshot else source
    link(project / DETECTOR, Path("../..") / entry)
    if snapshot:
        link(project / entry, Path("..") / source)
        source = Path(".apache-magpie") / source
    assert harness.registered_targets(project) == {}
    bootstrap(project / source)
    assert harness.registered_targets(project) == _UNIVERSAL


def test_detector_relay_to_an_arbitrary_location_does_not_register(project: Path) -> None:
    bootstrap(project / CANONICAL)
    relay(project, "kiro", DETECTOR)
    link(project / DETECTOR, Path("../../somewhere-else"))
    assert harness.registered_targets(project) == _UNIVERSAL


def test_framework_link_and_relays_require_live_canonical_setup(project: Path) -> None:
    link(project / CANONICAL, Path("../..") / SOURCE)
    for agent in ("grok", "kiro"):
        relay(project, agent)
    assert harness.registered_targets(project) == {}
    bootstrap(project / SOURCE)
    link(project / ".github/skills/magpie-setup", Path("../..") / SOURCE)
    assert harness.registered_targets(project) == {
        **_UNIVERSAL,
        "grok": ".grok/skills",
        "kiro": ".kiro/skills",
    }


def test_empty_project_and_unrelated_skills_are_not_registrations(project: Path) -> None:
    assert harness.registered_targets(project) == {}
    (project / CANONICAL).mkdir(parents=True)
    bootstrap(project / ".agents/skills/magpie-examples")
    bootstrap(project / ".claude/skills/magpie-setup")
    assert harness.registered_targets(project) == {}


@pytest.mark.parametrize("entry", [".agents", ".agents/skills", str(CANONICAL), "plugins", str(SOURCE)])
def test_setup_outside_project_does_not_register(tmp_path: Path, entry: str) -> None:
    root = tmp_path / "repo"
    outside = tmp_path / "other-project"
    bootstrap(outside / CANONICAL)
    bootstrap(outside / SOURCE)
    if entry.startswith("plugins"):
        link(root / CANONICAL, Path("../..") / SOURCE)
    link(root / entry, outside / entry)
    assert harness.registered_targets(root) == {}


def test_redirected_skill_file_and_redirected_relay_directory(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    outside = tmp_path / "elsewhere"
    bootstrap(outside)
    entry = root / CANONICAL / "SKILL.md"
    entry.parent.mkdir(parents=True)
    entry.symlink_to(outside / "SKILL.md")
    assert harness.registered_targets(root) == {}
    entry.unlink()
    bootstrap(root / CANONICAL)
    link(outside / "skills/magpie-setup", Path("../..") / CANONICAL)
    link(root / ".github", outside)
    assert harness.registered_targets(root) == _UNIVERSAL


@pytest.mark.parametrize(
    ("state", "env", "active", "source", "targets"),
    [
        ("registered", {}, "unknown", "absent", _WITH_GITHUB),
        ("registered", {"CODEX_THREAD_ID": "private"}, "codex", "session", _WITH_GITHUB),
        ("empty", {"AI_AGENT": "kiro-cli"}, "kiro", "hint", {}),
        ("file", {}, "unknown", "absent", None),
        ("absent", {"GROK_SESSION_ID": "private"}, "grok", "session", None),
    ],
)
def test_project_report(
    cli,
    tmp_path: Path,
    state: str,
    env: dict[str, str],
    active: str,
    source: str,
    targets: dict[str, str] | None,
) -> None:
    root = tmp_path / "project root"
    if state == "registered":
        bootstrap(root / CANONICAL)
        relay(root, "github")
    elif state == "empty":
        root.mkdir()
    elif state == "file":
        root.touch()
    assert cli("--project-root", str(root), env=env) == {
        "harness": active,
        "source": source,
        "registered_targets": targets,
        "recognized_harnesses": sorted(harness.SUPPORTED_HARNESSES),
    }
    assert root.exists() == (state != "absent")
