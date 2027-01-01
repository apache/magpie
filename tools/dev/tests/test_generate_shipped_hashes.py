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

"""Tests for ``generate-shipped-hashes.py``.

The manifest is what lets the upgrade refresh an older shipped script copy
without git history, so the failures worth catching are a release whose files
are missing from it (the copy then reads as local edits) and a hash that does
not match what a user's ``shasum`` prints for the copy."""

import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "generate-shipped-hashes.py"
REPO_ROOT = Path(__file__).resolve().parents[3]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("generate_shipped_hashes", _SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load()

INVENTORY = """\
# What to diff against what

## Plain content diffs

| user-scope copy | framework source |
|---|---|
| `~/.claude/scripts/a.sh` | `tools/agent-isolation/` |
| `~/.claude/scripts/b.sh`, with `b-window.py` | `tools/agent-isolation/` |
| `~/.claude/agents/g.md` (install Step V.2) | `tools/agent-isolation/agents/g.md` |

## The four that are not a plain content diff

| `~/.claude/scripts/other.sh` | `tools/agent-isolation/other.sh` |
"""

SOURCES = [
    "tools/agent-isolation/a.sh",
    "tools/agent-isolation/agents/g.md",
    "tools/agent-isolation/b-window.py",
    "tools/agent-isolation/b.sh",
]


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    # Keep the developer's global config (signing, hooks, default branch) out.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _write(root, mod.INVENTORY, INVENTORY)
    return root


def _git(root: Path, *args: str) -> str:
    env_args = ["-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false"]
    out = subprocess.run(
        ["git", "-C", str(root), *env_args, *args], capture_output=True, check=True, text=True
    )
    return out.stdout


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _commit(root: Path, tag: str | None = None, **files: str) -> None:
    for rel, text in files.items():
        _write(root, rel, text)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "--allow-empty", "-m", "change")
    if tag:
        _git(root, "tag", tag)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _history(root: Path) -> None:
    """0.1.0 ships a.sh v1; 0.2.0 ships a.sh v2 and b.sh; the rc and later commits are not releases."""
    _commit(root, "0.1.0", **{"tools/agent-isolation/a.sh": "v1\n"})
    _commit(root, "0.2.0-rc1", **{"tools/agent-isolation/a.sh": "v2-rc\n"})
    _commit(root, "0.2.0", **{"tools/agent-isolation/a.sh": "v2\n", "tools/agent-isolation/b.sh": "b1\n"})
    _commit(root, "0.2.1")  # nothing changed: same hashes, a second release beside each
    _commit(root, None, **{"tools/agent-isolation/a.sh": "v3-dev\n"})


def _manifest(root: Path) -> dict:
    return json.loads((root / mod.MANIFEST).read_text())


def test_inventory_sources_reads_the_plain_content_table_only():
    assert mod.inventory_sources(INVENTORY) == SOURCES


def test_release_tags_skip_candidates_and_sort_by_version(repo):
    for tag in ("0.10.0", "0.9.0", "0.9.0-rc1", "cc-rc1"):
        _commit(repo, tag)
    assert mod.release_tags(repo) == ["0.9.0", "0.10.0"]


def test_generator_round_trip_over_release_tags(repo):
    _history(repo)
    assert mod.main(["--repo", str(repo)]) == 0
    manifest = _manifest(repo)
    assert manifest["releases"] == ["0.1.0", "0.2.0", "0.2.1"]
    assert manifest["sources"] == {
        "tools/agent-isolation/a.sh": [
            {"sha256": _sha("v1\n"), "releases": ["0.1.0"]},
            {"sha256": _sha("v2\n"), "releases": ["0.2.0", "0.2.1"]},
        ],
        "tools/agent-isolation/agents/g.md": [],
        "tools/agent-isolation/b-window.py": [],
        "tools/agent-isolation/b.sh": [{"sha256": _sha("b1\n"), "releases": ["0.2.0", "0.2.1"]}],
    }
    before = (repo / mod.MANIFEST).read_text()
    assert mod.main(["--repo", str(repo), "--check"]) == 0
    assert mod.main(["--repo", str(repo)]) == 0
    assert (repo / mod.MANIFEST).read_text() == before


def test_check_fails_when_a_released_blob_is_missing(repo, capsys):
    _history(repo)
    mod.main(["--repo", str(repo)])
    manifest = _manifest(repo)
    manifest["sources"]["tools/agent-isolation/b.sh"] = []
    (repo / mod.MANIFEST).write_text(mod.render(manifest))
    assert mod.main(["--repo", str(repo), "--check"]) == 1
    err = capsys.readouterr().err
    assert "tools/agent-isolation/b.sh: its 0.2.0 version" in err
    assert "tools/agent-isolation/b.sh: its 0.2.1 version" in err


def test_check_fails_when_a_recorded_hash_differs(repo, capsys):
    _history(repo)
    mod.main(["--repo", str(repo)])
    manifest = _manifest(repo)
    manifest["sources"]["tools/agent-isolation/a.sh"][0]["sha256"] = _sha("edited\n")
    (repo / mod.MANIFEST).write_text(mod.render(manifest))
    assert mod.main(["--repo", str(repo), "--check"]) == 1
    assert "recorded for 0.1.0 as" in capsys.readouterr().err


def test_check_fails_after_a_new_release_tag_until_regenerated(repo, capsys):
    _history(repo)
    mod.main(["--repo", str(repo)])
    _commit(repo, "0.3.0")
    assert mod.main(["--repo", str(repo), "--check"]) == 1
    assert "release 0.3.0 is not in the manifest" in capsys.readouterr().err
    mod.main(["--repo", str(repo)])
    assert mod.main(["--repo", str(repo), "--check"]) == 0
    assert _manifest(repo)["sources"]["tools/agent-isolation/a.sh"][-1] == {
        "sha256": _sha("v3-dev\n"),
        "releases": ["0.3.0"],
    }


def test_check_fails_when_an_inventoried_source_is_not_listed(repo, capsys):
    _history(repo)
    mod.main(["--repo", str(repo)])
    _write(
        repo,
        mod.INVENTORY,
        INVENTORY.replace("| `tools/agent-isolation/agents/g.md` |", "| `tools/x/g.md` |"),
    )
    assert mod.main(["--repo", str(repo), "--check"]) == 1
    err = capsys.readouterr().err
    assert "tools/x/g.md: inventoried but not in the manifest" in err
    assert "tools/agent-isolation/agents/g.md: in the manifest but no longer inventoried" in err


def test_a_clone_without_tags_checks_the_source_list_only(repo, capsys):
    _history(repo)
    mod.main(["--repo", str(repo)])
    for tag in ("0.1.0", "0.2.0-rc1", "0.2.0", "0.2.1"):
        _git(repo, "tag", "-d", tag)
    assert mod.main(["--repo", str(repo), "--check"]) == 0
    err = capsys.readouterr().err
    assert "no release tag in this clone" in err
    assert "release 0.1.0 has no local tag" in err


def test_writing_refuses_to_drop_a_release_whose_tag_is_absent(repo, capsys):
    _history(repo)
    mod.main(["--repo", str(repo)])
    before = (repo / mod.MANIFEST).read_text()
    _git(repo, "tag", "-d", "0.1.0")
    assert mod.main(["--repo", str(repo)]) == 1
    assert "releases with no local tag: 0.1.0" in capsys.readouterr().err
    assert (repo / mod.MANIFEST).read_text() == before


def _failing_git(real, failing: str):
    """A `_git` that reports a read failure for every `git <failing>` call, as a failed lazy fetch does."""

    def fake(repo, *args, check=True):
        if args and args[0] == failing:
            return subprocess.CompletedProcess(["git", *args], 128, b"", b"fatal: could not fetch object\n")
        return real(repo, *args, check=check)

    return fake


@pytest.mark.parametrize("failing", ["cat-file", "ls-tree", "tag"])
def test_a_git_read_failure_aborts_instead_of_dropping_hashes(repo, capsys, monkeypatch, failing):
    _history(repo)
    mod.main(["--repo", str(repo)])
    before = (repo / mod.MANIFEST).read_text()
    monkeypatch.setattr(mod, "_git", _failing_git(mod._git, failing))
    assert mod.main(["--repo", str(repo), "--check"]) == 1
    assert "could not fetch object" in capsys.readouterr().err
    assert mod.main(["--repo", str(repo)]) == 1
    assert "could not fetch object" in capsys.readouterr().err
    assert (repo / mod.MANIFEST).read_text() == before


def test_a_file_absent_at_a_tag_is_recorded_as_absent(repo):
    _history(repo)
    digest = mod.blob_sha256(repo, "refs/tags/0.1.0", "tools/agent-isolation/no-such-file.sh")
    assert digest is None


def test_a_failed_write_leaves_the_previous_manifest_whole(repo, monkeypatch):
    _history(repo)
    mod.main(["--repo", str(repo)])
    before = (repo / mod.MANIFEST).read_text()
    _commit(repo, "0.3.0")

    def fail(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(mod.os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        mod.main(["--repo", str(repo)])
    assert (repo / mod.MANIFEST).read_text() == before
    assert not [p.name for p in (repo / mod.MANIFEST).parent.iterdir() if p.name.endswith(".tmp")]


def test_the_manifest_is_written_through_a_rename(repo, monkeypatch):
    _history(repo)
    renames = []
    real = mod.os.replace

    def spy(src, dst):
        renames.append((Path(src).parent, Path(dst)))
        real(src, dst)

    monkeypatch.setattr(mod.os, "replace", spy)
    assert mod.main(["--repo", str(repo)]) == 0
    target = repo / mod.MANIFEST
    assert renames == [(target.parent, target)]
    assert mod.main(["--repo", str(repo), "--check"]) == 0


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("{not json", "cannot be read as JSON"),
        ("[]", "the top level is not an object"),
        ('{"releases": ["latest"], "sources": {}}', "`releases` is not a list"),
        ('{"releases": [], "sources": []}', "`sources` is not an object"),
        (
            '{"releases": [], "sources": {"a.sh": [{"sha256": "x", "releases": []}]}}',
            "not {sha256, releases}",
        ),
        (
            '{"releases": [], "sources": {"a.sh": [{"sha256": "' + "a" * 64 + '", "releases": ["latest"]}]}}',
            "not {sha256, releases}",
        ),
    ],
)
@pytest.mark.parametrize("check", [True, False])
def test_a_damaged_manifest_is_a_clean_error(repo, capsys, text, message, check):
    _history(repo)
    _write(repo, mod.MANIFEST, text)
    args = ["--repo", str(repo), *(["--check"] if check else [])]
    assert mod.main(args) == 1
    err = capsys.readouterr().err
    assert message in err
    assert "Traceback" not in err
    assert (repo / mod.MANIFEST).read_text() == text


def test_classification_matches_what_shasum_reads_from_a_copy(repo):
    _history(repo)
    mod.main(["--repo", str(repo)])
    manifest = _manifest(repo)
    a = "tools/agent-isolation/a.sh"
    # Copies installed from 0.1.0 and from 0.2.x: older shipped versions.
    assert mod.releases_for(manifest, a, b"v1\n") == ["0.1.0"]
    assert mod.releases_for(manifest, a, b"v2\n") == ["0.2.0", "0.2.1"]
    # The current source, a commit between releases and a local edit are not listed.
    assert mod.releases_for(manifest, a, b"v3-dev\n") == []
    assert mod.releases_for(manifest, a, b"v2-rc\n") == []
    assert mod.releases_for(manifest, a, b"v2\n# my tweak\n") == []
    # A hash counts only under its own source.
    assert mod.releases_for(manifest, "tools/agent-isolation/b.sh", b"v1\n") == []


@pytest.mark.repo_docs
def test_the_committed_manifest_lists_every_inventoried_source():
    inventory = (REPO_ROOT / mod.INVENTORY).read_text(encoding="utf-8")
    manifest = json.loads((REPO_ROOT / mod.MANIFEST).read_text(encoding="utf-8"))
    assert sorted(manifest["sources"]) == mod.inventory_sources(inventory)
    assert manifest["releases"], "the manifest lists no release"
