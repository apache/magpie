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
import os
import subprocess
from pathlib import Path

import pytest

from adversarial_review.config import ConfigError, ReviewConfig, parse, resolve
from adversarial_review.prompt import pinned_git_env

SRC = Path("adversarial-review.md")
ENV = pinned_git_env(os.environ)
FULL = """\
# Adversarial review

```yaml
adversarial_review:
  mode: on-pr-create        # on-pr-create | on-demand | off
  reviewers: [codex, copilot]
  timeout_minutes: 10
  models:                   # optional per-backend overrides
    copilot: gpt-5
```
"""


def test_full_example_from_the_spec():
    cfg = parse(FULL, SRC)
    assert cfg == ReviewConfig("on-pr-create", ("codex", "copilot"), 10.0, {"copilot": "gpt-5"}, SRC)


def test_defaults_when_keys_are_absent():
    cfg = parse("```yaml\nadversarial_review:\n  reviewers: [antigravity]\n```\n", SRC)
    assert cfg.mode == "on-pr-create" and cfg.timeout_minutes == 8.0 and cfg.models == {}


def test_no_file_means_no_reviewers(tmp_path):
    assert resolve(tmp_path, ENV) == ReviewConfig()


def test_personal_layer_wins_whole(tmp_path):
    for layer, body in (
        (".apache-magpie-overrides", "[codex, copilot]"),
        (".apache-magpie-local", "[antigravity]"),
    ):
        (tmp_path / layer).mkdir()
        (tmp_path / layer / "adversarial-review.md").write_text(
            f"```yaml\nadversarial_review:\n  mode: off\n  reviewers: {body}\n```\n", encoding="utf-8"
        )
    cfg = resolve(tmp_path, ENV)
    assert (
        cfg.reviewers == ("antigravity",)
        and cfg.source == tmp_path / ".apache-magpie-local" / "adversarial-review.md"
    )


def _write(layer, body):
    layer.mkdir(parents=True, exist_ok=True)
    (layer / "adversarial-review.md").write_text(
        f"```yaml\nadversarial_review:\n  mode: off\n  reviewers: {body}\n```\n", encoding="utf-8"
    )


def test_an_unadopted_repo_reads_the_git_dir_home_before_a_legacy_dir(tmp_path):
    (tmp_path / ".git").mkdir()
    _write(tmp_path / ".apache-magpie-local", "[codex]")
    assert resolve(tmp_path, ENV).reviewers == ("codex",)
    _write(tmp_path / ".git" / "apache-magpie", "[antigravity]")
    cfg = resolve(tmp_path, ENV)
    assert cfg.reviewers == ("antigravity",)
    assert cfg.source == tmp_path / ".git" / "apache-magpie" / "adversarial-review.md"


def test_an_adopted_repo_ignores_the_git_dir_home(tmp_path):
    (tmp_path / ".apache-magpie.lock").write_text("method: local\n")
    _write(tmp_path / ".git" / "apache-magpie", "[antigravity]")
    assert resolve(tmp_path, ENV) == ReviewConfig()


@pytest.mark.parametrize(
    ("block", "message"),
    [
        ("adversarial_review:\n  mode: sometimes\n", "mode"),
        ("adversarial_review:\n  reviewers: [codex, vim]\n", "unknown reviewer"),
        ("adversarial_review:\n  reviewers: [gemini]\n", "gemini was replaced by antigravity"),
        ("adversarial_review:\n  reviewers: codex\n", "list"),
        ("adversarial_review:\n  timeout_minutes: soon\n", "timeout_minutes"),
        ("adversarial_review:\n  timeout_minutes: 0\n", "timeout_minutes"),
        ("adversarial_review:\n  colour: blue\n", "unknown key"),
        ("adversarial_review:\n  models:\n    vim: x\n", "unknown reviewer"),
        ("adversarial_review:\n   mode: off\n", "indentation"),
        ("other:\n  mode: off\n", "adversarial_review"),
    ],
)
def test_invalid_config_is_an_error_naming_the_problem(block, message):
    with pytest.raises(ConfigError, match=message):
        parse(f"```yaml\n{block}```\n", SRC)


def test_file_without_a_block_is_an_error():
    with pytest.raises(ConfigError, match="no ```yaml block"):
        parse("# nothing here\n", SRC)


def test_the_shipped_template_parses():
    template = Path(__file__).resolve().parents[3] / "projects" / "_template" / "adversarial-review.md"
    cfg = parse(template.read_text(encoding="utf-8"), template)
    assert cfg.mode == "on-pr-create" and cfg.reviewers == () and cfg.timeout_minutes == 8.0


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env=ENV)


def test_a_tracked_personal_file_is_refused(tmp_path):
    _git(tmp_path, "init", "-q")
    (tmp_path / ".apache-magpie.lock").write_text("method: local\n")
    _write(tmp_path / ".apache-magpie-overrides", "[codex]")
    _write(tmp_path / ".apache-magpie-local", "[antigravity]")
    assert resolve(tmp_path, ENV).reviewers == ("antigravity",)
    _git(tmp_path, "add", "-f", ".apache-magpie-local", ".apache-magpie-overrides")
    with pytest.raises(ConfigError, match="tracks the file"):
        resolve(tmp_path, ENV)


@pytest.mark.parametrize("folder", ["", "sub [a]*/"])
@pytest.mark.parametrize(
    "tracked", [".apache-magpie-local/Adversarial-Review.md", ".Apache-Magpie-Local/adversarial-review.md"]
)
def test_a_tracked_personal_file_in_another_letter_case_is_refused(tmp_path, folder, tracked):
    _git(tmp_path, "init", "-q")
    project = tmp_path / folder
    path = project / tracked
    path.parent.mkdir(parents=True)
    (project / ".apache-magpie.lock").write_text("method: local\n")
    path.write_text("```yaml\nadversarial_review:\n  reviewers: [codex]\n```\n")
    if not (project / ".apache-magpie-local" / "adversarial-review.md").exists():
        pytest.skip("the file system tells letter case apart")
    assert resolve(project, ENV).reviewers == ("codex",)
    _git(tmp_path, "add", "-f", "-A")
    with pytest.raises(ConfigError, match="tracks the file"):
        resolve(project, ENV)


def test_a_tracked_file_beside_the_personal_one_does_not_count(tmp_path):
    """Where the file system tells letter case apart, both exist, and only the other one is tracked."""
    _git(tmp_path, "init", "-q")
    (tmp_path / ".apache-magpie.lock").write_text("method: local\n")
    other = tmp_path / ".apache-magpie-local" / "Adversarial-Review.md"
    other.parent.mkdir()
    other.write_text("not the personal file\n")
    _git(tmp_path, "add", "-f", ".apache-magpie-local")
    if (other.parent / "adversarial-review.md").exists():
        pytest.skip("the file system does not tell letter case apart")
    _write(other.parent, "[antigravity]")
    assert resolve(tmp_path, ENV).reviewers == ("antigravity",)


def test_a_tracked_project_file_is_read(tmp_path):
    _git(tmp_path, "init", "-q")
    (tmp_path / ".apache-magpie.lock").write_text("method: local\n")
    _write(tmp_path / ".apache-magpie-overrides", "[codex]")
    _git(tmp_path, "add", "-f", ".apache-magpie-overrides")
    assert resolve(tmp_path, ENV).reviewers == ("codex",)
