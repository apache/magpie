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

from magpie_vcs import (
    BACKENDS,
    FossilBackend,
    GitBackend,
    JujutsuBackend,
    MercurialBackend,
    PerforceBackend,
    SubversionBackend,
    VCSError,
    detect_backend,
    get_backend,
    main,
    probe,
)

# Tests shell out to `git` in temp repos. If the process inherits
# location-redirecting git env vars (e.g. when the suite runs inside a git
# pre-commit hook), git would operate on the outer repo instead. Strip them
# for the whole module so the fixture's own `git init` is unaffected; the tool
# itself does the same scrub at runtime (see _clean_env).
for _var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX"):
    os.environ.pop(_var, None)

git_required = pytest.mark.skipif(not GitBackend.is_available(), reason="git not installed")
# Looked up, not started: a program that is there but does not start fails its
# tests instead of skipping them (see test_an_installed_program_starts).
hg_required = pytest.mark.skipif(shutil.which("hg") is None, reason="hg not installed")
fossil_required = pytest.mark.skipif(shutil.which("fossil") is None, reason="fossil not installed")
jj_required = pytest.mark.skipif(shutil.which("jj") is None, reason="jj not installed")
svn_required = pytest.mark.skipif(
    not SubversionBackend.is_available() or shutil.which("svnadmin") is None,
    reason="svn 1.9+ / svnadmin not installed",
)


@pytest.mark.parametrize(
    "command",
    [
        pytest.param(["hg", "--version"], marks=hg_required, id="hg"),
        pytest.param(["fossil", "version"], marks=fossil_required, id="fossil"),
        pytest.param(["jj", "--version"], marks=jj_required, id="jj"),
    ],
)
def test_an_installed_program_starts(command: list[str]) -> None:
    """Shows why a program does not start; the backends only report it as unavailable."""
    done = subprocess.run(command, capture_output=True, check=False, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def _hg(repo: Path, *args: str) -> None:
    subprocess.run(["hg", *args], cwd=repo, check=True, capture_output=True)


def _jj(repo: Path, *args: str) -> None:
    subprocess.run(["jj", *args], cwd=repo, check=True, capture_output=True)


def _svn(cwd: Path, *args: str) -> None:
    subprocess.run(["svn", "--non-interactive", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "Tester")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "file.txt").write_text("hello\n")
    _git(repo, "add", "file.txt")
    _git(repo, "commit", "-q", "-m", "initial commit")
    return repo


@pytest.fixture
def hg_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo_hg"
    repo.mkdir()
    _hg(repo, "init")
    with open(repo / ".hg" / "hgrc", "w") as f:
        f.write("[ui]\nusername = Tester <t@example.com>\n")
    (repo / "file.txt").write_text("hello\n")
    _hg(repo, "add", "file.txt")
    _hg(repo, "commit", "-m", "initial commit")
    return repo


@pytest.fixture
def svn_wc(tmp_path: Path) -> Path:
    """A trunk working copy of a local repo with the standard trunk/branches/tags layout.

    History: r1 creates the layout, r2 (by ``alice``) adds file.txt, r3 (by ``bob``)
    adds other.txt — so ``file.txt`` is ``hello`` at r2 and the WC is at r3.
    """
    repos = tmp_path / "svnrepo"
    subprocess.run(["svnadmin", "create", str(repos)], check=True, capture_output=True)
    url = repos.as_uri()
    _svn(
        tmp_path, "mkdir", "--parents", "-m", "layout",
        f"{url}/proj/trunk", f"{url}/proj/branches", f"{url}/proj/tags",
    )  # fmt: skip
    wc = tmp_path / "wc"
    _svn(tmp_path, "checkout", f"{url}/proj/trunk", str(wc))
    (wc / "file.txt").write_text("hello\n")
    _svn(wc, "add", "file.txt")
    _svn(wc, "commit", "--username", "alice", "-m", "initial commit")
    (wc / "other.txt").write_text("other\n")
    _svn(wc, "add", "other.txt")
    _svn(wc, "commit", "--username", "bob", "-m", "add other.txt")
    _svn(wc, "update")
    return wc


@pytest.fixture
def jj_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    config = tmp_path / "jjconfig.toml"
    config.write_text('[user]\nname = "Tester"\nemail = "t@example.com"\n')
    monkeypatch.setenv("JJ_CONFIG", str(config))
    return config


@pytest.fixture
def jj_repo(tmp_path: Path, jj_config: Path) -> Path:
    repo = tmp_path / "repo_jj"
    subprocess.run(["jj", "git", "init", str(repo)], check=True, capture_output=True)
    (repo / "file.txt").write_text("hello\n")
    _jj(repo, "commit", "-m", "initial commit")
    return repo


# -- detection -------------------------------------------------------------


def test_detect_git(git_repo: Path) -> None:
    backend = detect_backend(git_repo)
    assert backend is not None
    assert backend.name == "git"
    assert backend.root == git_repo


def test_detect_marks_hg_svn_fossil(tmp_path: Path) -> None:
    (tmp_path / ".hg").mkdir()
    backend = detect_backend(tmp_path)
    assert isinstance(backend, MercurialBackend)

    svn = tmp_path / "svn_wc"
    svn.mkdir()
    (svn / ".svn").mkdir()
    assert isinstance(detect_backend(svn), SubversionBackend)

    fossil_dir = tmp_path / "fossil_wc"
    fossil_dir.mkdir()
    (fossil_dir / ".fslckout").touch()
    assert isinstance(detect_backend(fossil_dir), FossilBackend)

    fossil_dir2 = tmp_path / "fossil_wc_win"
    fossil_dir2.mkdir()
    (fossil_dir2 / "_FOSSIL_").touch()
    assert isinstance(detect_backend(fossil_dir2), FossilBackend)


def test_detect_none(tmp_path: Path) -> None:
    assert detect_backend(tmp_path) is None


def test_nested_innermost_wins(git_repo: Path) -> None:
    inner = git_repo / "inner"
    inner.mkdir()
    (inner / ".hg").mkdir()
    backend = detect_backend(inner)
    assert isinstance(backend, MercurialBackend)
    assert backend.root == inner


def test_get_backend_override(git_repo: Path) -> None:
    assert get_backend(git_repo, override="git").name == "git"
    with pytest.raises(VCSError, match="unknown backend"):
        get_backend(git_repo, override="bzr")


def test_get_backend_env(git_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAGPIE_VCS", "hg")
    assert get_backend(git_repo).name == "hg"


def test_get_backend_no_repo(tmp_path: Path) -> None:
    with pytest.raises(VCSError, match="no supported VCS"):
        get_backend(tmp_path)


# -- git backend operations ------------------------------------------------


@git_required
def test_git_clean_then_dirty(git_repo: Path) -> None:
    backend = GitBackend(git_repo)
    assert backend.is_clean()
    (git_repo / "file.txt").write_text("changed\n")
    assert not backend.is_clean()
    assert "file.txt" in backend.status()


@git_required
def test_git_branch_and_commit(git_repo: Path) -> None:
    backend = GitBackend(git_repo)
    assert backend.current_branch() == "main"
    backend.create_branch("fix/thing")
    assert backend.current_branch() == "fix/thing"
    (git_repo / "new.txt").write_text("x\n")
    backend.stage(["new.txt"])
    assert "new.txt" in backend.diff(cached=True)
    backend.commit("add new.txt")
    assert backend.is_clean()
    assert "add new.txt" in backend.log(max_count=1)


@git_required
def test_git_ignores_inherited_git_dir(git_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Simulate running inside an outer git context (e.g. a pre-commit hook):
    # the tool must resolve the repo from its cwd, not from $GIT_DIR.
    monkeypatch.setenv("GIT_DIR", str(git_repo.parent / "elsewhere" / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(git_repo.parent / "elsewhere" / "index"))
    backend = GitBackend(git_repo)
    assert backend.current_branch() == "main"
    assert backend.is_clean()


@git_required
def test_git_log_grep(git_repo: Path) -> None:
    backend = GitBackend(git_repo)
    assert "initial commit" in backend.log(grep="initial")
    assert backend.log(grep="nonexistent-token").strip() == ""


@git_required
def test_git_stage_nothing_rejected(git_repo: Path) -> None:
    with pytest.raises(VCSError, match="refusing to stage nothing"):
        GitBackend(git_repo).stage([])


@git_required
def test_git_reset_worktree(git_repo: Path) -> None:
    backend = GitBackend(git_repo)
    (git_repo / "file.txt").write_text("dirty\n")
    (git_repo / "untracked.txt").write_text("junk\n")
    backend.reset_worktree()
    assert backend.is_clean()
    assert not (git_repo / "untracked.txt").exists()
    assert (git_repo / "file.txt").read_text() == "hello\n"


@git_required
def test_git_cat(git_repo: Path) -> None:
    backend = GitBackend(git_repo)
    assert backend.cat("HEAD", "file.txt") == "hello\n"


# -- svn backend operations ------------------------------------------------


@svn_required
def test_svn_detect_from_subdir(svn_wc: Path) -> None:
    sub = svn_wc / "sub"
    sub.mkdir()
    backend = detect_backend(sub)
    assert isinstance(backend, SubversionBackend)
    assert backend.root == svn_wc
    assert backend.distributed is False  # centralized model flagged


@svn_required
def test_svn_clean_then_dirty(svn_wc: Path) -> None:
    backend = SubversionBackend(svn_wc)
    assert backend.is_clean()
    (svn_wc / "file.txt").write_text("changed\n")
    (svn_wc / "untracked.txt").write_text("u\n")
    status = backend.status()
    assert "M       file.txt" in status
    assert "?       untracked.txt" in status
    assert not backend.is_clean()


@svn_required
def test_svn_branch_switch_and_commit(svn_wc: Path) -> None:
    backend = SubversionBackend(svn_wc)
    assert backend.current_branch() == "trunk"
    backend.create_branch("feature")
    assert backend.current_branch() == "branches/feature"
    (svn_wc / "pkg").mkdir()
    (svn_wc / "pkg" / "new.txt").write_text("new\n")
    backend.stage(["pkg/new.txt"])  # unversioned parent dir is added too
    backend.commit("add new.txt")
    assert backend.is_clean()
    assert "add new.txt" in backend.log(max_count=1)
    backend.switch("trunk")
    assert backend.current_branch() == "trunk"
    assert not (svn_wc / "pkg").exists()
    backend.switch("feature")  # a name created by create_branch switches back
    assert (svn_wc / "pkg" / "new.txt").read_text() == "new\n"


@svn_required
def test_svn_stage_modified_and_deleted(svn_wc: Path) -> None:
    backend = SubversionBackend(svn_wc)
    (svn_wc / "file.txt").write_text("changed\n")
    (svn_wc / "other.txt").unlink()
    backend.stage(["file.txt", "other.txt"])  # versioned: no-op; gone from disk: scheduled delete
    assert backend.status().splitlines() == ["M       file.txt", "D       other.txt"]
    backend.commit("edit file.txt, drop other.txt")
    assert backend.is_clean()
    with pytest.raises(VCSError, match="refusing to stage nothing"):
        backend.stage([])


@svn_required
@pytest.mark.parametrize("name", ["", "..", ".", "../escape", "team/fix"])
def test_svn_create_branch_rejects_bad_names(svn_wc: Path, name: str) -> None:
    with pytest.raises(VCSError, match="invalid branch or ref name"):
        SubversionBackend(svn_wc).create_branch(name)
    assert SubversionBackend(svn_wc).current_branch() == "trunk"


@svn_required
def test_svn_branch_name_is_url_quoted(svn_wc: Path) -> None:
    backend = SubversionBackend(svn_wc)
    backend.create_branch("fix 1")
    assert backend._url().endswith("/branches/fix%201")
    assert backend.current_branch() == "branches/fix 1"  # decoded, not branches/fix%201
    branch = backend.current_branch()
    backend.switch("trunk")
    backend.switch(branch)  # branch output round-trips through switch
    assert backend._url().endswith("/branches/fix%201")
    backend.switch("trunk")
    backend.switch("fix 1")
    assert backend._url().endswith("/branches/fix%201")


def test_svn_too_old_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(SubversionBackend, "_version", staticmethod(lambda: (1, 8)))
    assert SubversionBackend.is_available() is False
    with pytest.raises(VCSError, match=r"svn 1\.8 is too old.*1\.9\+"):
        SubversionBackend(tmp_path).status()


@svn_required
def test_svn_layout_uses_rightmost_marker(tmp_path: Path) -> None:
    repos = tmp_path / "nested"
    subprocess.run(["svnadmin", "create", str(repos)], check=True, capture_output=True)
    url = repos.as_uri()
    _svn(
        tmp_path, "mkdir", "--parents", "-m", "layout",
        f"{url}/branches/projects/foo/trunk", f"{url}/branches/projects/foo/branches",
    )  # fmt: skip
    wc = tmp_path / "nestedwc"
    _svn(tmp_path, "checkout", f"{url}/branches/projects/foo/trunk", str(wc))
    backend = SubversionBackend(wc)
    assert backend.current_branch() == "trunk"
    backend.create_branch("fix")
    assert backend._url() == f"{url}/branches/projects/foo/branches/fix"


@svn_required
def test_svn_branch_named_trunk_is_a_branch(svn_wc: Path) -> None:
    backend = SubversionBackend(svn_wc)
    backend.create_branch("trunk")
    assert backend.current_branch() == "branches/trunk"
    backend.create_branch("fix")  # base stays .../proj, not .../proj/branches
    assert backend._url().endswith("/proj/branches/fix")


@svn_required
def test_svn_switch_rejects_nested_bare_name(svn_wc: Path) -> None:
    with pytest.raises(VCSError, match="one path segment"):
        SubversionBackend(svn_wc).switch("team/fix")


@svn_required
def test_svn_create_branch_outside_layout_rejected(tmp_path: Path) -> None:
    repos = tmp_path / "flat"
    subprocess.run(["svnadmin", "create", str(repos)], check=True, capture_output=True)
    wc = tmp_path / "flatwc"
    _svn(tmp_path, "checkout", repos.as_uri(), str(wc))
    backend = SubversionBackend(wc)
    assert backend.current_branch() == ""  # repository root, no line-of-work segment
    with pytest.raises(VCSError, match="trunk/branches/tags"):
        backend.create_branch("feature")


@svn_required
def test_svn_log_filters(svn_wc: Path) -> None:
    backend = SubversionBackend(svn_wc)
    assert backend.log().splitlines() == ["r3 add other.txt", "r2 initial commit", "r1 layout"]
    assert backend.log(max_count=1).splitlines() == ["r3 add other.txt"]
    assert backend.log(grep="initial").splitlines() == ["r2 initial commit"]
    assert backend.log(author="bob").splitlines() == ["r3 add other.txt"]
    assert backend.log(grep="other", author="alice") == ""
    assert backend.log(paths=["file.txt"]).splitlines() == ["r2 initial commit"]
    assert backend.log(paths=["file.txt", "other.txt"]).splitlines() == [
        "r3 add other.txt",
        "r2 initial commit",
    ]
    # max_count applies after filtering, not to the raw history window
    assert backend.log(max_count=1, author="alice").splitlines() == ["r2 initial commit"]
    assert backend.log(since="2000-01-01").splitlines()[0] == "r3 add other.txt"


@svn_required
@pytest.mark.parametrize("target", ["pkg", "."])
def test_svn_stage_directory_schedules_nested_deletions(svn_wc: Path, target: str) -> None:
    (svn_wc / "pkg").mkdir()
    (svn_wc / "pkg" / "a.txt").write_text("a\n")
    (svn_wc / "pkg" / "b.txt").write_text("b\n")
    _svn(svn_wc, "add", "pkg")
    _svn(svn_wc, "commit", "-m", "add pkg")
    _svn(svn_wc, "update")
    (svn_wc / "pkg" / "a.txt").unlink()
    (svn_wc / "pkg" / "new.txt").write_text("n\n")
    backend = SubversionBackend(svn_wc)
    backend.stage([target])
    assert sorted(backend.status().splitlines()) == ["A       pkg/new.txt", "D       pkg/a.txt"]
    backend.commit("rework pkg")
    assert backend.is_clean()


@svn_required
def test_svn_stage_keeps_dangling_versioned_symlink(svn_wc: Path) -> None:
    (svn_wc / "link").symlink_to("nowhere")  # dangling from the start
    _svn(svn_wc, "add", "link")
    _svn(svn_wc, "commit", "-m", "add dangling link")
    _svn(svn_wc, "update")
    backend = SubversionBackend(svn_wc)
    backend.stage(["link"])
    assert backend.status() == ""  # not scheduled for deletion
    assert (svn_wc / "link").is_symlink()


@svn_required
def test_svn_diff_base_takes_a_revision(svn_wc: Path) -> None:
    backend = SubversionBackend(svn_wc)
    (svn_wc / "file.txt").write_text("changed\n")
    assert "+changed" in backend.diff(base="HEAD")
    for name in ("trunk", "main", "branches/fix"):
        with pytest.raises(VCSError, match="takes a revision"):
            backend.diff(base=name)


@svn_required
def test_svn_diff_and_cat(svn_wc: Path) -> None:
    backend = SubversionBackend(svn_wc)
    (svn_wc / "file.txt").write_text("changed\n")
    working = backend.diff()
    assert "-hello" in working
    assert "+changed" in working
    assert "other.txt" not in working
    assert "+other" in backend.diff(base="2")  # r3 added other.txt after the base
    assert "file.txt" in backend.diff(paths=["file.txt"])
    with pytest.raises(VCSError, match="does not support staging area"):
        backend.diff(cached=True)
    assert backend.cat("2", "file.txt") == "hello\n"


@svn_required
def test_svn_cat_follows_branch_history(svn_wc: Path) -> None:
    backend = SubversionBackend(svn_wc)
    backend.create_branch("feature")  # r4: copy of trunk@3
    assert backend.cat("2", "file.txt") == "hello\n"  # pre-branch revision, via copy history
    (svn_wc / "file.txt").unlink()
    backend.stage(["file.txt"])
    backend.commit("drop file.txt")  # r5: gone from the working copy
    _svn(svn_wc, "update")
    assert backend.cat("4", "file.txt") == "hello\n"  # deleted path still resolves at an older rev
    assert backend.cat("2", "file.txt") == "hello\n"  # deleted on the branch, pre-branch revision


@svn_required
def test_svn_reset_worktree(svn_wc: Path) -> None:
    backend = SubversionBackend(svn_wc)
    _svn(svn_wc, "propset", "svn:ignore", "ignored.txt", ".")
    _svn(svn_wc, "commit", "-m", "ignore ignored.txt")
    _svn(svn_wc, "update")
    (svn_wc / "file.txt").write_text("changed\n")
    (svn_wc / "untracked.txt").write_text("u\n")
    (svn_wc / "ignored.txt").write_text("i\n")
    backend.reset_worktree()
    assert backend.is_clean()
    assert (svn_wc / "file.txt").read_text() == "hello\n"
    assert not (svn_wc / "untracked.txt").exists()
    assert (svn_wc / "ignored.txt").exists()  # ignored files are preserved, as with git clean -fd


@svn_required
def test_svn_fetch_leaves_wc_and_push_refuses(svn_wc: Path) -> None:
    backend = SubversionBackend(svn_wc)
    (svn_wc / "file.txt").write_text("changed\n")
    backend.fetch()
    assert (svn_wc / "file.txt").read_text() == "changed\n"
    with pytest.raises(VCSError, match="already published"):
        backend.push("origin", "trunk")


@svn_required
def test_svn_checkout_and_update(svn_wc: Path, tmp_path: Path) -> None:
    url = subprocess.run(
        ["svn", "info", "--show-item", "url"], cwd=svn_wc, check=True, capture_output=True, text=True
    ).stdout.strip()
    second = tmp_path / "second"
    assert main(["--backend", "svn", "-C", str(tmp_path), "checkout", url, "second"]) == 0
    assert (second / "file.txt").read_text() == "hello\n"
    (svn_wc / "file.txt").write_text("from the first copy\n")
    _svn(svn_wc, "commit", "-m", "change file.txt")
    assert main(["-C", str(second), "update"]) == 0
    assert (second / "file.txt").read_text() == "from the first copy\n"
    with pytest.raises(VCSError, match="already exists"):
        SubversionBackend.checkout(url, second)


# -- hg backend operations -------------------------------------------------


@hg_required
def test_hg_clean_then_dirty(hg_repo: Path) -> None:
    backend = MercurialBackend(hg_repo)
    assert backend.is_clean()
    (hg_repo / "file.txt").write_text("changed\n")
    assert not backend.is_clean()
    assert "file.txt" in backend.status()


@hg_required
def test_hg_bookmark_and_commit(hg_repo: Path) -> None:
    backend = MercurialBackend(hg_repo)
    assert backend.current_branch() == "default"
    backend.create_branch("fix-bookmark")
    assert backend.current_branch() == "fix-bookmark"
    (hg_repo / "new.txt").write_text("x\n")
    backend.stage(["new.txt"])
    assert "new.txt" in backend.diff()
    backend.commit("add new.txt")
    assert backend.is_clean()
    assert "add new.txt" in backend.log(max_count=1)


@hg_required
def test_hg_cached_diff_raises(hg_repo: Path) -> None:
    backend = MercurialBackend(hg_repo)
    with pytest.raises(VCSError, match="does not support staging area"):
        backend.diff(cached=True)


@hg_required
def test_hg_reset_worktree(hg_repo: Path) -> None:
    backend = MercurialBackend(hg_repo)
    (hg_repo / ".hgignore").write_text("ignored.txt\n")
    backend.stage([".hgignore"])
    backend.commit("add hgignore")

    (hg_repo / "file.txt").write_text("dirty\n")
    (hg_repo / "untracked.txt").write_text("junk\n")
    (hg_repo / "ignored.txt").write_text("ignored\n")
    backend.reset_worktree()
    assert backend.is_clean()
    assert not (hg_repo / "untracked.txt").exists()
    assert (hg_repo / "file.txt").read_text() == "hello\n"
    assert (hg_repo / "ignored.txt").exists()  # ignored files should be preserved


def test_registry_unique_names() -> None:
    names = [b.name for b in BACKENDS]
    assert names == sorted(set(names), key=names.index)
    assert "git" in names


# -- CLI -------------------------------------------------------------------


@git_required
def test_cli_detect_and_status(git_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["-C", str(git_repo), "detect"]) == 0
    assert capsys.readouterr().out.strip() == "git"

    (git_repo / "file.txt").write_text("z\n")
    assert main(["-C", str(git_repo), "clean"]) == 1
    main(["-C", str(git_repo), "reset-worktree"])
    assert main(["-C", str(git_repo), "clean"]) == 0


def test_cli_backends_lists_all(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["backends"]) == 0
    out = capsys.readouterr().out
    for name in ("git", "hg", "svn", "fossil", "jj"):
        assert name in out


def test_cli_unknown_backend_errors(git_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["-C", str(git_repo), "--backend", "bzr", "status"]) == 2
    assert "unknown backend" in capsys.readouterr().err


@svn_required
def test_cli_svn_detect_and_status(svn_wc: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["-C", str(svn_wc), "detect"]) == 0
    assert capsys.readouterr().out.strip() == "svn"
    assert main(["-C", str(svn_wc), "clean"]) == 0
    (svn_wc / "file.txt").write_text("changed\n")
    assert main(["-C", str(svn_wc), "clean"]) == 1
    assert main(["-C", str(svn_wc), "push", "origin", "trunk"]) == 2
    assert "already published" in capsys.readouterr().err


@git_required
def test_git_checkout_and_update(git_repo: Path, tmp_path: Path) -> None:
    clone = tmp_path / "clone"
    assert main(["--backend", "git", "-C", str(tmp_path), "checkout", str(git_repo), "clone"]) == 0
    assert (clone / "file.txt").read_text() == "hello\n"
    (git_repo / "file.txt").write_text("upstream change\n")
    _git(git_repo, "commit", "-q", "-am", "upstream change")
    assert main(["-C", str(clone), "update"]) == 0
    assert (clone / "file.txt").read_text() == "upstream change\n"


def test_cli_checkout_needs_backend(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["-C", str(tmp_path), "checkout", "https://example.org/repo", "dest"]) == 2
    assert "checkout needs --backend" in capsys.readouterr().err


def test_fossil_checkout_unsupported(tmp_path: Path) -> None:
    with pytest.raises(VCSError, match="not supported"):
        FossilBackend.checkout("https://example.org/repo", tmp_path / "dest")


@git_required
def test_cli_cat(git_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["-C", str(git_repo), "cat", "HEAD", "file.txt"]) == 0
    assert capsys.readouterr().out == "hello\n"


def test_fossil_parser_status(monkeypatch: pytest.MonkeyPatch) -> None:
    def mock_run(args: list[str], cwd: str | None = None, **kwargs: object) -> str:
        if "changes" in args:
            return (
                "EDITED     file1.txt\n"
                "ADDED      file2.txt\n"
                "DELETED    file3.txt\n"
                "MISSING    file4.txt\n"
                "CONFLICT   file5.txt\n"
                "RENAMED    old name.txt  ->  new name.txt\n"
                "ADDED_BY_MERGE merged.txt\n"
                "ADDED_BY_INTEGRATE integrated.txt\n"
                "UPDATED_BY_MERGE updated.txt\n"
                "UPDATED_BY_INTEGRATE updated integrated.txt\n"
                "EXECUTABLE script.sh\n"
            )
        if "extras" in args:
            return "untracked1.txt\nuntracked2.txt\n"
        return ""

    monkeypatch.setattr("magpie_vcs._run", mock_run)
    backend = FossilBackend(Path("/tmp/repo"))
    assert backend.status().splitlines() == [
        "M file1.txt",
        "A file2.txt",
        "D file3.txt",
        "D file4.txt",
        "U file5.txt",
        "R old name.txt  ->  new name.txt",
        "A merged.txt",
        "A integrated.txt",
        "M updated.txt",
        "M updated integrated.txt",
        "M script.sh",
        "? untracked1.txt",
        "? untracked2.txt",
    ]


def test_fossil_parser_status_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def mock_run(args: list[str], cwd: str | None = None, **kwargs: object) -> str:
        raise VCSError("command failed")

    monkeypatch.setattr("magpie_vcs._run", mock_run)
    backend = FossilBackend(Path("/tmp/repo"))
    assert backend.status() == ""


def test_fossil_parser_log(monkeypatch: pytest.MonkeyPatch) -> None:
    sample_timeline = """
=== 2026-07-08 ===
17:00:00 [a1b2c3d4e5f6] Initial commit (user: arnav tags: trunk)
16:30:00 [f6e5d4c3b2a1] Fix a bug in forum post rendering (user: jsmith tags: trunk)
16:00:00 [1234567890ab] Add a new feature [options] (user: alice tags: trunk)
"""

    def mock_run(args: list[str], cwd: str | None = None, **kwargs: object) -> str:
        if "timeline" in args:
            return sample_timeline
        return ""

    monkeypatch.setattr("magpie_vcs._run", mock_run)
    backend = FossilBackend(Path("/tmp/repo"))

    # Test basic log
    log_out = backend.log()
    assert "a1b2c3d4e5f6 Initial commit" in log_out
    assert "f6e5d4c3b2a1 Fix a bug in forum post rendering" in log_out
    assert "1234567890ab Add a new feature [options]" in log_out

    # Test grep search
    grep_out = backend.log(grep="bug")
    assert "f6e5d4c3b2a1 Fix a bug in forum post rendering" in grep_out
    assert "a1b2c3d4e5f6" not in grep_out


@pytest.fixture
def fossil_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    repo = tmp_path / "repo.fossil"
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    monkeypatch.setenv("FOSSIL_HOME", str(tmp_path))

    def fossil(*args: str) -> None:
        subprocess.run(["fossil", *args], cwd=checkout, check=True, capture_output=True)

    fossil("init", "--admin-user", "tester", "--date-override", "2024-01-01T00:00:00Z", str(repo))
    fossil("open", str(repo))
    fossil("user", "default", "tester")
    for time, name, subject in (
        ("00:30:00", "alpha.txt", "first"),
        ("03:30:00", "beta.txt", "middle"),
        ("12:30:00", "alpha.txt", "latest"),
    ):
        file = checkout / name
        new_file = not file.exists()
        file.write_text(subject, encoding="utf-8")
        if new_file:
            fossil("add", name)
        fossil("commit", "--no-warnings", "--date-override", f"2024-01-02T{time}Z", "-m", subject)
    return checkout


@fossil_required
@pytest.mark.parametrize(
    ("args", "subjects"),
    [
        (["-n", "1"], ["latest"]),
        (["--since", "2024-01-02"], ["latest", "middle", "first"]),
        (["--since", "2024-01-02T09:00:00+08:00"], ["latest", "middle"]),
        (["--since", "2024-01-02T03:30:00.500Z"], ["latest"]),
        (["--since", "2024-01-02T00:00:00Z", "-n", "1"], ["latest"]),
        (["alpha.txt"], ["latest", "first"]),
    ],
    ids=["latest", "date", "offset", "fractional-seconds", "date-and-limit", "path"],
)
def test_fossil_log_cli(
    fossil_checkout: Path, capsys: pytest.CaptureFixture[str], args: list[str], subjects: list[str]
) -> None:
    assert main(["-C", str(fossil_checkout), "log", *args]) == 0
    assert [line.rsplit(" ", 1)[-1] for line in capsys.readouterr().out.splitlines()] == subjects


@fossil_required
def test_fossil_log_since_is_not_cut_at_the_default_limit(
    fossil_checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # `fossil timeline` prints 20 lines unless told otherwise.
    for minute in range(20):
        date = f"2024-01-02T13:{minute:02d}:00Z"
        subprocess.run(
            [
                "fossil",
                "commit",
                "--allow-empty",
                "--no-warnings",
                "--date-override",
                date,
                "-m",
                f"extra-{minute}",
            ],
            cwd=fossil_checkout,
            check=True,
            capture_output=True,
        )
    assert main(["-C", str(fossil_checkout), "log", "--since", "2024-01-02T00:00:00Z"]) == 0
    subjects = [line.rsplit(" ", 1)[-1] for line in capsys.readouterr().out.splitlines()]
    assert subjects == [*(f"extra-{minute}" for minute in reversed(range(20))), "latest", "middle", "first"]


def test_fossil_log_rejects_unsupported_filters(tmp_path: Path) -> None:
    backend = FossilBackend(tmp_path)
    with pytest.raises(VCSError, match="needs an ISO 8601 date"):
        backend.log(since="2 weeks ago")
    with pytest.raises(VCSError, match="takes a single path"):
        backend.log(paths=["a.c", "b.c"])


@fossil_required
def test_fossil_status_missing(fossil_checkout: Path) -> None:
    (fossil_checkout / "alpha.txt").unlink()
    assert FossilBackend(fossil_checkout).status().splitlines() == ["D alpha.txt"]


@fossil_required
def test_fossil_status_renamed(fossil_checkout: Path) -> None:
    subprocess.run(
        ["fossil", "mv", "--hard", "alpha.txt", "renamed file.txt"],
        cwd=fossil_checkout,
        check=True,
        capture_output=True,
    )
    assert FossilBackend(fossil_checkout).status().splitlines() == ["R alpha.txt  ->  renamed file.txt"]


@fossil_required
def test_fossil_status_conflict(fossil_checkout: Path) -> None:
    def fossil(*args: str) -> None:
        subprocess.run(["fossil", *args], cwd=fossil_checkout, check=True, capture_output=True)

    (fossil_checkout / "alpha.txt").write_text("branch change\n")
    fossil("commit", "--branch", "other", "-m", "branch edit")
    fossil("update", "trunk")
    (fossil_checkout / "alpha.txt").write_text("trunk change\n")
    fossil("commit", "-m", "trunk edit")
    fossil("merge", "other")
    # Merge contributor hashes are not changed paths.
    assert FossilBackend(fossil_checkout).status().splitlines() == ["U alpha.txt"]


# -- jj backend operations -------------------------------------------------


def test_detect_jj_and_colocated_git(tmp_path: Path) -> None:
    root = tmp_path / "jj_wc"
    root.mkdir()
    (root / ".jj").mkdir()
    sub = root / "pkg"
    sub.mkdir()
    backend = detect_backend(sub)
    assert isinstance(backend, JujutsuBackend)
    assert backend.root == root
    (root / ".git").mkdir()
    assert isinstance(detect_backend(root), JujutsuBackend)
    nested_git = root / "vendor" / "lib"
    nested_git.mkdir(parents=True)
    (nested_git / ".git").mkdir()
    inside = detect_backend(nested_git)
    assert isinstance(inside, GitBackend)
    assert inside.root == nested_git


@jj_required
def test_jj_clean_then_dirty(jj_repo: Path) -> None:
    backend = JujutsuBackend(jj_repo)
    assert backend.is_clean()
    (jj_repo / "file.txt").write_text("changed\n")
    assert not backend.is_clean()
    assert backend.status().splitlines() == ["M file.txt"]


@jj_required
def test_jj_branch_and_commit(jj_repo: Path) -> None:
    backend = JujutsuBackend(jj_repo)
    assert backend.current_branch() == ""
    backend.create_branch("fix/thing")
    assert backend.current_branch() == "fix/thing"
    (jj_repo / "new.txt").write_text("x\n")
    backend.stage(["new.txt"])
    assert "+x" in backend.diff()
    assert "+x" in backend.diff(cached=True)
    backend.commit("add new.txt")
    assert backend.is_clean()
    assert backend.current_branch() == "fix/thing"
    assert "add new.txt" in backend.log(max_count=1)
    (jj_repo / "second.txt").write_text("y\n")
    backend.commit("add second.txt")
    assert backend.current_branch() == "fix/thing"
    assert "add second.txt" in backend.log(max_count=1)


@jj_required
def test_jj_push_after_commit_uses_raw_bookmark_names(tmp_path: Path, jj_config: Path) -> None:
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    repo = tmp_path / "repo_jj"
    subprocess.run(["jj", "git", "init", "--colocate", str(repo)], check=True, capture_output=True)
    backend = JujutsuBackend(repo)
    (repo / "file.txt").write_text("v1\n")
    backend.commit("v1")
    _jj(repo, "git", "remote", "add", "origin", str(origin))
    _jj(repo, "bookmark", "create", "fix/thing", "-r", "@-")
    backend.push("origin", "fix/thing")
    (repo / "file.txt").write_text("v2\n")
    backend.commit("v2")
    (repo / "file.txt").write_text("v3\n")
    backend.commit("v3")
    backend.push("origin", "fix/thing")
    remote_tip = subprocess.run(
        ["git", "--git-dir", str(origin), "show", "refs/heads/fix/thing:file.txt"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert remote_tip == "v3\n"


@jj_required
def test_jj_changed_paths_reports_unstaged_new_file(jj_repo: Path) -> None:
    backend = JujutsuBackend(jj_repo)
    (jj_repo / "new.txt").write_text("new\n")
    (jj_repo / "file.txt").write_text("changed\n")
    assert sorted(backend.changed_paths()) == [("added", "new.txt"), ("modified", "file.txt")]


@jj_required
def test_jj_commit_records_only_staged_paths(jj_repo: Path) -> None:
    backend = JujutsuBackend(jj_repo)
    backend.create_branch("fix")
    name = 'we"ird (x) | y.txt'
    (jj_repo / name).write_text("staged\n")
    (jj_repo / "file.txt").write_text("changed\n")
    (jj_repo / "stray.txt").write_text("stray\n")
    backend.stage([name])
    # `stage` and `commit` are separate CLI calls.
    JujutsuBackend(jj_repo).stage(["./file.txt"])
    backend = JujutsuBackend(jj_repo)
    cached = backend.diff(cached=True)
    assert "+staged" in cached
    assert "+changed" in cached
    assert "stray" not in cached
    assert "+staged" not in backend.diff(cached=True, paths=["file.txt"])
    backend.commit("staged only")
    assert backend.cat("fix", name) == "staged\n"
    assert backend.cat("fix", "file.txt") == "changed\n"
    with pytest.raises(VCSError):
        backend.cat("fix", "stray.txt")
    assert backend.changed_paths() == [("added", "stray.txt")]
    assert (jj_repo / "stray.txt").read_text() == "stray\n"
    assert backend.current_branch() == "fix"


@jj_required
def test_jj_staged_paths_do_not_outlive_their_change(jj_repo: Path) -> None:
    backend = JujutsuBackend(jj_repo)
    (jj_repo / "a.txt").write_text("a\n")
    backend.stage(["a.txt"])
    _jj(jj_repo, "commit", "-m", "outside magpie")
    (jj_repo / "b.txt").write_text("b\n")
    backend.commit("add b.txt")
    assert backend.is_clean()
    assert backend.cat("@-", "b.txt") == "b\n"
    (jj_repo / "c.txt").write_text("c\n")
    backend.stage(["c.txt"])
    backend.reset_worktree()
    assert "c.txt" not in backend.diff(cached=True)
    (jj_repo / "d.txt").write_text("d\n")
    assert "+d" in backend.diff(cached=True)


@jj_required
def test_jj_stage_rejects_outside_path_and_commit_rejects_unchanged_path(jj_repo: Path) -> None:
    backend = JujutsuBackend(jj_repo)
    with pytest.raises(VCSError, match="outside the repository"):
        backend.stage(["../other.txt"])
    (jj_repo / "stray.txt").write_text("stray\n")
    backend.stage(["file.txt"])
    with pytest.raises(VCSError, match="no changes in the staged paths"):
        backend.commit("nothing staged")
    assert backend.changed_paths() == [("added", "stray.txt")]


@jj_required
def test_jj_changed_paths_expands_renames(jj_repo: Path) -> None:
    backend = JujutsuBackend(jj_repo)
    (jj_repo / "dir").mkdir()
    (jj_repo / "y").mkdir()
    (jj_repo / "dir" / "old.txt").write_text("one\ntwo\n")
    (jj_repo / "y" / "file").write_text("three\nfour\n")
    backend.commit("add files")
    (jj_repo / "dir" / "old.txt").rename(jj_repo / "dir" / "new.txt")
    (jj_repo / "y").rename(jj_repo / "x")
    (jj_repo / "file.txt").unlink()
    (jj_repo / "a => b").write_text("unrelated\n")
    assert sorted(backend.changed_paths()) == [
        ("added", "a => b"),
        ("added", "dir/new.txt"),
        ("added", "x/file"),
        ("deleted", "dir/old.txt"),
        ("deleted", "file.txt"),
        ("deleted", "y/file"),
    ]


@jj_required
def test_jj_current_branch_reports_ambiguous_bookmarks(jj_repo: Path) -> None:
    backend = JujutsuBackend(jj_repo)
    _jj(jj_repo, "bookmark", "create", "main", "-r", "@-")
    _jj(jj_repo, "bookmark", "create", "fix", "-r", "@-")
    with pytest.raises(VCSError, match="multiple bookmarks"):
        backend.current_branch()
    _jj(jj_repo, "bookmark", "create", "other", "-r", "@")
    _jj(jj_repo, "bookmark", "create", "another", "-r", "@")
    with pytest.raises(VCSError, match="multiple bookmarks"):
        backend.current_branch()


@jj_required
def test_jj_commit_reports_ambiguous_parent_bookmarks(jj_repo: Path) -> None:
    backend = JujutsuBackend(jj_repo)
    _jj(jj_repo, "bookmark", "create", "main", "-r", "@-")
    _jj(jj_repo, "bookmark", "create", "fix", "-r", "@-")
    backend.switch("fix")
    (jj_repo / "file.txt").write_text("changed\n")
    with pytest.raises(VCSError, match="multiple bookmarks"):
        backend.commit("should not commit")
    assert "should not commit" not in backend.log(max_count=1)
    assert not backend.is_clean()


@jj_required
def test_jj_stage_nothing_rejected(jj_repo: Path) -> None:
    with pytest.raises(VCSError, match="refusing to stage nothing"):
        JujutsuBackend(jj_repo).stage([])


@jj_required
def test_jj_diff_and_cat(jj_repo: Path) -> None:
    backend = JujutsuBackend(jj_repo)
    _jj(jj_repo, "bookmark", "create", "main", "-r", "@-")
    (jj_repo / "file.txt").write_text("changed\n")
    working = backend.diff()
    assert "-hello" in working
    assert "+changed" in working
    assert "+changed" in backend.diff(cached=True)
    assert "+changed" in backend.diff(base="main")
    assert "+changed" in backend.diff(paths=["file.txt"])
    assert backend.cat("main", "file.txt") == "hello\n"
    with pytest.raises(VCSError):
        backend.cat("main", "missing.txt")


@jj_required
def test_jj_log_filters(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tester = tmp_path / "tester.toml"
    tester.write_text('[user]\nname = "Tester"\nemail = "t@example.com"\n')
    alice = tmp_path / "alice.toml"
    alice.write_text('[user]\nname = "Alice"\nemail = "alice@example.com"\n')
    monkeypatch.setenv("JJ_CONFIG", str(tester))
    repo = tmp_path / "repo_jj"
    subprocess.run(["jj", "git", "init", str(repo)], check=True, capture_output=True)
    backend = JujutsuBackend(repo)
    (repo / "a.txt").write_text("a\n")
    monkeypatch.setenv("JJ_TIMESTAMP", "2024-01-02T00:30:00Z")
    backend.commit("first commit")
    (repo / "b.txt").write_text("b\n")
    monkeypatch.setenv("JJ_TIMESTAMP", "2024-01-02T03:30:00Z")
    backend.commit("middle commit")
    monkeypatch.setenv("JJ_CONFIG", str(alice))
    _jj(repo, "metaedit", "--update-author")
    monkeypatch.setenv("JJ_TIMESTAMP", "2024-01-02T06:00:00Z")
    (repo / "c.txt").write_text("c\n")
    backend.commit("latest commit")

    lines = backend.log().splitlines()
    assert len(lines) == 3
    assert lines[0].endswith(" latest commit")
    assert lines[1].endswith(" middle commit")
    assert lines[2].endswith(" first commit")
    assert backend.log(max_count=1).splitlines() == [lines[0]]
    assert backend.log(max_count=0) == ""
    assert backend.log(grep="middle").splitlines() == [lines[1]]
    assert backend.log(author="Alice").splitlines() == [lines[0]]
    assert backend.log(author="t@example.com").splitlines() == [lines[1], lines[2]]
    assert backend.log(since="2024-01-02T04:00:00Z").splitlines() == [lines[0]]
    assert backend.log(since="2024-01-02T03:30:00Z").splitlines() == [lines[0], lines[1]]
    assert backend.log(paths=["b.txt"]).splitlines() == [lines[1]]
    with pytest.raises(VCSError, match="ISO 8601"):
        backend.log(since="2 weeks ago")
    with pytest.raises(VCSError, match="invalid pattern"):
        backend.log(grep="(")


@jj_required
def test_jj_switch_and_reset_worktree(jj_repo: Path) -> None:
    backend = JujutsuBackend(jj_repo)
    _jj(jj_repo, "bookmark", "create", "main", "-r", "@-")
    assert backend.current_branch() == "main"
    (jj_repo / ".gitignore").write_text("ignored.txt\n")
    backend.commit("add gitignore")
    assert backend.current_branch() == "main"
    backend.create_branch("fix/thing")
    assert backend.current_branch() == "fix/thing"
    (jj_repo / "new.txt").write_text("x\n")
    backend.commit("add new.txt")
    backend.switch("main")
    assert backend.current_branch() == "main"
    assert not (jj_repo / "new.txt").exists()
    backend.switch("fix/thing")
    assert backend.current_branch() == "fix/thing"
    assert (jj_repo / "new.txt").read_text() == "x\n"
    (jj_repo / "file.txt").write_text("dirty\n")
    (jj_repo / "untracked.txt").write_text("junk\n")
    (jj_repo / "ignored.txt").write_text("ignored\n")
    backend.reset_worktree()
    assert backend.is_clean()
    assert (jj_repo / "file.txt").read_text() == "hello\n"
    assert not (jj_repo / "untracked.txt").exists()
    assert (jj_repo / "ignored.txt").exists()


@jj_required
def test_jj_checkout_and_update(git_repo: Path, tmp_path: Path, jj_config: Path) -> None:
    assert jj_config.is_file()
    assert main(["--backend", "jj", "-C", str(tmp_path), "checkout", str(git_repo), "clone"]) == 0
    clone = tmp_path / "clone"
    assert (clone / "file.txt").read_text() == "hello\n"
    (git_repo / "file.txt").write_text("upstream change\n")
    _git(git_repo, "commit", "-q", "-am", "upstream change")
    assert main(["-C", str(clone), "update"]) == 0
    assert (clone / "file.txt").read_text() == "upstream change\n"


@jj_required
def test_jj_push_and_fetch(tmp_path: Path, jj_config: Path) -> None:
    assert jj_config.is_file()
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    repo = tmp_path / "repo_jj"
    subprocess.run(["jj", "git", "init", "--colocate", str(repo)], check=True, capture_output=True)
    backend = JujutsuBackend(repo)
    (repo / "file.txt").write_text("hello\n")
    backend.commit("initial commit")
    _jj(repo, "git", "remote", "add", "origin", str(origin))
    _jj(repo, "bookmark", "create", "main", "-r", "@-")
    backend.push("origin", "main")
    assert (
        subprocess.run(
            ["git", "--git-dir", str(origin), "rev-parse", "--verify", "refs/heads/main"],
            capture_output=True,
        ).returncode
        == 0
    )
    backend.create_branch("fix/thing")
    (repo / "fix.txt").write_text("fix\n")
    backend.commit("add fix")
    backend.push("origin", "fix/thing")
    assert (
        subprocess.run(
            ["git", "--git-dir", str(origin), "rev-parse", "--verify", "refs/heads/fix/thing"],
            capture_output=True,
        ).returncode
        == 0
    )
    assert backend.fetch("origin", "fix/thing") is None


# -- perforce backend operations ------------------------------------------


class FakeP4:
    """Records p4 argv and returns canned output from a handler."""

    def __init__(self, handler):
        self.handler = handler
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(
        self,
        args,
        cwd,
        *,
        capture=True,
        check=True,
        extra_env=None,
        input_text=None,
    ):
        self.calls.append((list(args), input_text))
        return self.handler(list(args), input_text)


@pytest.fixture
def p4_workspace(tmp_path: Path) -> Path:
    root = tmp_path / "p4ws"
    root.mkdir()
    (root / ".p4config").write_text("P4PORT=perforce:1666\n")
    (root / "existing.py").write_text("old\n")
    (root / "new.py").write_text("new\n")
    return root


def _use_p4(monkeypatch: pytest.MonkeyPatch, handler) -> FakeP4:
    fake = FakeP4(handler)
    monkeypatch.setattr("magpie_vcs._run", fake)
    return fake


def _ztag(**fields: str) -> str:
    return "".join(f"... {key} {value}\n" for key, value in fields.items())


def test_p4_detect_config_file_and_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "checkout"
    nested = root / "src"
    nested.mkdir(parents=True)
    (root / ".p4config").write_text("P4PORT=perforce:1666\n")
    assert PerforceBackend.detect(nested) == root
    assert isinstance(detect_backend(nested), PerforceBackend)

    custom = tmp_path / "custom"
    custom.mkdir()
    (custom / "p4.conf").write_text("P4PORT=perforce:1666\n")
    monkeypatch.setenv("P4CONFIG", "p4.conf")
    assert PerforceBackend.detect(custom) == custom
    assert PerforceBackend.detect(root) is None


def test_p4_probe_reports_the_backend(p4_workspace: Path) -> None:
    result = probe(p4_workspace)
    assert result["backend"] == "p4"
    assert result["kind"] == "p4"
    assert result["svn_hosted"] is False
    assert result["proposal"] is None


def test_p4_status_and_changed_paths(p4_workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opened = _ztag(
        depotFile="//depot/existing.py",
        clientFile="//ws/existing.py",
        action="edit",
        change="default",
    ) + _ztag(
        depotFile="//depot/renamed.py",
        clientFile="//ws/renamed.py",
        action="move/add",
        change="42",
    )
    status = (
        "existing.py - opened for edit\n"
        "new.py - reconcile to add //depot/new.py#1\n"
        "gone.py - reconcile to delete //depot/gone.py#3\n"
        "unchanged.py - no changes\n"
    )
    fake = _use_p4(
        monkeypatch,
        lambda args, _input: opened if args[1:] == ["-ztag", "opened"] else status,
    )
    backend = PerforceBackend(p4_workspace)
    assert backend.status().splitlines() == ["M existing.py", "D gone.py", "A new.py", "A renamed.py"]
    assert not backend.is_clean()
    assert backend.changed_paths() == [
        ("modified", "existing.py"),
        ("added", "renamed.py"),
    ]
    assert fake.calls[0][0] == ["p4", "-ztag", "opened"]
    assert ["p4", "status"] in [args for args, _ in fake.calls]


def test_p4_status_clean_when_nothing_changed(p4_workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _use_p4(monkeypatch, lambda args, _input: "")
    backend = PerforceBackend(p4_workspace)
    assert backend.status() == ""
    assert backend.is_clean()
    assert backend.changed_paths() == []


def test_p4_diff_args_and_base(p4_workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _use_p4(monkeypatch, lambda args, _input: "diff output\n")
    backend = PerforceBackend(p4_workspace)
    assert backend.diff(paths=["existing.py"]) == "diff output\n"
    assert fake.calls[-1][0] == ["p4", "diff", "-du", "existing.py"]
    assert backend.diff(base="42", paths=["existing.py", "new.py"]) == "diff output\n"
    assert fake.calls[-1][0] == ["p4", "diff", "-du", "existing.py@42", "new.py@42"]
    assert backend.diff(base="2026/12/01") == "diff output\n"
    assert fake.calls[-1][0] == ["p4", "diff", "-du", "@2026/12/01"]
    assert backend.diff(cached=True, paths=["existing.py"]) == "diff output\n"
    assert fake.calls[-1][0] == ["p4", "diff", "-du", "existing.py"]


def test_p4_log_parses_changelists_and_filters(p4_workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    changes = _ztag(
        change="102",
        time="1796086800",
        user="alice",
        client="ws",
        desc="Add parser\nsecond line mentions advisory",
    ) + _ztag(
        change="101",
        time="1764464000",
        user="bob",
        client="ws",
        desc="Initial import",
    )
    fake = _use_p4(monkeypatch, lambda args, _input: changes)
    backend = PerforceBackend(p4_workspace)
    assert backend.log().splitlines() == ["102 Add parser", "101 Initial import"]
    assert fake.calls[-1][0] == ["p4", "-ztag", "changes", "-l", "-s", "submitted"]
    assert backend.log(max_count=1).splitlines() == ["102 Add parser"]
    assert fake.calls[-1][0][-2:] == ["-m", "1"]
    assert backend.log(grep="advisory").splitlines() == ["102 Add parser"]
    assert ["-m", "1"] not in fake.calls[-1][0]
    assert backend.log(author="bob").splitlines() == ["101 Initial import"]
    assert backend.log(author="ali").splitlines() == ["102 Add parser"]
    assert backend.log(since="2026-11-01").splitlines() == ["102 Add parser"]
    assert backend.log(max_count=1, author="alice").splitlines() == ["102 Add parser"]
    (p4_workspace / "src").mkdir()
    assert backend.log(paths=["src"]).splitlines() == ["102 Add parser", "101 Initial import"]
    assert fake.calls[-1][0][-1] == "src/..."
    assert backend.log(paths=["existing.py"]).splitlines() == ["102 Add parser", "101 Initial import"]
    assert fake.calls[-1][0][-1] == "existing.py"
    assert backend.log(max_count=0) == ""
    with pytest.raises(VCSError, match="ISO 8601"):
        backend.log(since="yesterday")
    with pytest.raises(VCSError, match="invalid pattern"):
        backend.log(grep="(")


def test_p4_stage_and_prepare_paths(p4_workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(args, _input):
        if args[1:] == ["-ztag", "opened"]:
            return _ztag(
                depotFile="//depot/already.py",
                clientFile="//ws/already.py",
                action="edit",
                change="default",
            )
        if args[1] == "files":
            if args[2] == "existing.py":
                return "//depot/existing.py#1 - edit change 1 (text)\n"
            raise VCSError("`p4 files new.py` failed (rc=1): new.py - no such file(s).")
        return ""

    fake = _use_p4(monkeypatch, handler)
    backend = PerforceBackend(p4_workspace)
    backend.stage(["existing.py", "new.py"])
    assert fake.calls[-1][0] == ["p4", "reconcile", "-e", "-a", "-d", "existing.py", "new.py"]
    with pytest.raises(VCSError, match="refusing to stage nothing"):
        backend.stage([])

    (p4_workspace / "already.py").write_text("opened\n")
    (p4_workspace / "gone.py").unlink(missing_ok=True)
    backend.prepare_paths(["already.py", "existing.py", "new.py", "gone.py"])
    commands = [args for args, _ in fake.calls if args[1] in ("edit", "add", "delete")]
    assert commands == [
        ["p4", "edit", "existing.py"],
        ["p4", "add", "new.py"],
        ["p4", "delete", "gone.py"],
    ]


def test_p4_stage_and_prepare_paths_target_the_open_changelist(
    p4_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = _ztag(
        depotFile="//depot/existing.py",
        clientFile="//ws/existing.py",
        action="edit",
        change="42",
    )

    def handler(args, _input):
        if args[1:] == ["-ztag", "opened"]:
            return opened
        if args[1] == "files":
            return "//depot/existing.py#1 - edit change 1 (text)\n"
        return ""

    fake = _use_p4(monkeypatch, handler)
    backend = PerforceBackend(p4_workspace)
    backend.stage(["new.py"])
    assert fake.calls[-1][0] == ["p4", "reconcile", "-e", "-a", "-d", "-c", "42", "new.py"]
    backend.prepare_paths(["existing.py", "new.py"])
    commands = [args for args, _ in fake.calls if args[1] in ("edit", "add", "delete")]
    assert commands == [["p4", "edit", "-c", "42", "new.py"]]


def test_p4_prepare_paths_turns_server_error_into_vcserror(
    p4_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(args, _input):
        if args[1:] == ["-ztag", "opened"]:
            return ""
        if args[1] == "files":
            raise VCSError("`p4 files existing.py` failed (rc=1): perforce: password invalid")
        return ""

    _use_p4(monkeypatch, handler)
    with pytest.raises(VCSError, match="password invalid"):
        PerforceBackend(p4_workspace).prepare_paths(["existing.py"])


def test_p4_commit_default_changelist(p4_workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opened = _ztag(
        depotFile="//depot/existing.py",
        clientFile="//ws/existing.py",
        action="edit",
        change="default",
    )
    fake = _use_p4(monkeypatch, lambda args, _input: opened if args[1:3] == ["-ztag", "opened"] else "")
    backend = PerforceBackend(p4_workspace)
    backend.commit("Tighten path checks")
    assert fake.calls[-1][0] == ["p4", "submit", "-d", "Tighten path checks"]


def test_p4_commit_numbered_changelist_updates_description(
    p4_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = _ztag(
        depotFile="//depot/existing.py",
        clientFile="//ws/existing.py",
        action="edit",
        change="42",
    )
    form = "Change: 42\nDescription:\n\told message\nFiles:\n\t//depot/existing.py#1\n"

    def handler(args, _input):
        if args[1:3] == ["-ztag", "opened"]:
            return opened
        if args[1:3] == ["change", "-o"]:
            return form
        return ""

    fake = _use_p4(monkeypatch, handler)
    backend = PerforceBackend(p4_workspace)
    backend.commit("Tighten path checks")
    assert fake.calls[-3][0] == ["p4", "change", "-o", "42"]
    assert fake.calls[-2][0] == ["p4", "change", "-i"]
    assert fake.calls[-2][1] == (
        "Change: 42\nDescription:\n\tTighten path checks\nFiles:\n\t//depot/existing.py#1\n"
    )
    assert fake.calls[-1][0] == ["p4", "submit", "-c", "42"]


def test_p4_commit_refuses_nothing_opened_or_several_changelists(
    p4_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_p4(monkeypatch, lambda args, _input: "")
    with pytest.raises(VCSError, match="nothing is opened"):
        PerforceBackend(p4_workspace).commit("msg")

    opened = _ztag(depotFile="//depot/a.py", clientFile="//ws/a.py", action="edit", change="default") + _ztag(
        depotFile="//depot/b.py", clientFile="//ws/b.py", action="edit", change="42"
    )
    _use_p4(monkeypatch, lambda args, _input: opened if args[1:3] == ["-ztag", "opened"] else "")
    with pytest.raises(VCSError, match="span several changelists"):
        PerforceBackend(p4_workspace).commit("msg")


def test_p4_checkpoint_shelves_default_changelist(
    p4_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = _ztag(
        depotFile="//depot/existing.py",
        clientFile="//ws/existing.py",
        action="edit",
        change="default",
    )
    form = "Change: new\nDescription:\n\t<enter description here>\nFiles:\n\t//depot/existing.py#1\n"

    def handler(args, _input):
        if args[1:3] == ["-ztag", "opened"]:
            return opened
        if args[1:3] == ["change", "-o"]:
            return form
        if args[1:3] == ["change", "-i"]:
            return "Change 77 created.\n"
        return ""

    fake = _use_p4(monkeypatch, handler)
    backend = PerforceBackend(p4_workspace)
    backend.checkpoint("Save work in progress")
    assert fake.calls[-3][0] == ["p4", "change", "-o"]
    assert fake.calls[-2][0] == ["p4", "change", "-i"]
    assert fake.calls[-2][1] == (
        "Change: new\nDescription:\n\tSave work in progress\nFiles:\n\t//depot/existing.py#1\n"
    )
    assert fake.calls[-1][0] == ["p4", "shelve", "-c", "77"]


def test_p4_checkpoint_replaces_existing_shelf(p4_workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opened = _ztag(
        depotFile="//depot/existing.py",
        clientFile="//ws/existing.py",
        action="edit",
        change="42",
    )

    def handler(args, _input):
        if args[1:3] == ["-ztag", "opened"]:
            return opened
        if args[1:3] == ["change", "-o"]:
            return "Change: 42\nDescription:\n\told message\n"
        if args[1:2] == ["shelve"] and "-r" not in args:
            raise VCSError("`p4 shelve -c 42` failed (rc=1): change 42 is already shelved")
        return ""

    fake = _use_p4(monkeypatch, handler)
    backend = PerforceBackend(p4_workspace)
    backend.checkpoint("Refresh shelf")
    assert fake.calls[-1][0] == ["p4", "shelve", "-r", "-c", "42"]


def test_p4_branch_info_and_update(p4_workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(args, _input):
        if args[1:] == ["-ztag", "info"]:
            return _ztag(clientName="ws", clientStream="//depot/main")
        return ""

    fake = _use_p4(monkeypatch, handler)
    backend = PerforceBackend(p4_workspace)
    assert backend.current_branch() == "//depot/main"
    backend.update()
    assert fake.calls[-1][0] == ["p4", "sync"]
    assert backend.fetch() is None
    assert len(fake.calls) == 2  # fetch made no p4 call
    assert probe(p4_workspace)["backend"] == "p4"

    _use_p4(monkeypatch, lambda args, _input: _ztag(clientName="ws-only"))
    assert PerforceBackend(p4_workspace).current_branch() == "ws-only"

    with pytest.raises(VCSError, match="server-side streams"):
        backend.create_branch("fix")
    with pytest.raises(VCSError, match="stream switching"):
        backend.switch("main")
    with pytest.raises(VCSError, match="nothing to push"):
        backend.push("origin", "main")
    with pytest.raises(VCSError, match="checkout is not supported"):
        PerforceBackend.checkout("p4://depot/main", p4_workspace / "clone")


def test_p4_reset_worktree_and_cat(p4_workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opened = _ztag(
        depotFile="//depot/existing.py",
        clientFile="//ws/existing.py",
        action="edit",
        change="default",
    )
    fake = _use_p4(monkeypatch, lambda args, _input: opened if args[1:3] == ["-ztag", "opened"] else "file\n")
    backend = PerforceBackend(p4_workspace)
    backend.reset_worktree()
    assert ["p4", "revert", "//depot/existing.py"] in [args for args, _ in fake.calls]
    assert fake.calls[-1][0] == ["p4", "clean"]

    assert backend.cat("42", "existing.py") == "file\n"
    assert fake.calls[-1][0] == ["p4", "print", "-q", "existing.py@42"]
    assert backend.cat("#3", "existing.py") == "file\n"
    assert fake.calls[-1][0] == ["p4", "print", "-q", "existing.py#3"]
    assert backend.cat("head", "existing.py") == "file\n"
    assert fake.calls[-1][0] == ["p4", "print", "-q", "existing.py#head"]


def test_p4_cli_detect_prepare_paths_and_checkpoint(
    p4_workspace: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    opened = _ztag(
        depotFile="//depot/existing.py",
        clientFile="//ws/existing.py",
        action="edit",
        change="default",
    )

    def handler(args, _input):
        if args[1:3] == ["-ztag", "opened"]:
            return opened
        if args[1:3] == ["change", "-o"]:
            return "Change: new\nDescription:\n\t<enter description here>\n"
        if args[1:3] == ["change", "-i"]:
            return "Change 88 created.\n"
        return ""

    fake = _use_p4(monkeypatch, handler)
    assert main(["-C", str(p4_workspace), "detect"]) == 0
    assert capsys.readouterr().out.strip() == "p4"
    assert main(["-C", str(p4_workspace), "checkpoint", "-m", "Shelf this"]) == 0
    assert ["p4", "shelve", "-c", "88"] in [args for args, _ in fake.calls]

    _use_p4(monkeypatch, lambda args, _input: "")
    assert main(["-C", str(p4_workspace), "prepare-paths", "existing.py", "new.py"]) == 0


def test_p4_pathspec_rejects_options_and_wildcards(
    p4_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _use_p4(monkeypatch, lambda args, _input: "")
    backend = PerforceBackend(p4_workspace)
    assert backend._pathspec("-dash.py") == "./-dash.py"
    for path in ("@", "file@1", "file#2", "100%", "*.py", "src/..."):
        with pytest.raises(VCSError, match="wildcard"):
            backend._pathspec(path)
    with pytest.raises(VCSError, match="wildcard"):
        backend.stage(["*.py"])
    assert fake.calls == []


def test_p4_description_cannot_inject_form_fields(
    p4_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = _ztag(
        depotFile="//depot/existing.py",
        clientFile="//ws/existing.py",
        action="edit",
        change="42",
    )
    form = "Change: 42\nDescription:\n\told message\nFiles:\n\t//depot/existing.py#1\n"
    message = "First line\nFiles:\n\t//depot/injected.py#1\nJobs:\n\tjob000001\n\r\nLast line"

    def handler(args, _input):
        if args[1:3] == ["-ztag", "opened"]:
            return opened
        if args[1:3] == ["change", "-o"]:
            return form
        return ""

    fake = _use_p4(monkeypatch, handler)
    PerforceBackend(p4_workspace).commit(message)
    sent = fake.calls[-2][1]
    assert sent == (
        "Change: 42\n"
        "Description:\n"
        "\tFirst line\n"
        "\tFiles:\n"
        "\t\t//depot/injected.py#1\n"
        "\tJobs:\n"
        "\t\tjob000001\n"
        "\t\n"
        "\tLast line\n"
        "Files:\n"
        "\t//depot/existing.py#1\n"
    )
    assert sent.splitlines().count("Files:") == 1
    assert sent.splitlines().count("Jobs:") == 0


def test_p4_reset_worktree_ignores_only_no_files_to_clean(
    p4_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = _ztag(
        depotFile="//depot/existing.py",
        clientFile="//ws/existing.py",
        action="edit",
        change="default",
    )

    def handler(args, _input):
        if args[1:3] == ["-ztag", "opened"]:
            return opened
        if args[1:2] == ["clean"]:
            raise VCSError("`p4 clean` failed (rc=1): No files to clean.")
        return ""

    _use_p4(monkeypatch, handler)
    PerforceBackend(p4_workspace).reset_worktree()

    def failing(args, _input):
        if args[1:3] == ["-ztag", "opened"]:
            return opened
        if args[1:2] == ["clean"]:
            raise VCSError("`p4 clean` failed (rc=1): perforce: password invalid; no files to clean")
        return ""

    _use_p4(monkeypatch, failing)
    with pytest.raises(VCSError, match="password invalid"):
        PerforceBackend(p4_workspace).reset_worktree()


def test_p4_cat_rejects_revision_ranges(p4_workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _use_p4(monkeypatch, lambda args, _input: "file\n")
    backend = PerforceBackend(p4_workspace)
    for rev in ("#1,2", "@10,@20", "1,2"):
        with pytest.raises(VCSError, match="range"):
            backend.cat(rev, "existing.py")


def test_p4_tracked_does_not_swallow_unrelated_no_such_file_error(
    p4_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(args, _input):
        if args[1:3] == ["-ztag", "opened"]:
            return ""
        if args[1] == "files":
            raise VCSError(
                "`p4 files existing.py` failed (rc=1): perforce: server error: no such file in manifest"
            )
        return ""

    _use_p4(monkeypatch, handler)
    with pytest.raises(VCSError, match="server error"):
        PerforceBackend(p4_workspace).prepare_paths(["existing.py"])


def test_checkpoint_defaults_and_svn_refusal(git_repo: Path, tmp_path: Path) -> None:
    backend = GitBackend(git_repo)
    (git_repo / "file.txt").write_text("changed\n")
    backend.stage(["file.txt"])
    backend.checkpoint("local checkpoint")
    assert backend.is_clean()
    assert "local checkpoint" in backend.log(max_count=1)
    with pytest.raises(VCSError, match="not supported"):
        SubversionBackend(tmp_path).checkpoint("publishes")
