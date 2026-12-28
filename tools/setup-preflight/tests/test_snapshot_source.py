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

"""Where a committed lock may fetch a snapshot from without a question."""

import json
import subprocess
from pathlib import Path

import pytest

from setup_preflight.snapshot_source import main, official

from .conftest import write_lock

TAG = "method: git-tag\nurl:    {url}\nref:    v1.0.0\ncommit: 1111111111111111111111111111111111111111\n"
ZIP = "method: svn-zip\nurl:    {url}\nref:    1.0.0\nsha512: abc123\n"
REPOSITORY = "https://github.com/apache/magpie.git"
RELEASES = "https://dist.apache.org/repos/dist/release/magpie/1.0.0/"


def _codes(root: Path, capsys: pytest.CaptureFixture[str]) -> list[str]:
    status = main(["--project-root", str(root)])
    report = json.loads(capsys.readouterr().out)
    assert status == (0 if report["ok"] else 3)
    assert report["ok"] == (not report["findings"])
    return [finding["code"] for finding in report["findings"]]


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    root = tmp_path / "repository"
    root.mkdir()
    subprocess.run(["git", "init", "--quiet", str(root)], check=True)
    return root


def _snapshot(root: Path) -> None:
    (root / ".apache-magpie").mkdir()
    (root / ".apache-magpie" / "README.md").write_text("x", encoding="utf-8")


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/apache/magpie",
        REPOSITORY,
        "https://github.com/Apache/Magpie/",
        "git@github.com:apache/magpie.git",
        "ssh://git@github.com/apache/magpie.git",
    ],
)
def test_the_official_repository_is_fetched_without_a_question(url: str) -> None:
    assert official("git-tag", url)
    assert official("git-branch", url)
    assert not official("svn-zip", url)


@pytest.mark.parametrize(
    "url",
    [
        RELEASES,
        "https://dist.apache.org/repos/dist/release/magpie",
        "https://downloads.apache.org/magpie/1.0.0/apache-magpie-1.0.0-source.zip",
        "https://archive.apache.org/dist/magpie/1.0.0/",
    ],
)
def test_the_official_release_area_is_fetched_without_a_question(url: str) -> None:
    assert official("svn-zip", url)
    assert not official("git-tag", url)


@pytest.mark.parametrize("method", ["git-tag", "git-branch", "svn-zip"])
@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "apache/magpie",
        "http://github.com/apache/magpie",
        "https://github.com/someone/magpie",
        "https://g\u0131thub.com/apache/magpie",
        "https://G\u0130THUB.com/apache/magpie",
        "https://github.com/apache/magp\u0131e",
        "https://github.com/apache/magpie-fork",
        "https://github.com/apache/magpie/../../someone/magpie",
        "https://github.com.example.org/apache/magpie",
        "https://github.com@example.org/apache/magpie",
        "https://user@github.com/apache/magpie",
        "https://example.org/https://github.com/apache/magpie",
        "https://github.com/apache/magpie\n--upload-pack=x",
        "ext::sh -c x",
        "--upload-pack=x",
        "https://dist.apache.org/repos/dist/release/magpie/../other/",
        "https://dist.apache.org/repos/dist/release/magpie-other/",
        "https://dist.apache.org/repos/dist/dev/magpie/1.0.0/",
        "https://downloads.apache.org/magpie/%2e%2e/other/",
        "https://downloads.apache.org/magpie?x=1",
    ],
)
def test_any_other_source_is_not_official(method: str, url: str | None) -> None:
    assert not official(method, url)


def test_an_official_lock_with_no_snapshot_passes(repository: Path, capsys) -> None:
    write_lock(repository, TAG.format(url=REPOSITORY))
    assert _codes(repository, capsys) == []
    write_lock(repository, ZIP.format(url=RELEASES))
    assert _codes(repository, capsys) == []


def test_another_source_is_confirmed_first(repository: Path, capsys) -> None:
    write_lock(repository, TAG.format(url="https://github.com/someone/magpie"))
    assert _codes(repository, capsys) == ["other-source"]


@pytest.mark.parametrize("ref", ["--upload-pack=x", "-b", "v1 x", "$(x)"])
def test_a_ref_that_is_no_name_stops(repository: Path, capsys, ref: str) -> None:
    write_lock(repository, TAG.format(url=REPOSITORY).replace("v1.0.0", ref))
    assert _codes(repository, capsys) == ["bad-ref"]


@pytest.mark.parametrize("lock", [TAG.format(url=REPOSITORY), ZIP.format(url=RELEASES)])
def test_a_snapshot_the_repository_tracks_is_never_used(repository: Path, capsys, lock: str) -> None:
    write_lock(repository, lock)
    _snapshot(repository)
    subprocess.run(["git", "-C", str(repository), "add", "-f", ".apache-magpie"], check=True)
    assert _codes(repository, capsys) == ["committed-snapshot"]


def test_a_tracked_snapshot_is_found_in_any_case(repository: Path, capsys) -> None:
    write_lock(repository, TAG.format(url=REPOSITORY))
    (repository / ".Apache-Magpie").mkdir()
    (repository / ".Apache-Magpie" / "README.md").write_text("x", encoding="utf-8")
    subprocess.run(["git", "-C", str(repository), "add", "-f", ".Apache-Magpie"], check=True)
    assert _codes(repository, capsys) == ["committed-snapshot"]


def test_a_snapshot_that_is_a_symlink_is_never_used(repository: Path, capsys, tmp_path: Path) -> None:
    write_lock(repository, TAG.format(url=REPOSITORY))
    (tmp_path / "elsewhere").mkdir()
    (repository / ".apache-magpie").symlink_to(tmp_path / "elsewhere")
    assert _codes(repository, capsys) == ["committed-snapshot"]


def test_an_existing_snapshot_is_reused_only_where_it_can_be_compared(repository: Path, capsys) -> None:
    _snapshot(repository)
    write_lock(repository, TAG.format(url=REPOSITORY))
    assert _codes(repository, capsys) == []
    write_lock(repository, ZIP.format(url=RELEASES))
    assert _codes(repository, capsys) == ["unchecked-snapshot"]


@pytest.mark.parametrize("lock", [TAG.format(url=REPOSITORY), ZIP.format(url=RELEASES)])
def test_outside_a_git_repository_no_existing_snapshot_is_reused(tmp_path: Path, capsys, lock: str) -> None:
    write_lock(tmp_path, lock)
    assert _codes(tmp_path, capsys) == []
    _snapshot(tmp_path)
    assert _codes(tmp_path, capsys) == ["unchecked-snapshot"]


def test_git_that_cannot_answer_stops(repository: Path, capsys) -> None:
    write_lock(repository, TAG.format(url=REPOSITORY))
    (repository / ".git" / "HEAD").write_text("broken", encoding="utf-8")
    assert _codes(repository, capsys) == ["unknown-snapshot"]


def test_a_marketplace_floor_has_no_snapshot_to_check(repository: Path, capsys) -> None:
    write_lock(repository, "method: marketplace\nurl: apache/magpie\nmin_version: 0.2.0\n")
    assert _codes(repository, capsys) == []


@pytest.mark.parametrize("lock", [None, "nonsense\n"])
def test_a_missing_or_malformed_lock_stops(repository: Path, capsys, lock: str | None) -> None:
    if lock is not None:
        write_lock(repository, lock)
    assert main(["--project-root", str(repository)]) == 2
    assert capsys.readouterr().out == ""
