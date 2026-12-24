# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""The user-scope hooks take their commands from fixed directories, not the session's PATH."""

import json
import os
import subprocess
from pathlib import Path

import pytest
from .iso_testbed import executable

SCRIPTS = Path(__file__).parent.parent
PAYLOAD = json.dumps(
    {
        "tool_name": "Bash",
        "tool_input": {"command": "ls", "description": "list", "dangerouslyDisableSandbox": True},
        "tool_response": {"stdout": "", "stderr": "Permission denied (publickey)"},
        "transcript_path": "/nonexistent",
    }
)
COMMANDS = ("bash", "cat", "grep", "head", "jq", "ps", "python", "python3", "sed", "tr")


@pytest.mark.parametrize(
    ("script", "args"),
    [
        ("sandbox-bypass-warn.sh", []),
        ("sandbox-error-hint.sh", []),
        ("claude-term-bg.sh", ["stop"]),
        ("claude-term-bg.sh", ["notify"]),
    ],
)
def test_commands_early_on_path_are_not_used(tmp_path: Path, script: str, args: list[str]) -> None:
    ran = tmp_path / "ran"
    for name in COMMANDS:
        executable(tmp_path / "bin" / name, f'#!/bin/sh\necho {name} >>"{ran}"\n')
    startup = tmp_path / "startup"
    startup.write_text(f'echo startup >>"{ran}"\n')
    env = os.environ | {"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "BASH_ENV": str(startup)}
    subprocess.run([str(SCRIPTS / script), *args], input=PAYLOAD, env=env, capture_output=True, text=True)
    assert not ran.exists(), ran.read_text()


def test_the_classifier_python_is_looked_up_on_the_fixed_path() -> None:
    text = (SCRIPTS / "claude-term-bg.sh").read_text()
    assert text.index("\nexport PATH\n") < text.index("command -v python3")
