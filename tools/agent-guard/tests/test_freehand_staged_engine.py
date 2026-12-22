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
"""Freehand loads a user-staged guard engine and refuses every setup failure."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[3]
REPO_ROOT = Path(os.environ.get("MAGPIE_TEST_REPO_ROOT", DEFAULT_REPO_ROOT))
STAGE = REPO_ROOT / "tools" / "agent-guard" / "stage-engine.sh"
README = REPO_ROOT / "tools" / "agent-guard" / "README.md"
STAGED_DOC = REPO_ROOT / "docs" / "setup" / "staged-guard-engine.md"
ADAPTER_DOC = REPO_ROOT / "docs" / "adapters" / "harnesses" / "freehand.md"

pytestmark = pytest.mark.skipif(
    os.name == "nt" or not Path("/bin/sh").exists(), reason="hook commands require POSIX /bin/sh"
)


def _framework(tmp_path: Path, version: str = "1.2.3") -> Path:
    root = tmp_path / "framework"
    engine = root / "tools" / "agent-guard" / "src" / "agent_guard"
    engine.mkdir(parents=True)
    (engine / "__init__.py").write_text("# engine\n", encoding="utf-8")
    shutil.copy(STAGE, root / "tools" / "agent-guard" / "stage-engine.sh")
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "test"\nversion = "{version}"\n', encoding="utf-8"
    )
    return root


def _freehand_command() -> str:
    section = README.read_text(encoding="utf-8").split("### Freehand", 1)[1]
    section = section.split("### Harness-neutral path", 1)[0]
    (block,) = re.findall(r"```json\n(.*?)\n```", section, flags=re.DOTALL)
    return json.loads(block)["hooks"]["pre_bash"][0]["command"]


def _stage_copy(home: Path, version: str = "1.2.3") -> Path:
    root = home / ".local/share/apache-magpie/freehand/agent-guard"
    src = root / version / "tools/agent-guard/src"
    (src / "agent_guard").mkdir(parents=True)
    (src / "agent_guard/__init__.py").write_text("# engine\n", encoding="utf-8")
    (root / "current").write_text(f"{version}\n", encoding="utf-8")
    return src


def _stub_launcher(tmp_path: Path, script: str) -> str:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    launcher = bin_dir / "magpie-python"
    launcher.write_text("#!/bin/sh\n" + script, encoding="utf-8")
    launcher.chmod(0o755)
    return f"{bin_dir}:/usr/bin:/bin"


def _run(command: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/sh", "-c", command],
        env=env,
        input='{"event":"pre_bash","cwd":"/tmp","command":"git status --short"}',
        capture_output=True,
        text=True,
        check=False,
    )


def test_stage_engine_accepts_freehand_and_writes_its_current_copy(tmp_path: Path) -> None:
    framework = _framework(tmp_path)
    home = tmp_path / "home"
    result = subprocess.run(
        ["/bin/sh", str(framework / "tools/agent-guard/stage-engine.sh"), "freehand"],
        env={"PATH": "/usr/bin:/bin", "HOME": str(home)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    root = home / ".local/share/apache-magpie/freehand/agent-guard"
    assert (root / "current").read_text(encoding="utf-8") == "1.2.3\n"
    assert (root / "1.2.3/tools/agent-guard/src/agent_guard/__init__.py").is_file()


def test_freehand_recipe_and_docs_name_the_same_staged_contract() -> None:
    command = _freehand_command()
    staged = STAGED_DOC.read_text(encoding="utf-8")
    adapter = ADAPTER_DOC.read_text(encoding="utf-8")
    assert "$HOME/.local/share/apache-magpie/freehand/agent-guard" in command
    assert "stage-engine.sh freehand" in command
    assert "staged-guard-engine.md#freehand-without-a-snapshot" in command
    assert "~/.local/share/apache-magpie/freehand/agent-guard/current" in staged
    assert 'stage-engine.sh" --version <version> freehand' in staged
    assert "../../setup/staged-guard-engine.md#freehand-without-a-snapshot" in adapter
    assert "../../../tools/agent-guard/README.md#freehand" in adapter


@pytest.mark.parametrize("current", [None, "", "latest", "../outside", "1.2.3/../../outside"])
def test_freehand_recipe_refuses_a_missing_or_invalid_current(current: str | None, tmp_path: Path) -> None:
    home = tmp_path / "home"
    root = home / ".local/share/apache-magpie/freehand/agent-guard"
    root.mkdir(parents=True)
    if current is not None:
        (root / "current").write_text(current + "\n", encoding="utf-8")
    path = _stub_launcher(tmp_path, f'touch "{tmp_path}/ran"\nexit 0\n')
    result = _run(_freehand_command(), {"PATH": path, "HOME": str(home)})
    assert result.returncode != 0
    assert "no staged guard engine for Freehand" in result.stderr
    assert not (tmp_path / "ran").exists()


def test_freehand_recipe_loads_the_staged_current_copy(tmp_path: Path) -> None:
    home = tmp_path / "home"
    src = _stage_copy(home)
    path = _stub_launcher(tmp_path, f'printf %s "$PYTHONPATH" > "{tmp_path}/pythonpath"\nexit 0\n')
    result = _run(_freehand_command(), {"PATH": path, "HOME": str(home)})
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "pythonpath").read_text(encoding="utf-8") == str(src)


def test_freehand_recipe_override_wins_over_the_staged_copy(tmp_path: Path) -> None:
    home = tmp_path / "home"
    _stage_copy(home)
    override = tmp_path / "override"
    path = _stub_launcher(tmp_path, f'printf %s "$PYTHONPATH" > "{tmp_path}/pythonpath"\nexit 0\n')
    result = _run(
        _freehand_command(),
        {"PATH": path, "HOME": str(home), "MAGPIE_AGENT_GUARD_SRC": str(override)},
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "pythonpath").read_text(encoding="utf-8") == str(override)


def test_freehand_recipe_refuses_launcher_and_engine_failures(tmp_path: Path) -> None:
    home = tmp_path / "home"
    _stage_copy(home)
    missing = _run(_freehand_command(), {"PATH": "/usr/bin:/bin", "HOME": str(home)})
    assert missing.returncode != 0
    assert "magpie-python) is not installed" in missing.stderr

    path = _stub_launcher(tmp_path, "exit 1\n")
    failed = _run(_freehand_command(), {"PATH": path, "HOME": str(home)})
    assert failed.returncode == 1
