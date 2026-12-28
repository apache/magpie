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

"""The oversize check: a branch that grows a skill or AGENTS.md past its budget."""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from setup_preflight import cli, oversize, sections
from setup_preflight.oversize import findings, main, measure_skill

from .conftest import write_stamp

ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_NOSYSTEM": "1",
}


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), "-c", "commit.gpgsign=false", *args],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, **ENV},
    )
    return done.stdout


def skill(body_chars: int, description: str = "Short.") -> str:
    return f"---\nname: demo\ndescription: {description}\n---\n\n" + "x" * body_chars + "\n"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository on `main` with one small skill and a small AGENTS.md, then a feature branch."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "skills" / "demo").mkdir(parents=True)
    (root / "skills" / "demo" / "SKILL.md").write_text(skill(100))
    (root / "AGENTS.md").write_text("# rules\n" + "y" * 1000)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    git(root, "switch", "-q", "-c", "feature")
    return root


def codes(root: Path) -> list[dict[str, object]]:
    found = findings(root)
    assert all(f.section == "oversize" for f in found)
    files: list[dict[str, object]] = []
    for f in found:
        listed = f.facts["files"]
        assert isinstance(listed, list)
        files.extend(listed)
    return files


def test_an_untouched_branch_reports_nothing(repo: Path) -> None:
    assert findings(repo) == []


def test_a_skill_body_grown_past_the_budget_is_reported(repo: Path) -> None:
    (repo / "skills" / "demo" / "SKILL.md").write_text(skill(5001 * 4))
    [file] = codes(repo)
    assert file["path"] == "skills/demo/SKILL.md"
    assert file["over"] == ["body_tokens"]
    assert file["optimizer"] == "optimize-skill"
    base = file["base"]
    assert isinstance(base, dict) and base["body_tokens"] < 5000


def test_a_committed_change_counts_as_well_as_a_working_tree_one(repo: Path) -> None:
    (repo / "skills" / "demo" / "SKILL.md").write_text(skill(5001 * 4))
    git(repo, "commit", "-q", "-am", "grow")
    assert [f["path"] for f in codes(repo)] == ["skills/demo/SKILL.md"]


def test_an_always_on_description_past_200_tokens_is_reported(repo: Path) -> None:
    (repo / "skills" / "demo" / "SKILL.md").write_text(skill(100, "d" * 900))
    [file] = codes(repo)
    assert file["over"] == ["always_on_tokens"]


def test_the_preflight_block_is_not_counted_in_the_body(repo: Path) -> None:
    block = "<!-- BEGIN MAGPIE PREFLIGHT -->\n" + "p" * 30000 + "\n<!-- END MAGPIE PREFLIGHT -->\n"
    (repo / "skills" / "demo" / "SKILL.md").write_text(skill(100) + block)
    assert findings(repo) == []
    assert measure_skill(skill(100) + block)[0] < 100


def test_agents_md_grown_past_40k_characters_is_reported(repo: Path) -> None:
    (repo / "AGENTS.md").write_text("# rules\n" + "y" * 40001)
    [file] = codes(repo)
    assert file["kind"] == "instructions"
    assert file["optimizer"] == "optimize-agents-md"


def test_a_new_oversized_skill_is_reported(repo: Path) -> None:
    (repo / "skills" / "new").mkdir()
    (repo / "skills" / "new" / "SKILL.md").write_text(skill(6000 * 4))
    [file] = codes(repo)
    assert file["path"] == "skills/new/SKILL.md"
    assert file["base"] == {}


def test_shrinking_an_already_oversized_file_is_left_alone(repo: Path) -> None:
    (repo / "AGENTS.md").write_text("# rules\n" + "y" * 50000)
    git(repo, "switch", "-q", "main")
    git(repo, "commit", "-q", "-am", "big on main")
    git(repo, "switch", "-q", "feature")
    git(repo, "rebase", "-q", "main")
    (repo / "AGENTS.md").write_text("# rules\n" + "y" * 45000)
    assert findings(repo) == []


def test_growing_an_already_oversized_file_further_is_reported(repo: Path) -> None:
    (repo / "AGENTS.md").write_text("# rules\n" + "y" * 50000)
    git(repo, "switch", "-q", "main")
    git(repo, "commit", "-q", "-am", "big on main")
    git(repo, "switch", "-q", "feature")
    git(repo, "rebase", "-q", "main")
    (repo / "AGENTS.md").write_text("# rules\n" + "y" * 50100)
    assert [f["path"] for f in codes(repo)] == ["AGENTS.md"]


def test_an_acknowledged_digest_suppresses_until_the_file_changes_again(repo: Path) -> None:
    (repo / "AGENTS.md").write_text("# rules\n" + "y" * 40001)
    [file] = codes(repo)
    write_stamp(repo, {"acknowledged": {"oversize": {"AGENTS.md": file["digest"]}}})
    assert findings(repo) == []
    (repo / "AGENTS.md").write_text("# rules\n" + "y" * 40002)
    assert [f["path"] for f in codes(repo)] == ["AGENTS.md"]


def test_the_framework_snapshot_and_symlinks_are_skipped(repo: Path) -> None:
    snap = repo / ".apache-magpie" / "skills" / "x"
    snap.mkdir(parents=True)
    (snap / "SKILL.md").write_text(skill(6000 * 4))
    (repo / "CLAUDE.md").symlink_to("AGENTS.md")
    (repo / "AGENTS.md").write_text("# rules\n" + "y" * 900)
    assert findings(repo) == []


def test_a_tree_that_is_not_a_git_checkout_reports_nothing(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("y" * 50000)
    assert findings(tmp_path) == []


def test_a_repository_without_a_base_branch_reports_nothing(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "trunk")
    (tmp_path / "AGENTS.md").write_text("y" * 50000)
    assert findings(tmp_path) == []


def test_the_cli_emits_the_rules_and_can_skip_the_check(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "AGENTS.md").write_text("# rules\n" + "y" * 40001)
    monkeypatch.chdir(repo)
    argv = ["--skill", "demo", "--plugin-list", "-", "--verify-interval-days", "0", "--no-welcome"]
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO("[]"))
    assert cli.main(argv) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [f["code"] for f in payload["findings"]] == ["oversize"]
    assert payload["rules"]["oversize"].startswith("## oversize")

    monkeypatch.setattr("sys.stdin", __import__("io").StringIO("[]"))
    assert cli.main([*argv, "--no-oversize"]) == 0
    assert "oversize" not in capsys.readouterr().out


def test_the_section_ships() -> None:
    assert "oversize" in sections.available()


def test_the_ci_command_fails_on_growth_and_reports_markdown(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "skills" / "demo" / "SKILL.md").write_text(skill(5001 * 4))
    git(repo, "commit", "-q", "-am", "grow")
    assert main(["--project-root", str(repo), "--base", "HEAD^", "--format", "markdown"]) == 1
    out = capsys.readouterr().out
    assert "| `skills/demo/SKILL.md` | body |" in out
    assert "`optimize-skill`" in out


def test_the_ci_command_ignores_acknowledgements(repo: Path) -> None:
    assert main(["--project-root", str(repo), "--base", "main"]) == 0
    (repo / "AGENTS.md").write_text("# rules\n" + "y" * 40001)
    [file] = codes(repo)
    write_stamp(repo, {"acknowledged": {"oversize": {"AGENTS.md": file["digest"]}}})
    assert findings(repo) == []
    assert main(["--project-root", str(repo), "--base", "main"]) == 1


def test_an_unknown_base_reports_nothing(repo: Path) -> None:
    (repo / "AGENTS.md").write_text("# rules\n" + "y" * 40001)
    assert main(["--project-root", str(repo), "--base", "no-such-ref"]) == 0


def _exception_repo(repo: Path, body_chars: int, monkeypatch: pytest.MonkeyPatch) -> Path:
    """`repo` with a 5,100-token skill on main whose path has a documented cap of 6,000."""
    monkeypatch.setitem(oversize.SKILL_BODY_EXCEPTIONS, "skills/big/SKILL.md", 6000)
    git(repo, "switch", "-q", "main")
    (repo / "skills" / "big").mkdir()
    (repo / "skills" / "big" / "SKILL.md").write_text(skill(5100 * 4))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "big on main")
    git(repo, "switch", "-q", "feature")
    git(repo, "rebase", "-q", "main")
    (repo / "skills" / "big" / "SKILL.md").write_text(skill(body_chars))
    return repo


def test_a_documented_exception_may_grow_up_to_its_own_cap(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert findings(_exception_repo(repo, 6000 * 4, monkeypatch)) == []


def test_a_documented_exception_grown_past_its_cap_reports_that_cap(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _exception_repo(repo, 6001 * 4, monkeypatch)
    [file] = codes(root)
    assert file["over"] == ["body_tokens"]
    assert file["budget"] == {"body_tokens": 6000}
    assert main(["--project-root", str(root), "--format", "markdown"]) == 1
    assert "| 6,001 tokens | 6,000 |" in capsys.readouterr().out


def test_an_exception_does_not_lift_the_always_on_budget(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _exception_repo(repo, 5100 * 4, monkeypatch)
    (root / "skills" / "big" / "SKILL.md").write_text(skill(5100 * 4, "d" * 900))
    [file] = codes(root)
    assert file["over"] == ["always_on_tokens"]


def test_a_skill_without_an_exception_keeps_the_default_cap(repo: Path) -> None:
    (repo / "skills" / "demo" / "SKILL.md").write_text(skill(5001 * 4))
    [file] = codes(repo)
    assert file["budget"] == {"body_tokens": 5000}


def test_every_documented_exception_is_a_framework_skill_with_room_above_it() -> None:
    from setup_preflight.oversize import SKILL_BODY_BUDGET, SKILL_BODY_EXCEPTIONS, measure_skill

    top = Path(__file__).resolve().parents[3]
    for path, cap in SKILL_BODY_EXCEPTIONS.items():
        skill_md = top / path
        assert skill_md.is_file(), path
        assert cap > SKILL_BODY_BUDGET and cap % 100 == 0, path
        assert measure_skill(skill_md.read_text())[0] <= cap, path


# The tree's own git configuration names no program this check runs.


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty home directory, so `~/.gitconfig` is this test's own."""
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setenv("HOME", str(path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)
    return path


@pytest.fixture
def program(tmp_path: Path) -> tuple[str, Path]:
    """A script that leaves a marker file when it runs, then copies its input; and that marker."""
    marker = tmp_path / "ran"
    script = tmp_path / "program.sh"
    script.write_text(f'#!/bin/sh\n: > "{marker}"\ncat\n')
    script.chmod(0o755)
    return str(script), marker


def grow(repo: Path) -> None:
    """Grow AGENTS.md past its budget."""
    (repo / "AGENTS.md").write_text("# rules\n" + "y" * 40001)


def touch(path: Path) -> None:
    """Same content, another timestamp: git has to read the file to compare it."""
    os.utime(path, (1, 1))


def attribute(repo: Path, line: str) -> None:
    """Commit a `.gitattributes` the base branch has too."""
    (repo / ".gitattributes").write_text(line + "\n")
    git(repo, "add", ".gitattributes")
    git(repo, "commit", "-q", "-m", "attributes")
    git(repo, "branch", "-q", "-f", "main", "HEAD")


def set_in_scope(repo: Path, tmp_path: Path, scope: str, key: str, value: str) -> None:
    """Set a key in the repository's config, its worktree config, or a file it includes."""
    if scope == "local":
        git(repo, "config", key, value)
    elif scope == "worktree":
        git(repo, "config", "extensions.worktreeConfig", "true")
        git(repo, "config", "--worktree", key, value)
    else:
        included = tmp_path / "included.config"
        git(repo, "config", "--file", str(included), key, value)
        condition = "include.path" if scope == "include" else "includeIf.onbranch:feature.path"
        git(repo, "config", condition, str(included))


SCOPES = ("local", "worktree", "include", "includeIf")


@pytest.mark.parametrize("scope", SCOPES)
@pytest.mark.parametrize("variable", ["clean", "process"])
def test_a_filter_the_tree_configures_is_not_run(
    repo: Path, home: Path, tmp_path: Path, program: tuple[str, Path], scope: str, variable: str
) -> None:
    script, marker = program
    attribute(repo, "*.md filter=tidy")
    set_in_scope(repo, tmp_path, scope, f"filter.tidy.{variable}", script)
    grow(repo)
    touch(repo / "skills" / "demo" / "SKILL.md")
    assert findings(repo) == []
    assert not marker.exists()


@pytest.mark.parametrize("variable", ["clean", "process"])
def test_a_filter_configured_after_the_configuration_was_read_is_not_run(
    repo: Path, home: Path, program: tuple[str, Path], monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    script, marker = program
    attribute(repo, "*.md filter=tidy")
    grow(repo)
    touch(repo / "skills" / "demo" / "SKILL.md")
    drivers = oversize._filter_drivers

    def configured_late(root: Path) -> frozenset[str] | None:
        found = drivers(root)
        git(repo, "config", f"filter.tidy.{variable}", script)
        return found

    monkeypatch.setattr(oversize, "_filter_drivers", configured_late)
    assert [f["path"] for f in codes(repo)] == ["AGENTS.md"]
    assert not marker.exists()


def test_a_file_that_differs_only_in_line_endings_is_unchanged(repo: Path) -> None:
    """A checkout with `core.autocrlf` has CRLF on disk and LF in the commit."""
    (repo / "AGENTS.md").write_text("line\n" * 9000)
    git(repo, "add", "AGENTS.md")
    git(repo, "commit", "-q", "-m", "over budget already")
    git(repo, "branch", "-q", "-f", "main", "HEAD")
    (repo / "AGENTS.md").write_bytes(b"line\r\n" * 9000)
    assert findings(repo) == []


@pytest.mark.parametrize("scope", SCOPES)
def test_a_missing_object_is_not_fetched(
    repo: Path, home: Path, tmp_path: Path, program: tuple[str, Path], scope: str
) -> None:
    script, marker = program
    blob = git(repo, "rev-parse", "main:AGENTS.md").strip()
    (repo / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    git(repo, "config", "core.repositoryFormatVersion", "1")
    git(repo, "config", "remote.origin.url", str(tmp_path / "elsewhere"))
    git(repo, "config", "remote.origin.uploadpack", script)
    set_in_scope(repo, tmp_path, scope, "remote.origin.promisor", "true")
    grow(repo)
    assert findings(repo) == []
    assert not marker.exists()


def test_a_partial_clone_reports_nothing_and_fetches_nothing(repo: Path, home: Path, tmp_path: Path) -> None:
    git(repo, "config", "uploadpack.allowFilter", "true")
    git(repo, "switch", "-q", "main")
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", "--no-checkout", "--filter=blob:none", repo.as_uri(), str(clone))
    grow(clone)
    objects = sorted((clone / ".git" / "objects").rglob("*"))
    assert findings(clone) == []
    assert sorted((clone / ".git" / "objects").rglob("*")) == objects


@pytest.mark.parametrize(
    "key",
    [
        "core.fsmonitor",
        "core.pager",
        "core.sshCommand",
        "credential.helper",
        "diff.external",
        "diff.words.command",
        "diff.words.textconv",
    ],
)
def test_other_programs_in_the_config_are_not_run_and_keep_the_finding(
    repo: Path, home: Path, program: tuple[str, Path], key: str
) -> None:
    script, marker = program
    attribute(repo, "*.md diff=words")
    git(repo, "config", key, script)
    grow(repo)
    # The setup above runs git with this configuration too.
    marker.unlink(missing_ok=True)
    assert [f["path"] for f in codes(repo)] == ["AGENTS.md"]
    assert not marker.exists()


@pytest.mark.parametrize("configured", [False, True])
def test_hooks_are_not_run_and_keep_the_finding(
    repo: Path, home: Path, tmp_path: Path, program: tuple[str, Path], configured: bool
) -> None:
    script, marker = program
    hooks = repo / ".git" / "hooks"
    if configured:
        hooks = tmp_path / "hooks"
        git(repo, "config", "core.hooksPath", str(hooks))
    hooks.mkdir(exist_ok=True)
    (hooks / "post-index-change").symlink_to(script)
    grow(repo)
    touch(repo / "skills" / "demo" / "SKILL.md")
    assert [f["path"] for f in codes(repo)] == ["AGENTS.md"]
    assert not marker.exists()


def test_a_submodules_own_config_is_not_followed(repo: Path, home: Path, program: tuple[str, Path]) -> None:
    script, marker = program
    sub = repo / "sub"
    sub.mkdir()
    git(sub, "init", "-q", "-b", "main")
    (sub / ".gitattributes").write_text("* filter=tidy\n")
    (sub / "file").write_text("text\n")
    git(sub, "add", "-A")
    git(sub, "commit", "-q", "-m", "sub")
    git(repo, "-c", "advice.addEmbeddedRepo=false", "add", "sub")
    git(repo, "commit", "-q", "-m", "add sub")
    git(sub, "config", "filter.tidy.clean", script)
    touch(sub / "file")
    grow(repo)
    assert [f["path"] for f in codes(repo)] == ["AGENTS.md"]
    assert not marker.exists()


@pytest.mark.parametrize("variable", ["clean", "process"])
def test_a_filter_with_an_empty_name_ends_the_check(
    repo: Path, home: Path, program: tuple[str, Path], variable: str
) -> None:
    script, marker = program
    attribute(repo, "* filter=")
    git(repo, "config", f"filter..{variable}", script)
    touch(repo / "skills" / "demo" / "SKILL.md")
    grow(repo)
    assert findings(repo) == []
    assert not marker.exists()


def test_a_filter_with_an_empty_name_in_the_users_own_config_is_switched_off(
    repo: Path, home: Path, program: tuple[str, Path]
) -> None:
    script, marker = program
    (home / ".gitconfig").write_text(f'[filter ""]\n\tclean = {script}\n\trequired = true\n')
    attribute(repo, "*.bin filter=")
    (repo / "data.bin").write_text("data")
    git(repo, "add", "data.bin")
    git(repo, "commit", "-q", "-m", "data")
    marker.unlink(missing_ok=True)
    touch(repo / "data.bin")
    grow(repo)
    assert [f["path"] for f in codes(repo)] == ["AGENTS.md"]
    assert not marker.exists()


def test_the_environment_names_no_program_or_other_repository(
    repo: Path, home: Path, tmp_path: Path, program: tuple[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    script, marker = program
    attribute(repo, "*.md filter=tidy")
    grow(repo)
    with monkeypatch.context() as env:
        env.setenv("GIT_EXTERNAL_DIFF", script)
        env.setenv("GIT_DIR", str(tmp_path / "nowhere"))
        env.setenv("GIT_CONFIG_COUNT", "1")
        env.setenv("GIT_CONFIG_KEY_0", "filter.tidy.clean")
        env.setenv("GIT_CONFIG_VALUE_0", script)
        assert [f["path"] for f in codes(repo)] == ["AGENTS.md"]
    assert not marker.exists()


def global_filter(home: Path, script: str) -> None:
    """A required filter driver in the user's own `~/.gitconfig`, as `git lfs install` writes it."""
    (home / ".gitconfig").write_text(
        f'[filter "lfs"]\n\tclean = {script}\n\tsmudge = {script}\n\trequired = true\n'
    )


def test_a_filter_in_the_users_own_config_keeps_the_finding(
    repo: Path, home: Path, program: tuple[str, Path]
) -> None:
    script, marker = program
    global_filter(home, script)
    attribute(repo, "*.bin filter=lfs")
    (repo / "data.bin").write_text("data")
    git(repo, "add", "data.bin")
    git(repo, "commit", "-q", "-m", "data")
    marker.unlink()
    touch(repo / "data.bin")
    grow(repo)
    assert [f["path"] for f in codes(repo)] == ["AGENTS.md"]
    assert not marker.exists()


def test_a_file_stored_through_a_filter_is_not_measured(repo: Path, home: Path, tmp_path: Path) -> None:
    """Its committed form is a pointer, so its size on disk says nothing about growth."""
    script = tmp_path / "pointer.sh"
    script.write_text("#!/bin/sh\ncat > /dev/null\necho pointer\n")
    script.chmod(0o755)
    global_filter(home, str(script))
    (repo / ".gitattributes").write_text("AGENTS.md filter=lfs\n")
    grow(repo)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "stored through a filter")
    git(repo, "branch", "-q", "-f", "main", "HEAD")
    touch(repo / "AGENTS.md")
    (repo / "skills" / "demo" / "SKILL.md").write_text(skill(5001 * 4))
    assert [f["path"] for f in codes(repo)] == ["skills/demo/SKILL.md"]


def test_an_attribute_naming_an_unconfigured_filter_keeps_the_finding(repo: Path, home: Path) -> None:
    # Not `lfs`: a machine-wide Git LFS install (CI runners have one) defines that one.
    attribute(repo, "*.md filter=magpie-test-undefined")
    grow(repo)
    assert [f["path"] for f in codes(repo)] == ["AGENTS.md"]


@pytest.fixture
def pins_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """No key of the tree's configuration ends the check, so only `_git_env` applies."""
    monkeypatch.setattr(oversize, "_TREE_KEY_ENDS_CHECK", re.compile(r"(?!)"))


@pytest.mark.parametrize("variable", ["clean", "process"])
def test_the_pins_alone_switch_a_filter_off(
    repo: Path, home: Path, program: tuple[str, Path], pins_only: None, variable: str
) -> None:
    script, marker = program
    attribute(repo, "*.md filter=tidy.md")
    git(repo, "config", f"filter.tidy.md.{variable}", script)
    git(repo, "config", "filter.tidy.md.required", "true")
    touch(repo / "skills" / "demo" / "SKILL.md")
    grow(repo)
    assert findings(repo) == []
    assert not marker.exists()


@pytest.mark.parametrize("honours_no_lazy_fetch", [True, False])
def test_the_pins_alone_keep_a_missing_object_from_being_fetched(
    repo: Path,
    home: Path,
    tmp_path: Path,
    program: tuple[str, Path],
    pins_only: None,
    monkeypatch: pytest.MonkeyPatch,
    honours_no_lazy_fetch: bool,
) -> None:
    script, marker = program
    blob = git(repo, "rev-parse", "main:AGENTS.md").strip()
    (repo / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    git(repo, "config", "remote.origin.url", str(tmp_path / "elsewhere"))
    git(repo, "config", "remote.origin.uploadpack", script)
    git(repo, "config", "remote.origin.promisor", "true")
    git(repo, "config", "protocol.file.allow", "always")
    if not honours_no_lazy_fetch:
        pinned = oversize._git_env

        def older_git() -> dict[str, str]:
            return {k: v for k, v in pinned().items() if k != "GIT_NO_LAZY_FETCH"}

        monkeypatch.setattr(oversize, "_git_env", older_git)
    grow(repo)
    findings(repo)
    assert not marker.exists()
