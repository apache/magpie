#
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
"""Exercise generated read/write prefixes with Codex's own rule evaluator."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from vetted_ops.codex import main, render_rules


def test_rules_keep_stable_path_and_allow_only_reads_and_labels(tmp_path: Path) -> None:
    target = tmp_path / "versioned-install"
    target.mkdir()
    stable = tmp_path / "stable path"
    stable.symlink_to(target, target_is_directory=True)
    text = render_rules(stable)
    assert str(target) not in text
    assert text.count('decision = "allow"') == 2
    assert '"vetted-op-read"], decision = "allow"' in text
    # The label dispatcher refuses every guarded label and every other operation.
    assert '"vetted-op-label"], decision = "allow"' in text
    assert '"vetted-op"], decision = "prompt"' in text
    assert '"vetted-op-cloud"], decision = "prompt"' in text
    # Adding grants re-approves the policy: always behind a prompt.
    assert '"vetted-op-grant"], decision = "prompt"' in text
    assert '"vetted-op-tracker-batch-unprompted"], decision = "prompt"' in text
    assert '"vetted-op-tracker-batch"], decision = "prompt"' in text
    assert '"vetted-op-git"], decision = "prompt"' in text
    assert str(stable / "launcher" / "vetted-op") in text
    # The direct uv spellings bypass the protected cache: never ruled.
    assert '"uv"' not in text and '"uvx"' not in text


def test_relative_path_refused() -> None:
    with pytest.raises(ValueError, match="absolute"):
        render_rules(Path("repo/tools/vetted-ops"))


def test_cli_prints_without_installing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    absent = tmp_path / "not-created"
    assert main(["--tool-root", str(absent)]) == 0
    assert str(absent) in capsys.readouterr().out
    assert not absent.exists()


def test_cli_refuses_abbreviated_options(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--tool", str(tmp_path)])
    assert exc.value.code == 2


@pytest.mark.skipif(shutil.which("codex") is None, reason="native Codex evaluator unavailable")
@pytest.mark.parametrize(
    "entry,decision",
    [
        ("vetted-op-read", "allow"),
        ("vetted-op", "prompt"),
        ("vetted-op-tracker", "prompt"),
        ("vetted-op-cloud", "prompt"),
        ("python", None),
    ],
)
def test_native_classification(tmp_path: Path, entry: str, decision: str | None) -> None:
    base = tmp_path / "installed tool"
    rules = tmp_path / "vetted.rules"
    rules.write_text(render_rules(base))
    command = [str(base / "launcher" / "vetted-op"), entry, "--caller", "test", "viewer"]
    proc = subprocess.run(
        ["codex", "execpolicy", "check", "--rules", str(rules), "--", *command],
        text=True,
        capture_output=True,
        check=True,
    )
    assert json.loads(proc.stdout).get("decision") == decision


@pytest.mark.skipif(shutil.which("codex") is None, reason="native Codex evaluator unavailable")
@pytest.mark.parametrize(
    "command",
    [
        ["uv", "run", "--project", "BASE", "vetted-op-read"],
        ["uvx", "--from", "BASE", "vetted-op-read"],
        ["BASE/other/launcher/vetted-op", "vetted-op-read"],
        ["sh", "BASE/launcher/vetted-op", "vetted-op-read"],
        ["BASE/launcher/vetted-op", "vetted-op-checks"],
    ],
)
def test_extra_launcher_flags_and_other_paths_are_not_allowed(tmp_path: Path, command: list[str]) -> None:
    rules = tmp_path / "vetted.rules"
    rules.write_text(render_rules(tmp_path))
    command = [word.replace("BASE", str(tmp_path)) for word in command]
    proc = subprocess.run(
        ["codex", "execpolicy", "check", "--rules", str(rules), "--", *command],
        text=True,
        capture_output=True,
        check=True,
    )
    assert json.loads(proc.stdout).get("decision") is None
