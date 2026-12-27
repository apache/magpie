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

"""Tests for ``gh-signed-commit.py``.

What can go wrong silently in CI: a message split the wrong way produces a
commit whose body is in its subject, a missed path or file mode gives a commit
that is not the working tree, and a payload missing ``expectedHeadOid``
overwrites a concurrent push. The Git API route runs against a stand-in for
GitHub that builds its trees with real git, so the tree ids are real.

The script's filename is hyphenated, which is not an importable module name, so
it is loaded through ``importlib.util``.
"""

import base64
import importlib.util
import os
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "gh-signed-commit.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gh_signed_commit", _SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load()


# --- message splitting --------------------------------------------------------


def test_headline_and_body_split_on_the_blank_line() -> None:
    headline, body = mod.split_message("chore: bump\n\nWhy it moved.\n\nGenerated-by: X\n")
    assert headline == "chore: bump"
    assert body == "Why it moved.\n\nGenerated-by: X"


def test_a_subject_only_message_has_an_empty_body() -> None:
    headline, body = mod.split_message("chore: bump\n")
    assert headline == "chore: bump"
    assert body == ""


def test_an_empty_message_is_refused() -> None:
    with pytest.raises(mod.CommitError):
        mod.split_message("\n  \n")


# --- working tree changes -----------------------------------------------------


def _git(root: Path, *args: str, index: Path | None = None, stdin: bytes | None = None) -> str:
    env = os.environ | ({"GIT_INDEX_FILE": str(index)} if index else {})
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    done = subprocess.run(
        ["git", *identity, *args], cwd=root, env=env, input=stdin, capture_output=True, check=True
    )
    return done.stdout.decode().strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    for name in ("plain.txt", "gone.txt", "before.txt", "tool.sh"):
        (root / name).write_text(f"{name}\n", encoding="utf-8", newline="\n")
    (root / "tool.sh").chmod(0o755)
    (root / ".gitignore").write_text("*.pyc\n", encoding="utf-8", newline="\n")
    _git(root, "add", "--all")
    _git(root, "commit", "-q", "-m", "base")
    return root


def _modes(changes: list) -> dict[str, tuple[str, str]]:
    return {c.path: (c.old_mode, c.new_mode) for c in changes}


def test_every_kind_of_change_is_collected_with_its_mode(repo: Path) -> None:
    (repo / "plain.txt").write_text("edited\n", encoding="utf-8", newline="\n")
    (repo / "gone.txt").unlink()
    (repo / "before.txt").rename(repo / "after.txt")
    (repo / "tool.sh").write_text("edited\n", encoding="utf-8", newline="\n")
    nested = repo / "new dir" / "scripts"
    nested.mkdir(parents=True)
    (nested / "run").write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
    (nested / "run").chmod(0o755)
    (nested / "ignored.pyc").write_bytes(b"\x00")
    (repo / "link").symlink_to("new dir")

    _, changes = mod.collect_changes(repo)

    assert _modes(changes) == {
        "plain.txt": ("100644", "100644"),
        "gone.txt": ("100644", "000000"),
        "before.txt": ("100644", "000000"),
        "after.txt": ("000000", "100644"),
        "tool.sh": ("100755", "100755"),
        "new dir/scripts/run": ("000000", "100755"),
        "link": ("000000", "120000"),
    }


def test_a_staged_pick_is_collected_and_the_index_is_left_alone(repo: Path) -> None:
    """`cherry-pick --no-commit` leaves the change staged."""
    (repo / "new.sh").write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
    (repo / "new.sh").chmod(0o755)
    _git(repo, "add", "new.sh")
    before = _git(repo, "status", "--porcelain")
    tree, changes = mod.collect_changes(repo)
    assert _modes(changes) == {"new.sh": ("000000", "100755")}
    assert tree == _git(repo, "write-tree")
    assert _git(repo, "status", "--porcelain") == before


def test_a_clean_tree_has_no_changes(repo: Path) -> None:
    assert mod.collect_changes(repo) == (_git(repo, "rev-parse", "HEAD^{tree}"), [])


def test_a_nested_repository_is_refused(repo: Path) -> None:
    nested = repo / "nested"
    nested.mkdir()
    _git(nested, "init", "-q")
    _git(nested, "commit", "-q", "--allow-empty", "-m", "x")
    with pytest.raises(mod.CommitError, match="nested repository"):
        mod.collect_changes(repo)


@pytest.mark.parametrize(
    ("old", "new", "kept"),
    [
        ("000000", "100644", True),
        ("100644", "100644", True),
        ("100755", "100755", True),
        ("100755", "000000", True),
        ("120000", "000000", True),
        ("000000", "100755", False),
        ("100644", "100755", False),
        ("100755", "100644", False),
        ("000000", "120000", False),
        ("120000", "120000", False),
        ("120000", "100644", False),
    ],
)
def test_which_modes_the_mutation_keeps(old: str, new: str, kept: bool) -> None:
    assert mod.mutation_keeps_mode(mod.Change("x", old, new, "")) is kept


# --- the two routes -----------------------------------------------------------


class GitHub:
    """Answers the helper's API calls, building trees in the repository with git."""

    def __init__(self, root: Path, *, drop_modes: bool = False, verified: bool = True) -> None:
        self.root = root
        self.drop_modes = drop_modes
        self.verified = verified
        self.calls: list[str] = []
        self.commit: dict = {}
        self.ref: dict = {}

    def _tree(self, base: str, entries: list[dict]) -> str:
        index = self.root.parent / "github-index"
        _git(self.root, "read-tree", base, index=index)
        for entry in entries:
            if entry.get("sha", "") is None:
                _git(self.root, "update-index", "--force-remove", entry["path"], index=index)
                continue
            sha = entry.get("sha") or _git(
                self.root, "hash-object", "-w", "--stdin", stdin=entry["content"].encode()
            )
            mode = "100644" if self.drop_modes else entry["mode"]
            _git(
                self.root,
                "update-index",
                "--add",
                "--cacheinfo",
                f"{mode},{sha},{entry['path']}",
                index=index,
            )
        return _git(self.root, "write-tree", index=index)

    def __call__(self, endpoint: str, payload: dict, *, method: str = "POST") -> dict:
        self.calls.append(f"{method} {endpoint}")
        if endpoint == "graphql":
            changes = payload["variables"]["input"]["fileChanges"]
            entries: list[dict] = [{"path": d["path"], "sha": None} for d in changes.get("deletions", [])]
            for addition in changes.get("additions", []):
                known = _git(self.root, "ls-tree", "HEAD", "--", addition["path"])
                content = base64.b64decode(addition["contents"]).decode()
                entries.append({"path": addition["path"], "mode": known[:6] or "100644", "content": content})
            commit = {"url": "https://example.invalid/c", "tree": {"oid": self._tree("HEAD", entries)}}
            return {"data": {"createCommitOnBranch": {"commit": commit}}}
        if endpoint.endswith("/git/blobs"):
            content = base64.b64decode(payload["content"])
            return {"sha": _git(self.root, "hash-object", "-w", "--stdin", stdin=content)}
        if endpoint.endswith("/git/trees"):
            return {"sha": self._tree(payload["base_tree"], payload["tree"])}
        if endpoint.endswith("/git/commits"):
            self.commit = payload
            verification = {"verified": self.verified, "reason": "valid" if self.verified else "unsigned"}
            return {"sha": "c0ffee", "html_url": "https://example.invalid/c", "verification": verification}
        self.ref = payload
        return {}


def _commit(repo: Path, github: GitHub, monkeypatch: pytest.MonkeyPatch, head: str = "") -> int:
    message = repo.parent / "message.txt"
    message.write_text("subject\n\nbody\n", encoding="utf-8", newline="\n")
    monkeypatch.chdir(repo)
    monkeypatch.setattr(mod, "_api", github)
    head = head or _git(repo, "rev-parse", "HEAD")
    return mod.main(
        ["--branch", "b", "--repo", "o/r", "--message-file", str(message), "--expected-head-oid", head]
    )


def test_plain_changes_go_through_the_mutation(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (repo / "tool.sh").write_text("edited\n", encoding="utf-8", newline="\n")
    (repo / "gone.txt").unlink()
    (repo / "new.txt").write_text("new\n", encoding="utf-8", newline="\n")
    github = GitHub(repo)
    assert _commit(repo, github, monkeypatch) == 0
    assert github.calls == ["POST graphql"]


def test_a_new_executable_keeps_its_mode(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (repo / "run").write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
    (repo / "run").chmod(0o755)
    (repo / "plain.txt").chmod(0o755)
    (repo / "gone.txt").unlink()
    (repo / "link").symlink_to("run")
    (repo / "image.bin").write_bytes(b"\xff\x00\xfe")
    github = GitHub(repo)
    head = _git(repo, "rev-parse", "HEAD")

    assert _commit(repo, github, monkeypatch) == 0

    assert [call.rsplit("/", 1)[-1] for call in github.calls] == ["blobs", "trees", "commits", "b"]
    assert github.calls[-1] == "PATCH repos/o/r/git/refs/heads/b"
    assert github.commit["message"] == "subject\n\nbody"
    assert github.commit["parents"] == [head]
    assert not {"author", "committer"} & github.commit.keys()
    assert github.ref == {"sha": "c0ffee", "force": False}
    listed = _git(repo, "ls-tree", "-r", github.commit["tree"]).splitlines()
    modes = {line.split("\t")[1]: line[:6] for line in listed}
    assert modes["run"] == modes["plain.txt"] == modes["tool.sh"] == "100755"
    assert modes["link"] == "120000"
    assert modes["image.bin"] == "100644"
    assert "gone.txt" not in modes


@pytest.mark.parametrize(
    ("options", "error"),
    [({"drop_modes": True}, "but the working tree is"), ({"verified": False}, "did not sign")],
)
def test_a_wrong_commit_never_reaches_the_branch(
    repo: Path, monkeypatch: pytest.MonkeyPatch, options: dict[str, bool], error: str
) -> None:
    (repo / "run").write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
    (repo / "run").chmod(0o755)
    github = GitHub(repo, **options)
    with pytest.raises(mod.CommitError, match=error):
        _commit(repo, github, monkeypatch)
    assert github.ref == {}


def test_a_tree_the_mutation_got_wrong_is_reported(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (repo / "tool.sh").write_text("edited\n", encoding="utf-8", newline="\n")
    with pytest.raises(mod.CommitError, match="but the working tree is"):
        _commit(repo, GitHub(repo, drop_modes=True), monkeypatch)


def test_a_branch_at_another_commit_is_refused(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (repo / "plain.txt").write_text("edited\n", encoding="utf-8", newline="\n")
    github = GitHub(repo)
    with pytest.raises(mod.CommitError, match="is checked out"):
        _commit(repo, github, monkeypatch, head="0" * 40)
    assert github.calls == []


# --- payload ------------------------------------------------------------------


def test_payload_pins_the_expected_head_and_encodes_contents() -> None:
    payload = mod.build_payload(
        repo="apache/magpie",
        branch="chore/bump",
        expected_head_oid="deadbeef",
        headline="chore: bump",
        body="Why.",
        additions=[("pyproject.toml", b'version = "0.2.0"\n')],
        deletions=["old.json"],
    )
    variables = payload["variables"]["input"]
    assert variables["expectedHeadOid"] == "deadbeef"
    assert variables["branch"] == {
        "repositoryNameWithOwner": "apache/magpie",
        "branchName": "chore/bump",
    }
    assert variables["message"] == {"headline": "chore: bump", "body": "Why."}
    addition = variables["fileChanges"]["additions"][0]
    assert addition["path"] == "pyproject.toml"
    assert base64.b64decode(addition["contents"]) == b'version = "0.2.0"\n'
    assert variables["fileChanges"]["deletions"] == [{"path": "old.json"}]


def test_payload_omits_empty_change_kinds() -> None:
    payload = mod.build_payload(
        repo="apache/magpie",
        branch="b",
        expected_head_oid="sha",
        headline="h",
        body="",
        additions=[("a.json", b"{}")],
        deletions=[],
    )
    assert "deletions" not in payload["variables"]["input"]["fileChanges"]


def test_an_empty_changeset_is_refused() -> None:
    """A mutation with no file changes creates an empty commit on the branch."""
    with pytest.raises(mod.CommitError):
        mod.build_payload(
            repo="apache/magpie",
            branch="b",
            expected_head_oid="sha",
            headline="h",
            body="",
            additions=[],
            deletions=[],
        )
