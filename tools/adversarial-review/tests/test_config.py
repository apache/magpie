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
import shutil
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
    "tracked",
    [
        ".apache-magpie-local/Adversarial-Review.md",
        ".Apache-Magpie-Local/adversarial-review.md",
        # LATIN SMALL LETTER LONG S, which macOS folds to `s` and git's `:(icase)` does not.
        ".apache-magpie-local/adver\u017farial-review.md",
        ".Apache-Magpie-Local/adver\u017farial-review.md",
    ],
)
def test_a_tracked_personal_file_under_another_spelling_is_refused(tmp_path, folder, tracked):
    _git(tmp_path, "init", "-q")
    project = tmp_path / folder
    path = project / tracked
    path.parent.mkdir(parents=True)
    (project / ".apache-magpie.lock").write_text("method: local\n")
    path.write_text("```yaml\nadversarial_review:\n  reviewers: [codex]\n```\n")
    if not (project / ".apache-magpie-local" / "adversarial-review.md").exists():
        pytest.skip("the file system tells the two names apart")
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


LOCAL = ".apache-magpie-local"


def _adopted(root):
    _git(root, "init", "-q")
    (root / ".apache-magpie.lock").write_text("method: local\n")
    return root


def test_a_personal_file_in_a_folder_a_tracked_link_names_is_judged_where_it_is(tmp_path):
    _adopted(tmp_path)
    _write(tmp_path / "cfg" / "deep", "[codex]")
    (tmp_path / LOCAL).symlink_to("cfg/deep")
    _git(tmp_path, "add", "-f", LOCAL)
    assert resolve(tmp_path, ENV).reviewers == ("codex",)
    _git(tmp_path, "add", "-f", "cfg")
    with pytest.raises(ConfigError, match="tracks the file"):
        resolve(tmp_path, ENV)


def test_a_tracked_link_as_the_personal_file_is_refused(tmp_path):
    _adopted(tmp_path)
    (tmp_path / LOCAL).mkdir()
    _write(tmp_path / "cfg", "[codex]")
    (tmp_path / LOCAL / "adversarial-review.md").symlink_to("../cfg/adversarial-review.md")
    assert resolve(tmp_path, ENV).reviewers == ("codex",)
    _git(tmp_path, "add", "-f", LOCAL)
    with pytest.raises(ConfigError, match="tracks the file"):
        resolve(tmp_path, ENV)


def test_a_tracked_link_beside_the_personal_file_leaves_it_personal(tmp_path):
    """The link is the project's, the file it leads to is the user's own."""
    _adopted(tmp_path)
    _write(tmp_path / LOCAL, "[codex]")
    (tmp_path / LOCAL / "other.md").symlink_to("adversarial-review.md")
    _git(tmp_path, "add", "-f", f"{LOCAL}/other.md")
    assert resolve(tmp_path, ENV).reviewers == ("codex",)


def test_a_folder_that_looks_like_a_git_directory_is_refused(tmp_path):
    """git then reads that folder, not the repository that tracks it."""
    _adopted(tmp_path)
    folder = tmp_path / LOCAL
    _write(folder, "[codex]")
    for name in ("objects", "refs"):
        (folder / name).mkdir()
        (folder / name / "keep").write_text("")
    (folder / "HEAD").write_text("ref: refs/heads/main\n")
    _git(tmp_path, "add", "-f", "-A")
    for config in ("", "[core]\n\trepositoryformatversion = 0\n\tbare = false\n\tworktree = .\n"):
        (folder / "config").write_text(config)
        with pytest.raises(ConfigError, match="cannot tell whether"):
            resolve(tmp_path, ENV)


@pytest.mark.parametrize("damage", ["index", "gitdir"])
def test_a_repository_git_cannot_read_is_an_error(tmp_path, damage):
    _adopted(tmp_path)
    _write(tmp_path / LOCAL, "[codex]")
    _git(tmp_path, "add", "-f", LOCAL)
    if damage == "index":
        (tmp_path / ".git" / "index").write_text("not an index")
    else:
        (tmp_path / ".git").rename(tmp_path / "elsewhere")
        (tmp_path / ".git").write_text(f"gitdir: {tmp_path / 'missing'}\n")
    with pytest.raises(ConfigError, match="cannot tell whether"):
        resolve(tmp_path, ENV)


def test_without_git_a_personal_file_is_an_error(tmp_path, monkeypatch):
    env = {**ENV, "PATH": str(tmp_path / "empty")}
    monkeypatch.setenv("PATH", env["PATH"])
    _write(tmp_path / LOCAL, "[codex]")
    with pytest.raises(ConfigError, match=r"cannot tell whether .*git is not on PATH"):
        resolve(tmp_path, env)


def test_the_git_directory_home_of_a_real_repository_is_read(tmp_path):
    _git(tmp_path, "init", "-q")
    _write(tmp_path / ".git" / "apache-magpie", "[codex]")
    assert resolve(tmp_path, ENV).reviewers == ("codex",)


def test_a_personal_folder_linked_into_the_git_directory_is_read(tmp_path):
    _adopted(tmp_path)
    _write(tmp_path / ".git" / "apache-magpie", "[codex]")
    (tmp_path / LOCAL).symlink_to(".git/apache-magpie")
    assert resolve(tmp_path, ENV).reviewers == ("codex",)


needs_svn = pytest.mark.skipif(
    shutil.which("svn") is None or shutil.which("svnadmin") is None, reason="svn not installed"
)


def _svn(root, *args):
    """svn in `root`, with a configuration folder of its own and never the real home's."""
    config = root.parent / "svn-config"
    config.mkdir(exist_ok=True)
    argv = ["svn", "--config-dir", str(config), "--non-interactive", *args]
    subprocess.run(argv, cwd=root, check=True, capture_output=True)


@pytest.fixture
def working_copy(tmp_path):
    """An adopted Subversion working copy, its project in a subfolder with an `@` in the name."""
    subprocess.run(["svnadmin", "create", str(tmp_path / "repo")], check=True, capture_output=True)
    _svn(tmp_path, "checkout", (tmp_path / "repo").as_uri(), str(tmp_path / "wc"))
    project = tmp_path / "wc" / "sub@1"
    project.mkdir()
    (project / ".apache-magpie.lock").write_text("method: local\n")
    _svn(tmp_path / "wc", "add", "sub@1@")
    return project


@needs_svn
@pytest.mark.parametrize(
    "name",
    [
        f"{LOCAL}/adversarial-review.md",
        f"{LOCAL}/Adversarial-Review.md",
        ".Apache-Magpie-Local/adversarial-review.md",
    ],
)
def test_a_personal_file_subversion_versions_is_refused(working_copy, name):
    path = working_copy / name
    path.parent.mkdir()
    path.write_text("```yaml\nadversarial_review:\n  reviewers: [codex]\n```\n")
    if not (working_copy / LOCAL / "adversarial-review.md").exists():
        pytest.skip("the file system tells letter case apart")
    assert resolve(working_copy, ENV).reviewers == ("codex",)
    _svn(working_copy, "add", "--depth=empty", path.parent.name)
    assert resolve(working_copy, ENV).reviewers == ("codex",)
    _svn(working_copy, "add", name)
    with pytest.raises(ConfigError, match="tracks the file"):
        resolve(working_copy, ENV)


@needs_svn
def test_the_subversion_home_is_read(working_copy):
    root = working_copy.parent
    _write(root / ".svn" / "apache-magpie", "[codex]")
    assert resolve(root, ENV).reviewers == ("codex",)


@needs_svn
def test_a_git_directory_subversion_versions_is_not_personal(working_copy):
    (working_copy / ".apache-magpie.lock").unlink()
    _write(working_copy / ".git" / "apache-magpie", "[codex]")
    assert resolve(working_copy, ENV).reviewers == ("codex",)
    _svn(working_copy, "add", ".git")
    with pytest.raises(ConfigError, match="tracks the file"):
        resolve(working_copy, ENV)


@needs_svn
def test_a_working_copy_subversion_cannot_read_is_an_error(working_copy):
    _write(working_copy / LOCAL, "[codex]")
    (working_copy.parent / ".svn" / "wc.db").write_text("not a database")
    with pytest.raises(ConfigError, match="cannot tell whether"):
        resolve(working_copy, ENV)


def test_a_working_copy_without_svn_is_an_error(tmp_path, monkeypatch):
    git = shutil.which("git")
    assert git is not None
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "git").symlink_to(git)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    _write(tmp_path / "wc" / LOCAL, "[codex]")
    (tmp_path / "wc" / ".svn").mkdir()
    with pytest.raises(ConfigError, match=r"cannot tell whether .*svn is not on PATH"):
        resolve(tmp_path / "wc", {**ENV, "PATH": str(tmp_path / "bin")})


@pytest.mark.parametrize("entry", ["", "."])
def test_an_svn_in_the_working_copy_is_not_run(tmp_path, monkeypatch, entry):
    git = shutil.which("git")
    assert git is not None
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "git").symlink_to(git)
    wc = tmp_path / "wc"
    _write(wc / LOCAL, "[codex]")
    (wc / ".svn").mkdir()
    planted = wc / "svn"
    planted.write_text(f"#!/bin/sh\n: >'{tmp_path}/ran'\necho '<info/>'\n")
    planted.chmod(0o755)
    monkeypatch.chdir(wc)
    with pytest.raises(ConfigError, match="svn is not on PATH"):
        resolve(wc, {**ENV, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{entry}"})
    assert not (tmp_path / "ran").exists()


def test_a_tracked_project_file_is_read(tmp_path):
    _git(tmp_path, "init", "-q")
    (tmp_path / ".apache-magpie.lock").write_text("method: local\n")
    _write(tmp_path / ".apache-magpie-overrides", "[codex]")
    _git(tmp_path, "add", "-f", ".apache-magpie-overrides")
    assert resolve(tmp_path, ENV).reviewers == ("codex",)
