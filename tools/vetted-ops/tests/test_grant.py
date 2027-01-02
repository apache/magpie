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
"""`vetted-op-grant`: only the framework example's grants, only onto an approved policy."""

import errno
import json
import os
import tomllib
from pathlib import Path
from typing import Any

import pytest

from vetted_ops import config, grant, policy_source

REPO_ROOT = Path(__file__).resolve().parents[3]
README = REPO_ROOT / "tools" / "vetted-ops" / "README.md"
PACKAGED = REPO_ROOT / "tools" / "vetted-ops" / "src" / "vetted_ops" / grant.CATALOGUE
OWN_POLICY = REPO_ROOT / ".apache-magpie-overrides" / "tools" / "vetted-ops" / "config.toml"

EXAMPLE = """\
[callers]                        # caller -> operations it may run
"pr-management-shepherd" = ["pr-view",
                           # vetted-op-git: from a change to an open pull request.
                           "git-fetch", "git-worktree-remove",
                           "git-worktree-remove-batch"]
# Reads for the review queue.
"pr-management-code-review" = ["viewer", "pr-diff"]
# Only in a policy whose [repos] upstream is the site repository.
"release-announce-draft" = ["git-fetch", "git-commit"]
"""

# One element per line with trailing commas (Magpie's own policy), and the
# README's packed style, both under comments that must survive byte for byte.
POLICY = """\
workspace = '{workspace}'

[repos]
tracker = "acme/tracker"
upstream = "acme/product"

[callers]
# Shepherd: keep this comment.
pr-management-shepherd = [
    "pr-view",
    "git-fetch",  # fetch first
    "git-worktree-remove",
]
"pr-management-code-review" = ["viewer"]   # trailing comment
"release-announce-draft" = ["git-fetch"]

[values]
labels = ["needs triage"]
"""


@pytest.fixture()
def catalogue(monkeypatch: pytest.MonkeyPatch) -> grant.Catalogue:
    parsed = grant.parse_catalogue(EXAMPLE)
    monkeypatch.setattr(grant, "installed_catalogue", lambda: parsed)
    return parsed


@pytest.fixture()
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, approved: Path) -> Path:
    """A checkout whose policy is a plain file, found as discovery would find it.

    The sandbox denies writes to the real policy paths, so `_locate` is pointed
    at this file; `test_plan_finds_the_committed_policy` covers discovery itself.
    """
    root = tmp_path / "checkout"
    workspace = root / "scratch"
    workspace.mkdir(parents=True)
    workspace.chmod(0o700)
    policy = root / "policy.toml"
    policy.write_text(POLICY.format(workspace=workspace))
    monkeypatch.chdir(root)

    def locate(_cwd: Path, **_kwargs: Any) -> tuple[Path, Path, bytes, Path]:
        return root, policy, policy.read_bytes(), approved / "checkout.toml"

    monkeypatch.setattr(grant, "_locate", locate)
    return root


def _policy(project: Path) -> Path:
    return project / "policy.toml"


def _approve(project: Path, approved: Path) -> Path:
    copy = approved / "checkout.toml"
    copy.write_bytes(_policy(project).read_bytes())
    return copy


# --- the catalogue ------------------------------------------------------------


@pytest.mark.repo_docs
def test_the_packaged_catalogue_is_the_readmes_example() -> None:
    expected = grant.catalogue_text(README.read_text(encoding="utf-8"))
    assert PACKAGED.read_text(encoding="utf-8") == expected, (
        "regenerate it: uv run --directory tools/vetted-ops --project . python -c "
        '"import pathlib; from vetted_ops.grant import catalogue_text; '
        "pathlib.Path('src/vetted_ops/caller_grants.toml').write_text("
        "catalogue_text(pathlib.Path('README.md').read_text()))\""
    )


def test_the_packaged_catalogue_has_a_licence_header() -> None:
    assert PACKAGED.read_text(encoding="utf-8").startswith("# SPDX-License-Identifier: Apache-2.0\n")


def test_the_installed_catalogue_reads_every_caller_of_the_example() -> None:
    catalogue = grant.installed_catalogue()
    example = tomllib.loads(PACKAGED.read_text(encoding="utf-8"))["callers"]
    assert set(catalogue.grants) | catalogue.conditional == set(example)
    for caller, ops in catalogue.grants.items():
        assert set(ops) == set(example[caller])
    # The callers the README limits to some policies; a new one is a deliberate change here.
    assert catalogue.conditional == {"release-announce-draft"}


def test_reasons_come_from_the_comment_nearest_each_operation(catalogue: grant.Catalogue) -> None:
    shepherd = catalogue.grants["pr-management-shepherd"]
    assert shepherd["git-worktree-remove-batch"] == "vetted-op-git: from a change to an open pull request."
    assert shepherd["pr-view"] == ""
    assert catalogue.grants["pr-management-code-review"]["pr-diff"] == "Reads for the review queue."
    assert catalogue.conditional == {"release-announce-draft"}


def test_missing_lists_only_declared_callers_and_skips_conditional_ones(catalogue: grant.Catalogue) -> None:
    policy = POLICY.format(workspace="/w").encode()
    found = {(g.caller, g.op) for g in grant.missing(catalogue, policy)}
    assert found == {
        ("pr-management-shepherd", "git-worktree-remove-batch"),
        ("pr-management-code-review", "pr-diff"),
    }


# --- inserting --------------------------------------------------------------


def test_insert_adds_lines_and_keeps_every_other_byte() -> None:
    policy = POLICY.format(workspace="/w").encode()
    new = grant.insert(
        policy,
        {"pr-management-shepherd": ["git-worktree-remove-batch"], "pr-management-code-review": ["pr-diff"]},
    )
    assert new.decode() == POLICY.format(workspace="/w").replace(
        '    "git-worktree-remove",\n]', '    "git-worktree-remove",\n    "git-worktree-remove-batch",\n]'
    ).replace('["viewer"]   # trailing comment', '["viewer", "pr-diff"]   # trailing comment')


def test_insert_adds_a_comma_when_the_last_element_has_none() -> None:
    policy = b'[callers]\nx = [\n    "a",\n    "b"  # last\n]\n'
    assert (
        grant.insert(policy, {"x": ["c"]}) == b'[callers]\nx = [\n    "a",\n    "b",  # last\n    "c",\n]\n'
    )


def test_insert_keeps_crlf_line_endings() -> None:
    policy = b'[callers]\r\n"x" = ["a",\r\n       "b"]\r\n'
    assert grant.insert(policy, {"x": ["c"]}) == b'[callers]\r\n"x" = ["a",\r\n       "b", "c"]\r\n'


def test_insert_refuses_a_caller_it_cannot_place() -> None:
    policy = b'[callers]\nx = ["a"]\n\n[callers.extra]\n'
    with pytest.raises(grant.Refused, match="cannot find"):
        grant.insert(policy, {"y": ["b"]})


def test_insert_refuses_when_the_result_is_not_exactly_the_additions(monkeypatch: pytest.MonkeyPatch) -> None:
    policy = b'[callers]\nx = ["a"]\n'
    real = grant.tomllib.loads
    calls: list[str] = []

    def skewed(text: str) -> dict[str, object]:
        calls.append(text)
        parsed = real(text)
        if len(calls) == 2:
            parsed["callers"]["x"].append("smuggled")
        return parsed

    monkeypatch.setattr(grant.tomllib, "loads", skewed)
    with pytest.raises(grant.Refused, match="more than the listed operations"):
        grant.insert(policy, {"x": ["b"]})


def test_insert_handles_magpies_own_policy() -> None:
    policy = OWN_POLICY.read_bytes()
    callers = grant.declared(policy)
    caller = next(c for c, ops in callers.items() if ops)
    new = grant.insert(policy, {caller: ["vetted-op-grant-test-op"]})
    added = [line for line in new.decode().splitlines() if "vetted-op-grant-test-op" in line]
    assert len(added) == 1
    assert len(new.decode().splitlines()) == len(policy.decode().splitlines()) + 1


# --- what add accepts -------------------------------------------------------


@pytest.mark.parametrize(
    ("pairs", "message"),
    [
        (["release-announce-draft:git-commit"], "only in some policies"),
        (["unknown-skill:pr-view"], "does not name the caller"),
        (["pr-management-shepherd:pr-close"], "does not grant 'pr-close'"),
        (["pr-management-shepherd:git-fetch"], "already has"),
    ],
)
def test_check_refuses_what_the_example_does_not_grant(
    catalogue: grant.Catalogue, pairs: list[str], message: str
) -> None:
    policy = POLICY.format(workspace="/w").encode()
    with pytest.raises(grant.Refused, match=message):
        grant.check(catalogue, policy, grant.parse_pairs(pairs))


def test_check_refuses_a_caller_the_policy_does_not_declare() -> None:
    catalogue = grant.parse_catalogue('[callers]\n"a" = ["x"]\n"b" = ["y"]\n')
    with pytest.raises(grant.Refused, match="does not declare 'b'"):
        grant.check(catalogue, b'[callers]\n"a" = []\n', {"b": ["y"]})


@pytest.mark.parametrize("raw", [[], ["no-colon"], ["a:b", "a:b"], ["A:b"], ["a:b c"], ["-a:b"]])
def test_parse_pairs_refuses_malformed_arguments(raw: list[str]) -> None:
    with pytest.raises(grant.Refused):
        grant.parse_pairs(raw)


# --- the entry point ------------------------------------------------------------


def test_add_writes_the_policy_and_the_approved_copy_with_the_same_bytes(
    project: Path, approved: Path, catalogue: grant.Catalogue, capsys: pytest.CaptureFixture[str]
) -> None:
    copy = _approve(project, approved)
    code = grant.main(
        ["add", "pr-management-shepherd:git-worktree-remove-batch", "pr-management-code-review:pr-diff"]
    )
    out = capsys.readouterr().out
    assert code == grant.EXIT_OK
    assert _policy(project).read_bytes() == copy.read_bytes()
    callers = tomllib.loads(copy.read_text())["callers"]
    assert callers["pr-management-shepherd"][-1] == "git-worktree-remove-batch"
    assert callers["pr-management-code-review"] == ["viewer", "pr-diff"]
    assert "Added 2 grant(s)" in out
    assert "vetted-op-git: from a change to an open pull request." in out


def test_add_refuses_a_policy_that_is_not_the_approved_copy_and_writes_nothing(
    project: Path, approved: Path, catalogue: grant.Catalogue, capsys: pytest.CaptureFixture[str]
) -> None:
    copy = _approve(project, approved)
    before = copy.read_bytes()
    # A change nobody approved: adding grants on top would approve it too.
    _policy(project).write_text(_policy(project).read_text().replace('"needs triage"', '"needs triage", "x"'))
    edited = _policy(project).read_bytes()
    code = grant.main(["add", "pr-management-shepherd:git-worktree-remove-batch"])
    assert code == grant.EXIT_REFUSED
    assert "is not the approved copy" in capsys.readouterr().err
    assert copy.read_bytes() == before
    assert _policy(project).read_bytes() == edited


def test_add_refuses_without_an_approved_copy(
    project: Path, approved: Path, catalogue: grant.Catalogue, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _policy(project).read_bytes()
    assert grant.main(["add", "pr-management-shepherd:git-worktree-remove-batch"]) == grant.EXIT_REFUSED
    assert "is not the approved copy" in capsys.readouterr().err
    assert _policy(project).read_bytes() == before
    assert not list(approved.iterdir())


def test_add_refuses_a_policy_edited_while_it_runs_and_keeps_the_edit(
    project: Path,
    approved: Path,
    catalogue: grant.Catalogue,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    copy = _approve(project, approved)
    before = copy.read_bytes()
    load = grant.config.load

    def edit_then_load(**kwargs: Any) -> Any:
        # Someone saves the policy after add read it and before add writes it.
        _policy(project).write_text(
            _policy(project).read_text().replace('"needs triage"', '"needs triage", "x"')
        )
        return load(**kwargs)

    monkeypatch.setattr(grant.config, "load", edit_then_load)
    assert grant.main(["add", "pr-management-shepherd:git-worktree-remove-batch"]) == grant.EXIT_REFUSED
    assert "changed while the grants were being added" in capsys.readouterr().err
    assert '"needs triage", "x"' in _policy(project).read_text()
    assert "git-worktree-remove-batch" not in _policy(project).read_text()
    assert copy.read_bytes() == before


def test_a_failed_approved_copy_write_restores_the_policy(
    project: Path,
    approved: Path,
    catalogue: grant.Catalogue,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    copy = _approve(project, approved)
    before = copy.read_bytes()

    def full_disk(_target: Path, _data: bytes) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(grant, "write_approved", full_disk)
    assert grant.main(["add", "pr-management-shepherd:git-worktree-remove-batch"]) == grant.EXIT_REFUSED
    assert "No space left on device" in capsys.readouterr().err
    # Both files are as they were, so the policy is still approved and every entry point still acts.
    assert _policy(project).read_bytes() == before == copy.read_bytes()


def test_add_refuses_an_ungranted_pair_and_writes_nothing(
    project: Path, approved: Path, catalogue: grant.Catalogue, capsys: pytest.CaptureFixture[str]
) -> None:
    copy = _approve(project, approved)
    before = copy.read_bytes()
    code = grant.main(
        ["add", "pr-management-shepherd:git-worktree-remove-batch", "pr-management-shepherd:pr-close"]
    )
    assert code == grant.EXIT_REFUSED
    assert copy.read_bytes() == before == _policy(project).read_bytes()


def test_plan_lists_the_missing_grants_and_the_add_command(
    project: Path, catalogue: grant.Catalogue, capsys: pytest.CaptureFixture[str]
) -> None:
    assert grant.main(["plan", "--json"]) == grant.EXIT_OK
    report = json.loads(capsys.readouterr().out)
    assert {(m["caller"], m["op"]) for m in report["missing"]} == {
        ("pr-management-shepherd", "git-worktree-remove-batch"),
        ("pr-management-code-review", "pr-diff"),
    }
    assert report["conditional_callers"] == ["release-announce-draft"]
    assert report["command"].startswith("~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-grant add ")
    assert "pr-management-code-review:pr-diff" in report["command"]


def test_plan_with_nothing_missing(
    project: Path, catalogue: grant.Catalogue, capsys: pytest.CaptureFixture[str]
) -> None:
    grant.main(["plan", "--json"])
    command = json.loads(capsys.readouterr().out)["command"]
    pairs = command.split(" add ", 1)[1].split()
    new = grant.insert(_policy(project).read_bytes(), grant.parse_pairs(pairs))
    _policy(project).write_bytes(new)
    assert grant.main(["plan"]) == grant.EXIT_OK
    assert "every caller it declares has" in capsys.readouterr().out


def test_plan_finds_the_committed_policy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    catalogue: grant.Catalogue,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "checkout"
    policy = root / config.DEFAULT_RELATIVE_PATH
    policy.parent.mkdir(parents=True)
    (root / "scratch").mkdir(mode=0o700)
    policy.write_text(POLICY.format(workspace=root / "scratch"))
    monkeypatch.chdir(root)
    assert grant.main(["plan", "--json"]) == grant.EXIT_OK
    assert json.loads(capsys.readouterr().out)["policy"] == str(policy)


def _deny_opening_directory(monkeypatch: pytest.MonkeyPatch, denied: str) -> None:
    """Refuse to open ``denied`` as a directory relative to its parent, as the secure setup's
    macOS sandbox refuses the account home while allowing a checkout under it by full path."""
    real_open = os.open

    def fake_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if kwargs.get("dir_fd") is not None and path == denied and flags & os.O_DIRECTORY:
            raise PermissionError(errno.EPERM, "Operation not permitted", path)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", fake_open)


@pytest.mark.skipif(os.name == "nt", reason="the component walk is POSIX-only")
def test_plan_reads_the_policy_under_a_directory_the_sandbox_will_not_open(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    catalogue: grant.Catalogue,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "home" / "checkout"
    policy = root / config.DEFAULT_RELATIVE_PATH
    policy.parent.mkdir(parents=True)
    (root / "scratch").mkdir(mode=0o700)
    policy.write_text(POLICY.format(workspace=root / "scratch"))
    monkeypatch.chdir(root)
    _deny_opening_directory(monkeypatch, "home")
    # The strict reader every write and approval uses still cannot get there.
    with pytest.raises(PermissionError):
        policy_source.read_regular_file(policy)
    assert grant.main(["plan", "--json"]) == grant.EXIT_OK
    report = json.loads(capsys.readouterr().out)
    assert report["policy"] == str(policy)
    assert ("pr-management-code-review", "pr-diff") in {(m["caller"], m["op"]) for m in report["missing"]}


@pytest.mark.skipif(os.name == "nt", reason="the component walk is POSIX-only")
def test_the_advisory_read_reaches_a_file_under_a_directory_the_walk_cannot_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "home" / "checkout" / "policy.toml"
    target.parent.mkdir(parents=True)
    target.write_text("[callers]\n")
    _deny_opening_directory(monkeypatch, "home")
    with pytest.raises(PermissionError):
        policy_source.read_regular_file(target)
    assert policy_source.advisory_read(target) == b"[callers]\n"


def test_plan_discovers_with_the_advisory_read_and_add_with_the_strict_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, catalogue: grant.Catalogue
) -> None:
    policy = tmp_path / "policy.toml"
    policy.write_text(POLICY.format(workspace=tmp_path))
    readers: list[Any] = []

    def discover(_base: Path, *, reader: Any) -> tuple[Path, bytes]:
        readers.append(reader)
        return policy, policy.read_bytes()

    monkeypatch.setattr(config, "_discover_optional", discover)
    monkeypatch.chdir(tmp_path)
    assert grant.main(["plan", "--json"]) == grant.EXIT_OK
    grant._locate(tmp_path)
    assert readers == [policy_source.advisory_read, policy_source.read_regular_file]


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_the_advisory_read_still_refuses_a_symlinked_policy(tmp_path: Path) -> None:
    real = tmp_path / "elsewhere.toml"
    real.write_text("[callers]\n")
    link = tmp_path / "config.toml"
    link.symlink_to(real)
    with pytest.raises(policy_source.TamperedPath):
        policy_source.advisory_read(link)
    assert policy_source.advisory_read(tmp_path / "missing.toml") is None
