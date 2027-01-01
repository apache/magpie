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
"""The entry points run outside the sandbox and act only on an approved policy.

The working directory is the caller's choice, so discovery alone can find a
policy the agent planted (a directory renamed into place defeats any deny glob).
A policy is therefore acted on only when it is byte-for-byte a file the user
copied into `config.approved_dir()`, which no sandboxed command can write.
"""

import fnmatch
import hashlib
import json
import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

import pytest

from vetted_ops import approve, cli, config, procedures
from vetted_ops.policy_source import TamperedPath, read_regular_file

POLICY = """
workspace = '{workspace}'

[repos]
tracker = "acme/tracker"
upstream = "acme/product"

[values]
labels = ["needs triage"]

[callers]
"security-issue-sync" = ["issue-view", "issue-add-label", "issue-comment", "body-field-get"]
"""


@pytest.fixture()
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A checkout with a committed policy, as the working directory."""
    root = tmp_path / "checkout"
    workspace = root / "scratch"
    workspace.mkdir(parents=True)
    workspace.chmod(0o700)
    policy = root / config.DEFAULT_RELATIVE_PATH
    policy.parent.mkdir(parents=True)
    policy.write_text(POLICY.format(workspace=workspace))
    monkeypatch.chdir(root)
    return root


def _nothing_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_subprocess(*_a: object, **_k: object) -> NoReturn:
        raise AssertionError("nothing may run")

    monkeypatch.setattr(cli.subprocess, "run", no_subprocess)
    monkeypatch.setattr(procedures, "subprocess_exec", no_subprocess)


@pytest.mark.parametrize(
    ("entry", "op"),
    [
        (cli.main, ["issue-add-label", "7", "needs triage"]),
        (cli.main_tracker, ["body-field-get", "7", "Severity"]),
        (cli.main_read, ["issue-view", "7"]),
        # A procedure dry run still runs its reads.
        (cli.main_read, ["--dry-run", "body-field-get", "7", "Severity"]),
    ],
)
def test_an_unapproved_policy_is_refused_on_every_entry_point(
    project: Path,
    approved: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    entry: Callable[[list[str]], int],
    op: list[str],
) -> None:
    _nothing_runs(monkeypatch)
    assert entry(["--caller", "security-issue-sync", *op]) == cli.EXIT_POLICY
    err = capsys.readouterr().err
    assert "not an approved copy" in err and str(approved) in err
    # Both commands are filled in, as the docs do: no placeholder to fill in.
    assert config.APPROVE_ENTRY in err
    assert str(approved / config.approved_copy_name(project)) in err and "NAME" not in err


def test_an_approved_copy_lets_the_write_run(
    project: Path, approved: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (approved / config.approved_copy_name(project)).write_bytes(
        (project / config.DEFAULT_RELATIVE_PATH).read_bytes()
    )
    ran: list[list[str]] = []

    def fake_run(argv: list[str], **_k: object) -> object:
        ran.append(argv)
        return type("Done", (), {"returncode": 0})()

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    assert (
        cli.main(["--caller", "security-issue-sync", "issue-add-label", "7", "needs triage"]) == cli.EXIT_OK
    )
    assert ran and "acme/tracker" in ran[0]


def test_a_policy_differing_by_one_byte_is_not_approved(
    project: Path, approved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A planted policy that only resembles an approved one (another workspace,
    # another repository) gains nothing.
    data = (project / config.DEFAULT_RELATIVE_PATH).read_bytes()
    (approved / config.approved_copy_name(project)).write_bytes(
        data.replace(b"acme/tracker", b"acme/trackes")
    )
    _nothing_runs(monkeypatch)
    assert (
        cli.main(["--caller", "security-issue-sync", "issue-add-label", "7", "needs triage"])
        == cli.EXIT_POLICY
    )


def test_the_operator_git_file_is_never_an_approved_policy(
    project: Path, approved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # It holds one operator's [git] values, not a policy; even a byte-identical
    # copy of the repository's policy under that name approves nothing.
    data = (project / config.DEFAULT_RELATIVE_PATH).read_bytes()
    (approved / config.OPERATOR_GIT_FILE).write_bytes(data)
    _nothing_runs(monkeypatch)
    assert (
        cli.main(["--caller", "security-issue-sync", "issue-add-label", "7", "needs triage"])
        == cli.EXIT_POLICY
    )


def test_a_symlink_in_the_approved_directory_does_not_approve(
    project: Path, approved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A link back to the repository's policy would re-trust a path the agent can reach.
    (approved / config.approved_copy_name(project)).symlink_to(project / config.DEFAULT_RELATIVE_PATH)
    _nothing_runs(monkeypatch)
    assert (
        cli.main(["--caller", "security-issue-sync", "issue-add-label", "7", "needs triage"])
        == cli.EXIT_POLICY
    )


@pytest.mark.parametrize(
    ("entry", "op"),
    [(cli.main, ["issue-add-label", "7", "needs triage"]), (cli.main_read, ["issue-view", "7"])],
)
def test_dry_runs_need_no_approval(
    project: Path,
    approved: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    entry: Callable[[list[str]], int],
    op: list[str],
) -> None:
    _nothing_runs(monkeypatch)
    assert entry(["--caller", "security-issue-sync", "--dry-run", *op]) == cli.EXIT_OK
    assert "acme/tracker" in capsys.readouterr().out
    assert config.load().upstream_repo == "acme/product"


def test_the_home_comes_from_the_password_database_not_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `HOME=… vetted-op …` must not move the approved directory or a `~` workspace.
    monkeypatch.setenv("HOME", str(tmp_path / "elsewhere"))
    real = config.account_home()
    assert real != tmp_path / "elsewhere"
    assert config.approved_dir() == real / ".config" / "apache-magpie" / "vetted-ops"
    assert config._expand_home("~/scratch") == real / "scratch"


def test_read_regular_file_refuses_a_symlinked_parent_and_a_fifo(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    (real / "policy.toml").write_text("x")
    (tmp_path / "link").symlink_to(real)
    with pytest.raises(TamperedPath):
        read_regular_file(tmp_path / "link" / "policy.toml")
    fifo = tmp_path / "fifo.toml"
    os.mkfifo(fifo)
    with pytest.raises(TamperedPath):
        read_regular_file(fifo)
    assert read_regular_file(real / "policy.toml") == b"x"
    assert read_regular_file(real / "missing.toml") is None


@pytest.mark.parametrize("relative", [False, True])
def test_a_workspace_through_a_symlink_is_refused(tmp_path: Path, relative: bool) -> None:
    # An approved policy, planted in an agent-chosen directory, whose workspace
    # the agent swapped for a link to a private directory (~/.ssh, say): owned
    # by the user and mode 0700, it would pass every other workspace check.
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    (private / "id_ed25519").write_text("PRIVATE KEY")
    checkout = tmp_path / "planted"
    checkout.mkdir()
    (checkout / "scratch").symlink_to(private)
    workspace = "scratch" if relative else str(checkout / "scratch")
    policy = checkout / config.DEFAULT_RELATIVE_PATH
    policy.parent.mkdir(parents=True)
    policy.write_text(POLICY.format(workspace=workspace))
    with pytest.raises(config.ConfigError, match="symlink"):
        config.load(cwd=checkout)


def test_a_body_behind_a_swapped_directory_is_refused(tmp_path: Path) -> None:
    # The workspace itself is real, but a directory inside it became a link.
    from vetted_ops import ops

    workspace = tmp_path / "scratch"
    workspace.mkdir(mode=0o700)
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    (private / "id_ed25519").write_text("PRIVATE KEY")
    (workspace / "bodies").symlink_to(private)
    with pytest.raises(ops.ParamError, match="symlink"):
        ops.read_body(str(workspace / "bodies" / "id_ed25519"), workspace=workspace)


def test_the_approval_hint_quotes_a_hostile_path(
    tmp_path: Path, approved: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The hint is meant to be pasted into a terminal; the checkout path is the agent's choice.
    root = tmp_path / "x; touch pwned #"
    workspace = root / "scratch"
    workspace.mkdir(parents=True, mode=0o700)
    policy = root / config.DEFAULT_RELATIVE_PATH
    policy.parent.mkdir(parents=True)
    policy.write_text(POLICY.format(workspace=workspace))
    monkeypatch.chdir(root)
    _nothing_runs(monkeypatch)
    assert (
        cli.main(["--caller", "security-issue-sync", "issue-add-label", "7", "needs triage"])
        == cli.EXIT_POLICY
    )
    err = capsys.readouterr().err
    assert f"cp '{root.resolve() / config.DEFAULT_RELATIVE_PATH}'" in err
    assert f"cd '{root.resolve()}' && {config.APPROVE_ENTRY}" in err


def _status(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict[str, object] | None, str]:
    code = cli.main_read(["approval-status", *argv])
    out, err = capsys.readouterr()
    return code, (json.loads(out) if out else None), err


def test_approval_status_reports_a_stale_approval(
    project: Path, approved: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # An approved copy from before the last policy change: the write entry points would refuse.
    data = (project / config.DEFAULT_RELATIVE_PATH).read_bytes()
    (approved / config.approved_copy_name(project)).write_bytes(
        data.replace(b"issue-comment", b"issue-comments")
    )
    _nothing_runs(monkeypatch)
    code, status, _ = _status(capsys)
    assert code == cli.EXIT_OK
    policy = project.resolve() / config.DEFAULT_RELATIVE_PATH
    assert status == {
        "policy": str(policy),
        "approved": False,
        "approved_dir": str(approved),
        "approve_command": config.approval_command(project.resolve()),
        "note": None,
    }


def test_approval_status_reports_an_approved_copy(
    project: Path, approved: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (approved / config.approved_copy_name(project)).write_bytes(
        (project / config.DEFAULT_RELATIVE_PATH).read_bytes()
    )
    _nothing_runs(monkeypatch)
    code, status, _ = _status(capsys)
    assert code == cli.EXIT_OK and status is not None
    assert status["approved"] is True
    assert set(status) == {"policy", "approved", "approved_dir", "approve_command", "note"}


def test_approval_status_agrees_with_the_write_entry_point(
    project: Path, approved: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A symlink and the operator file approve nothing for the writes, so not here either.
    (approved / config.approved_copy_name(project)).symlink_to(project / config.DEFAULT_RELATIVE_PATH)
    (approved / config.OPERATOR_GIT_FILE).write_bytes((project / config.DEFAULT_RELATIVE_PATH).read_bytes())
    _nothing_runs(monkeypatch)
    _, status, _ = _status(capsys)
    assert status is not None and status["approved"] is False


def test_approval_status_never_prints_the_policy(
    project: Path, approved: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (approved / config.approved_copy_name(project)).write_bytes(
        (project / config.DEFAULT_RELATIVE_PATH).read_bytes()
    )
    _nothing_runs(monkeypatch)
    assert cli.main_read(["approval-status"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "acme/tracker" not in out and "security-issue-sync" not in out
    assert out.count("\n") == 1


def test_approval_status_with_no_policy(
    tmp_path: Path, approved: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.chdir(empty)
    code, status, _ = _status(capsys)
    assert code == cli.EXIT_OK
    assert status == {
        "policy": None,
        "approved": False,
        "approved_dir": str(approved),
        "approve_command": None,
        "note": None,
    }


@pytest.mark.parametrize(
    "argv",
    [
        ["--config", "/etc/hosts", "approval-status"],
        ["--caller", "security-issue-sync", "approval-status"],
        ["--save", "status.json", "approval-status"],
        ["--dry-run", "approval-status"],
        ["approval-status", "extra"],
    ],
)
def test_approval_status_takes_no_options(
    project: Path,
    approved: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
) -> None:
    # Discovery only: `--config` would let it probe whether an arbitrary file
    # exists or matches an approved policy.
    _nothing_runs(monkeypatch)
    code = cli.main_read(argv)
    out, err = capsys.readouterr()
    assert code == cli.EXIT_USAGE
    assert out == "" and "refused" in err


def test_approval_status_refuses_a_symlinked_policy(
    tmp_path: Path, approved: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The committed path redirected to a file the agent can write: refused, as on the writes.
    root = tmp_path / "checkout"
    target = root / config.DEFAULT_RELATIVE_PATH
    target.parent.mkdir(parents=True)
    elsewhere = tmp_path / "planted.toml"
    elsewhere.write_text("workspace = '/tmp'\n")
    target.symlink_to(elsewhere)
    monkeypatch.chdir(root)
    code, status, err = _status(capsys)
    assert code == cli.EXIT_POLICY and status is None
    assert "refusing" in err


def test_approval_status_is_only_on_the_read_entry_point(
    project: Path, approved: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (approved / config.approved_copy_name(project)).write_bytes(
        (project / config.DEFAULT_RELATIVE_PATH).read_bytes()
    )
    _nothing_runs(monkeypatch)
    assert cli.main(["--caller", "security-issue-sync", "approval-status"]) == cli.EXIT_POLICY
    assert "approved" not in capsys.readouterr().out


REPO_ROOT = Path(__file__).resolve().parents[3]
# The copy command names the approved file; capture the placeholder it uses.
APPROVAL_TARGET = re.compile(r"(?:apache-magpie/vetted-ops|<approved_dir>)/<([^>]+)>\.toml")


def _repo_markdown() -> list[Path]:
    """The Markdown git tracks in the repository, or every file where there is no git.

    Untracked and ignored files are not the repository's docs: a scan report
    or a scratch note left in a developer's checkout failed these checks
    there and nowhere else. An export without git (a `git archive` of a PR
    head) holds tracked files only, so there the whole tree is the answer.
    """
    try:
        listed = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "ls-files", "-z", "--", "*.md"],
            capture_output=True,
            check=True,
        ).stdout
    except OSError, subprocess.CalledProcessError:
        return sorted(REPO_ROOT.rglob("*.md"))
    paths = (REPO_ROOT / name for name in listed.decode().split("\0") if name)
    return sorted(path for path in paths if path.is_file())


@pytest.mark.repo_docs
def test_rendered_approval_command_names_the_defined_placeholder() -> None:
    """Every approval command uses `<project>`, the one name the README defines.

    The sandbox cannot list the approved directory, so a skill told to use
    "the earlier copy's name" cannot fill it in and hands the user a placeholder.
    """
    found: dict[str, str] = {}
    for path in _repo_markdown():
        rel = path.relative_to(REPO_ROOT).as_posix()
        if rel.startswith((".git/", ".apache-magpie/")) or "/node_modules/" in rel:
            continue
        for match in APPROVAL_TARGET.finditer(path.read_text(encoding="utf-8")):
            found[f"{rel}: <{match.group(1)}>"] = match.group(1)
    assert found, "no approval command found; the pattern no longer matches the docs"
    assert {k for k, v in found.items() if v != "project"} == set()
    readme = (REPO_ROOT / "tools" / "vetted-ops" / "README.md").read_text(encoding="utf-8")
    assert "`<project>` names the checkout" in readme


def _manifest(root: Path, short_name: str) -> None:
    manifest = root / ".apache-magpie-overrides" / "project.md"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(
        f"| Key | Value |\n|---|---|\n| `short_name` | `{short_name}` (derived from repo name) |\n"
    )


def _digest(root: Path) -> str:
    return hashlib.sha256(os.path.realpath(root).encode()).hexdigest()[:16]


def _linked_worktree(main: Path, worktree: Path, *, registered: bool = True) -> None:
    """A linked worktree of the main checkout ``main``, as git lays one out (and registers it)."""
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    (main / ".git" / "worktrees" / "wt" / "commondir").write_text("../..\n")
    worktree.mkdir(parents=True)
    (worktree / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n")
    if registered:
        (main / ".git" / "worktrees" / "wt" / "gitdir").write_text(f"{worktree / '.git'}\n")


def test_a_forged_worktree_pointer_does_not_borrow_the_main_checkouts_copy(tmp_path: Path) -> None:
    """A `.git` file is the agent's to write; git's registration in the main checkout is not."""
    main, forged = tmp_path / "product", tmp_path / "planted"
    _linked_worktree(main, forged, registered=False)
    assert config.approved_copy_name(forged) == f"planted-{_digest(forged)}.toml"
    # Registered for another path: still not this directory's main checkout.
    (main / ".git" / "worktrees" / "wt" / "gitdir").write_text(f"{tmp_path / 'elsewhere' / '.git'}\n")
    assert config.approved_copy_name(forged) == f"planted-{_digest(forged)}.toml"
    (main / ".git" / "worktrees" / "wt" / "gitdir").write_text(f"{forged / '.git'}\n")
    assert config.approved_copy_name(forged) == config.approved_copy_name(main)


def test_a_git_link_to_a_registered_worktree_does_not_borrow_its_approval(tmp_path: Path) -> None:
    """Resolving `.git` would match git's pointer back to the real worktree; only the file itself counts."""
    main, worktree = tmp_path / "product", tmp_path / "some-branch"
    _linked_worktree(main, worktree)
    planted = tmp_path / "planted"
    planted.mkdir()
    (planted / ".git").symlink_to(worktree / ".git")
    assert config.approved_copy_name(worktree) == config.approved_copy_name(main)
    assert config.approved_copy_name(planted) == f"planted-{_digest(planted)}.toml"


def test_the_digest_is_long_enough_that_paths_cannot_be_searched_into_a_collision(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    assert config.approved_copy_name(root) == f"project-{_digest(root)}.toml"
    assert len(_digest(root)) == 16


def test_approved_copy_name_is_the_checkout_name_and_its_path_digest(tmp_path: Path) -> None:
    root = tmp_path / "Foo-Project"
    root.mkdir()
    _manifest(root, "Magpie")  # the manifest does not name the copy
    assert config.approved_copy_name(root) == f"foo-project-{_digest(root)}.toml"


def test_a_linked_worktree_shares_its_main_checkouts_copy(tmp_path: Path) -> None:
    main, worktree = tmp_path / "product", tmp_path / "some-branch"
    _linked_worktree(main, worktree)
    assert config.approved_copy_name(worktree) == config.approved_copy_name(main)
    assert config.approved_copy_name(main) == f"product-{_digest(main)}.toml"


def test_worktrees_of_a_bare_repository_stand_on_their_own(tmp_path: Path) -> None:
    """No main checkout holds a policy to be authoritative, so each worktree is its own checkout."""
    bare = tmp_path / "product.git"
    for name in ("one", "two"):
        (bare / "worktrees" / name).mkdir(parents=True)
        (bare / "worktrees" / name / "commondir").write_text("../..\n")
        tree = tmp_path / name
        tree.mkdir()
        (tree / ".git").write_text(f"gitdir: {bare / 'worktrees' / name}\n")
    assert config.approved_copy_name(tmp_path / "one") == f"one-{_digest(tmp_path / 'one')}.toml"
    assert config.approved_copy_name(tmp_path / "one") != config.approved_copy_name(tmp_path / "two")


def test_a_symlinked_checkout_gets_one_name(tmp_path: Path) -> None:
    real = tmp_path / "apache-magpie"
    real.mkdir()
    link = tmp_path / "current"
    link.symlink_to(real)
    assert config.approved_copy_name(link) == config.approved_copy_name(real)


@pytest.mark.parametrize("hostile", [".hidden", "a b", "foo.bar", "-rf", "$(x)"])
def test_approved_copy_name_never_suggests_an_unsafe_name(tmp_path: Path, hostile: str) -> None:
    """The checkout name is agent-chosen and the name lands in a `cp` the user runs."""
    root = tmp_path / hostile
    root.mkdir()
    name = config.approved_copy_name(root)
    assert name == f"policy-{_digest(root)}.toml"


def test_a_long_checkout_name_is_cut_to_fit_the_slug(tmp_path: Path) -> None:
    root = tmp_path / ("a" * 100)
    root.mkdir()
    name = config.approved_copy_name(root)
    assert len(name.removesuffix(".toml")) == 64 and name.endswith(f"-{_digest(root)}.toml")


def test_projects_sharing_a_short_name_get_distinct_copies(tmp_path: Path) -> None:
    """A project and its private tracker can share `short_name` and `[repos]`; one approval must not replace the other."""
    public, private = tmp_path / "magpie", tmp_path / "magpie-security"
    _manifest(public, "Magpie")
    _manifest(private, "Magpie")
    assert config.approved_copy_name(public) != config.approved_copy_name(private)


def test_one_checkout_name_in_two_places_gets_distinct_copies(tmp_path: Path) -> None:
    one, two = tmp_path / "a" / "magpie", tmp_path / "b" / "magpie"
    one.mkdir(parents=True)
    two.mkdir(parents=True)
    assert config.approved_copy_name(one) != config.approved_copy_name(two)


def test_the_approval_command_runs_the_approver_from_the_checkout(tmp_path: Path) -> None:
    root = tmp_path / "x; touch pwned #"
    assert config.approval_command(root) == (
        f"cd '{root}' && ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-approve"
    )


@pytest.mark.parametrize("name", ["checkout.toml", "acme.toml", "magpie.toml", "policy.toml"])
def test_a_copy_under_another_name_does_not_approve(
    project: Path, approved: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """A stale or foreign copy must not keep approving: restoring its bytes would undo a later approval."""
    (approved / name).write_bytes((project / config.DEFAULT_RELATIVE_PATH).read_bytes())
    _nothing_runs(monkeypatch)
    assert (
        cli.main(["--caller", "security-issue-sync", "issue-add-label", "7", "needs triage"])
        == cli.EXIT_POLICY
    )


def test_another_checkouts_approval_does_not_approve_the_same_bytes_here(
    project: Path, approved: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    data = (project / config.DEFAULT_RELATIVE_PATH).read_bytes()
    (approved / config.approved_copy_name(elsewhere)).write_bytes(data)
    _nothing_runs(monkeypatch)
    assert (
        cli.main(["--caller", "security-issue-sync", "issue-add-label", "7", "needs triage"])
        == cli.EXIT_POLICY
    )


def _main_and_worktree(tmp_path: Path) -> tuple[Path, Path, str]:
    """A main checkout and a linked worktree holding the same policy."""
    main, worktree = tmp_path / "product", tmp_path / "some-branch"
    _linked_worktree(main, worktree)
    workspace = tmp_path / "scratch"
    workspace.mkdir(mode=0o700)
    policy = POLICY.format(workspace=workspace)
    for root in (main, worktree):
        (root / config.DEFAULT_RELATIVE_PATH).parent.mkdir(parents=True)
        (root / config.DEFAULT_RELATIVE_PATH).write_text(policy)
    return main, worktree, policy


def test_a_linked_worktree_reuses_the_main_checkouts_approval(tmp_path: Path, approved: Path) -> None:
    main, worktree, policy = _main_and_worktree(tmp_path)
    (approved / config.approved_copy_name(main)).write_text(policy)
    assert config.load(cwd=worktree, approved_only=True).upstream_repo == "acme/product"


def test_a_worktree_that_changes_the_policy_is_sent_to_the_main_checkout(
    tmp_path: Path, approved: Path
) -> None:
    """The main checkout is authoritative: the refusal points there, not at the worktree's policy."""
    main, worktree, policy = _main_and_worktree(tmp_path)
    (approved / config.approved_copy_name(main)).write_text(policy)
    changed = policy.replace("needs triage", "needs triage!")
    (worktree / config.DEFAULT_RELATIVE_PATH).write_text(changed)
    with pytest.raises(config.ConfigError, match="not an approved copy") as refused:
        config.load(cwd=worktree, approved_only=True)
    message = str(refused.value)
    assert f"This is a worktree of {os.path.realpath(main)}" in message
    assert f"cd {os.path.realpath(main)} && {config.APPROVE_ENTRY}" in message
    assert f"cp {os.path.realpath(main) / config.DEFAULT_RELATIVE_PATH}" in message
    assert str(worktree / config.DEFAULT_RELATIVE_PATH) not in message.split("approve it with:")[1]


def test_approval_status_in_a_diverged_worktree_explains_instead_of_offering_a_command(
    tmp_path: Path, approved: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Approving the main checkout would not cover this worktree's policy, so no command is offered."""
    main, worktree, policy = _main_and_worktree(tmp_path)
    (approved / config.approved_copy_name(main)).write_text(policy)
    (worktree / config.DEFAULT_RELATIVE_PATH).write_text(policy.replace("needs triage", "needs triage!"))
    monkeypatch.chdir(worktree)
    _, status, _ = _status(capsys)
    assert status is not None and status["approved"] is False
    assert status["approve_command"] is None
    assert f"This is a worktree of {os.path.realpath(main)}" in str(status["note"])
    # Same policy as the main checkout but not yet approved there: the command is offered.
    (worktree / config.DEFAULT_RELATIVE_PATH).write_text(policy)
    (approved / config.approved_copy_name(main)).unlink()
    _, status, _ = _status(capsys)
    assert status is not None and status["approve_command"] == config.approval_command(worktree)
    assert status["note"] is None


def test_approve_from_a_worktree_approves_the_main_checkouts_policy(
    tmp_path: Path,
    approved: Path,
    monkeypatch: pytest.MonkeyPatch,
    terminal: Callable[[str], None],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Approving in a worktree must never replace the approval main and its other worktrees rely on."""
    main, worktree, policy = _main_and_worktree(tmp_path)
    (worktree / config.DEFAULT_RELATIVE_PATH).write_text(policy.replace("needs triage", "needs triage!"))
    monkeypatch.chdir(worktree)
    terminal("y")
    assert approve.main([]) == approve.EXIT_APPROVED
    assert (approved / config.approved_copy_name(main)).read_text() == policy
    out = capsys.readouterr().out
    assert "This is a worktree of" in out and "differs from it" in out
    config.load(cwd=main, approved_only=True)
    with pytest.raises(config.ConfigError, match="not an approved copy"):
        config.load(cwd=worktree, approved_only=True)


@pytest.fixture()
def terminal(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    """Pretend to be an interactive terminal whose user answers ``answer``."""

    def answer(text: str) -> None:
        monkeypatch.setattr(approve.sys.stdin, "isatty", lambda: True, raising=False)
        monkeypatch.setattr(approve.sys.stdout, "isatty", lambda: True, raising=False)
        monkeypatch.setattr("builtins.input", lambda _prompt="": text)

    return answer


def test_approve_refuses_without_a_terminal(
    project: Path, approved: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An agent's shell has no terminal; approving is the user's act."""
    assert approve.main([]) == approve.EXIT_REFUSED
    assert "interactive terminal" in capsys.readouterr().err
    assert list(approved.iterdir()) == []


def test_approve_writes_the_checkouts_copy_on_yes(
    project: Path, approved: Path, terminal: Callable[[str], None], capsys: pytest.CaptureFixture[str]
) -> None:
    terminal("y")
    assert approve.main([]) == approve.EXIT_APPROVED
    target = approved / config.approved_copy_name(project)
    assert target.read_bytes() == (project / config.DEFAULT_RELATIVE_PATH).read_bytes()
    assert target.stat().st_mode & 0o777 == 0o600
    assert "acme/tracker" in capsys.readouterr().out  # the policy was shown before the question
    assert config.load(cwd=project, approved_only=True).tracker_repo == "acme/tracker"


def test_approve_shows_the_diff_and_declines_on_no(
    project: Path, approved: Path, terminal: Callable[[str], None], capsys: pytest.CaptureFixture[str]
) -> None:
    target = approved / config.approved_copy_name(project)
    old = (project / config.DEFAULT_RELATIVE_PATH).read_bytes().replace(b"issue-comment", b"issue-close")
    target.write_bytes(old)
    terminal("n")
    assert approve.main([]) == approve.EXIT_DECLINED
    out = capsys.readouterr().out
    assert (
        '-"security-issue-sync" = ["issue-view", "issue-add-label", "issue-close", "body-field-get"]' in out
    )
    assert target.read_bytes() == old


def test_approve_reports_an_already_approved_policy(
    project: Path, approved: Path, terminal: Callable[[str], None], capsys: pytest.CaptureFixture[str]
) -> None:
    (approved / config.approved_copy_name(project)).write_bytes(
        (project / config.DEFAULT_RELATIVE_PATH).read_bytes()
    )
    terminal("n")
    assert approve.main([]) == approve.EXIT_APPROVED
    assert "Already approved" in capsys.readouterr().out


def test_approve_refuses_an_invalid_policy(
    project: Path, approved: Path, terminal: Callable[[str], None], capsys: pytest.CaptureFixture[str]
) -> None:
    (project / config.DEFAULT_RELATIVE_PATH).write_text("workspace = 3\n")
    terminal("y")
    assert approve.main([]) == approve.EXIT_REFUSED
    assert list(approved.iterdir()) == []


def test_no_sandbox_exclusion_covers_the_approver() -> None:
    """Run outside the sandbox, an agent could approve its own policy edits."""
    excluded = [
        pattern
        for path in (
            REPO_ROOT / ".claude" / "settings.json",
            REPO_ROOT / "tools" / "agent-isolation" / "claude-settings.local.template.json",
        )
        for pattern in json.loads(path.read_text()).get("sandbox", {}).get("excludedCommands", [])
    ]
    assert any("vetted-op" in p for p in excluded), "the vetted-ops exclusions moved; point this test at them"

    def matches(pattern: str, command: str) -> bool:
        """Claude Code's rule, as agent-guard models it: `prefix:*`, a glob (`prefix *` also bare), or a prefix."""
        pattern = pattern.strip()
        if pattern.endswith(":*"):
            return command == pattern[:-2] or command.startswith(pattern[:-2] + " ")
        if "*" in pattern:
            return fnmatch.fnmatchcase(command, pattern) or (
                pattern.endswith(" *") and command == pattern[:-2]
            )
        return command == pattern or command.startswith(pattern + " ")

    for launcher in ("uvx --from", "uv run --project"):
        for command in (f"{launcher} ~/.claude/magpie/vetted-ops vetted-op-approve", "vetted-op-approve"):
            for line in (command, f"{command} --help"):
                assert not [p for p in excluded if matches(p, line)], line
