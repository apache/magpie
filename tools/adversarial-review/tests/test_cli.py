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
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

from adversarial_review import main
from adversarial_review.cli import build_parser
from adversarial_review.prompt import without_filters


def test_help_lists_subcommands(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "detect" in out and "run" in out


def test_no_subcommand_is_a_usage_error():
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


FINDING = {
    "severity": "high",
    "file": "app.py",
    "line": 2,
    "claim": "f() returns the wrong value",
    "evidence": "return 2",
}


def _stubs(make, ran: Path):
    touch = f"open({str(ran)!r} + '/' + __import__('os').path.basename(__import__('sys').argv[0]), 'w')\n"
    make(
        "codex",
        touch + "import json, sys\na = sys.argv\n"
        f"open(a[a.index('-o') + 1], 'w').write(json.dumps({{'findings': [{FINDING!r}]}}))\n",
    )
    make(
        "copilot",
        touch + "import json\n"
        f"print('Review:\\n```json\\n' + json.dumps({{'findings': [{{**{FINDING!r}, 'line': 3, "
        "'claim': 'f returns a wrong value'}]}) + '\\n```')\n",
    )
    make("agy", touch + "import sys; sys.stderr.write('Please log in first\\n'); sys.exit(1)\n")
    make("claude", touch + "raise SystemExit('claude must not run: it is self')\n")


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "adopter"
    (root / ".apache-magpie-local").mkdir(parents=True)
    (root / ".apache-magpie-local" / "adversarial-review.md").write_text(
        "```yaml\nadversarial_review:\n  reviewers: [codex, copilot, antigravity, claude]\n```\n",
        encoding="utf-8",
    )
    return root


def test_conflicting_markers_require_an_explicit_self(stub_bin, git_repo, capsys):
    markers = {"PI_SESSION_ID": "p", "CODEX_THREAD_ID": "c"}
    bin_dir, make = stub_bin
    make("pi", """print('{"findings": []}')""")
    assert main(["detect"], env={**markers, "PATH": ""}) == 0
    assert json.loads(capsys.readouterr().out)["self"] is None

    repo = str(git_repo)
    args = ["run", "--project-root", repo, "--repo-dir", repo, "--base", "main", "--reviewers", "pi"]
    env = {**markers, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    assert main(args, env=env) == 2
    assert "--self" in capsys.readouterr().err
    for override, status in [("pi", "skipped"), ("none", "ok")]:
        assert main([*args, "--self", override], env=env) == 0
        assert json.loads(capsys.readouterr().out)["reviewers"][0]["status"] == status


def test_run_end_to_end(stub_bin, git_repo, tmp_path, capsys):
    bin_dir, make = stub_bin
    ran = tmp_path / "ran"
    ran.mkdir()
    _stubs(make, ran)
    body = tmp_path / "body.md"
    body.write_text("Return 2.", encoding="utf-8")
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "CLAUDECODE": "1", "AI_AGENT": "claude-code"}
    code = main(
        [
            "run",
            "--project-root",
            str(_project(tmp_path)),
            "--repo-dir",
            str(git_repo),
            "--base",
            "main",
            "--title",
            "Fix f",
            "--body-file",
            str(body),
        ],
        env=env,
    )
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["self"] == "claude" and report["files"] == ["app.py"]
    assert [(r["name"], r["status"]) for r in report["reviewers"]] == [
        ("codex", "ok"),
        ("copilot", "ok"),
        ("antigravity", "unavailable"),
        ("claude", "skipped"),
    ]
    [finding] = report["findings"]
    assert finding["reviewers"] == ["codex", "copilot"]
    assert sorted(p.name for p in ran.iterdir()) == ["agy", "codex", "copilot"]
    assert "untrusted" in report["note"]


def test_empty_diff_runs_no_reviewer(stub_bin, git_repo, tmp_path, capsys):
    bin_dir, make = stub_bin
    ran = tmp_path / "ran"
    ran.mkdir()
    _stubs(make, ran)
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    code = main(
        ["run", "--project-root", str(_project(tmp_path)), "--repo-dir", str(git_repo), "--base", "change"],
        env=env,
    )
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert list(ran.iterdir()) == [] and report["reviewers"] == []
    assert any("empty diff" in w for w in report["warnings"])


def test_no_reviewers_configured_warns(git_repo, tmp_path, capsys):
    code = main(
        ["run", "--project-root", str(tmp_path), "--repo-dir", str(git_repo), "--base", "main"],
        env={"PATH": os.environ["PATH"]},
    )
    assert code == 0
    assert any("no reviewers configured" in w for w in json.loads(capsys.readouterr().out)["warnings"])


def test_reviewers_flag_overrides_config_and_rejects_unknown(git_repo, tmp_path, capsys):
    code = main(
        [
            "run",
            "--reviewers",
            "codex,vim",
            "--project-root",
            str(tmp_path),
            "--repo-dir",
            str(git_repo),
            "--base",
            "main",
        ],
        env={"PATH": os.environ["PATH"]},
    )
    assert code == 2 and "unknown reviewer" in capsys.readouterr().err


def test_bad_target_is_a_usage_error(git_repo, tmp_path, capsys):
    code = main(
        ["run", "--target", "tag:v1", "--project-root", str(tmp_path), "--repo-dir", str(git_repo)],
        env={"PATH": os.environ["PATH"]},
    )
    assert code == 2 and "--target" in capsys.readouterr().err


def test_run_accepts_no_free_form_context_option():
    """The privacy boundary, at the CLI: these are the only inputs `run` takes."""
    dests = set(vars(build_parser().parse_args(["run"]))) - {"command"}
    assert dests == {
        "reviewers",
        "project_root",
        "repo_dir",
        "target",
        "base",
        "repo",
        "title",
        "body_file",
        "timeout_minutes",
        "self_name",
        "allow_tracker_checkout",
    }


@pytest.mark.parametrize("minutes", ["0", "-1"])
def test_non_positive_timeout_is_a_usage_error(git_repo, tmp_path, capsys, minutes):
    code = main(
        [
            "run",
            "--timeout-minutes",
            minutes,
            "--project-root",
            str(tmp_path),
            "--repo-dir",
            str(git_repo),
            "--base",
            "main",
        ],
        env={"PATH": os.environ["PATH"]},
    )
    assert code == 2 and "--timeout-minutes" in capsys.readouterr().err


def test_truncated_diff_is_flagged_in_the_report(stub_bin, tmp_path, capsys):
    bin_dir, make = stub_bin
    make(
        "codex",
        "import json, sys\na = sys.argv\nopen(a[a.index('-o') + 1], 'w').write(json.dumps({'findings': []}))\n",
    )
    diff = tmp_path / "big.diff"
    diff.write_text("diff --git a/x b/x\n" + "+" * 500_000 + "\n", encoding="utf-8")
    code = main(
        [
            "run",
            "--reviewers",
            "codex",
            "--target",
            f"diff:{diff}",
            "--project-root",
            str(tmp_path),
            "--repo-dir",
            str(tmp_path),
        ],
        env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
    )
    report = json.loads(capsys.readouterr().out)
    assert code == 0 and report["truncated"] is True
    assert any("truncated" in w for w in report["warnings"])
    assert report["reviewers"][0]["status"] == "ok"


@pytest.mark.parametrize("empty", [True, False])
def test_an_empty_repo_dir_is_flagged_in_the_report(stub_bin, tmp_path, capsys, empty):
    bin_dir, make = stub_bin
    make(
        "codex",
        "import json, sys\na = sys.argv\nopen(a[a.index('-o') + 1], 'w').write(json.dumps({'findings': []}))\n",
    )
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    if not empty:
        (repo_dir / "app.py").write_text("x = 1\n", encoding="utf-8")
    diff = tmp_path / "change.diff"
    diff.write_text("diff --git a/x b/x\n+x\n", encoding="utf-8")
    code = main(
        [
            "run",
            "--reviewers",
            "codex",
            "--target",
            f"diff:{diff}",
            "--project-root",
            str(tmp_path),
            "--repo-dir",
            str(repo_dir),
        ],
        env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
    )
    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert any("--repo-dir is empty" in w for w in report["warnings"]) is empty
    assert report["reviewers"][0]["status"] == "ok"


def test_unrunnable_git_is_a_usage_error_not_a_traceback(stub_bin, git_repo, tmp_path, capsys):
    bin_dir, _ = stub_bin
    broken = bin_dir / "git"
    broken.write_text("not a program", encoding="utf-8")
    broken.chmod(0o755)  # executable but not a valid binary: exec fails with OSError
    code = main(
        ["run", "--project-root", str(tmp_path), "--repo-dir", str(git_repo), "--base", "main"],
        env={"PATH": str(bin_dir)},
    )
    assert code == 2 and "git" in capsys.readouterr().err


def test_inputs_outside_repo_and_tmp_are_refused(git_repo, tmp_path, capsys, monkeypatch):
    """The tool runs outside the sandbox and sends these files to other models."""
    from adversarial_review import cli

    monkeypatch.setattr(cli, "_input_roots", lambda repo_dir: [repo_dir.resolve()])
    secret = tmp_path / "elsewhere" / "id_rsa"
    secret.parent.mkdir()
    secret.write_text("PRIVATE KEY", encoding="utf-8")
    for extra in (["--body-file", str(secret)], ["--target", f"diff:{secret}"]):
        code = main(
            [
                "run",
                "--reviewers",
                "codex",
                "--project-root",
                str(tmp_path),
                "--repo-dir",
                str(git_repo),
                "--base",
                "main",
                *extra,
            ],
            env={"PATH": os.environ["PATH"]},
        )
        assert (
            code == 2 and "must be inside the repository or a temporary directory" in capsys.readouterr().err
        )


@pytest.mark.skipif(os.name != "posix", reason="Windows has only the directory the variables name")
@pytest.mark.parametrize("name", ["TMPDIR", "TEMP", "TMP"])
def test_a_variable_does_not_add_a_temporary_directory(tmp_path, monkeypatch, name):
    from adversarial_review import cli

    before = cli._temp_roots()
    for other in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.delenv(other, raising=False)
    monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setattr(tempfile, "tempdir", None)
    assert Path(tempfile.gettempdir()) == tmp_path  # the variable is in effect
    assert cli._temp_roots() == before
    assert tmp_path.resolve() not in before


@pytest.mark.skipif(sys.platform != "darwin", reason="only macOS has a temporary directory per user")
def test_the_per_user_temporary_directory_counts_on_macos():
    from adversarial_review import cli

    assert any(root.is_relative_to("/private/var/folders") for root in cli._temp_roots())


def test_body_file_in_the_temp_dir_is_accepted(git_repo, tmp_path, capsys):
    body = tmp_path / "pr-body.md"  # pytest's tmp_path lives under the system temp dir
    body.write_text("Deny by default.", encoding="utf-8")
    code = main(
        [
            "run",
            "--project-root",
            str(tmp_path),
            "--repo-dir",
            str(git_repo),
            "--base",
            "main",
            "--body-file",
            str(body),
        ],
        env={"PATH": os.environ["PATH"]},
    )
    assert code == 0


def _make_tracker_checkout(repo: Path) -> None:
    import subprocess

    subprocess.run(
        ["git", "-C", str(repo), "remote", "add", "origin", "git@github.com:acme/tracker.git"], check=True
    )
    (repo / ".apache-magpie-overrides").mkdir()
    (repo / ".apache-magpie-overrides" / "project.md").write_text(
        "| `tracker_repo` | `acme/tracker` | private |\n", encoding="utf-8"
    )


def test_run_refuses_the_tracker_checkout(stub_bin, git_repo, tmp_path, capsys):
    """Reviewers can read every file in --repo-dir; the tracker's are private."""
    bin_dir, make = stub_bin
    ran = tmp_path / "ran"
    ran.mkdir()
    _stubs(make, ran)
    _make_tracker_checkout(git_repo)
    code = main(
        [
            "run",
            "--reviewers",
            "codex",
            "--project-root",
            str(tmp_path),
            "--repo-dir",
            str(git_repo),
            "--base",
            "main",
        ],
        env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
    )
    assert code == 2 and "refusing to run" in capsys.readouterr().err
    assert list(ran.iterdir()) == []


def test_allow_tracker_checkout_runs_and_still_warns(stub_bin, git_repo, tmp_path, capsys):
    bin_dir, make = stub_bin
    ran = tmp_path / "ran"
    ran.mkdir()
    _stubs(make, ran)
    _make_tracker_checkout(git_repo)
    code = main(
        [
            "run",
            "--reviewers",
            "codex",
            "--allow-tracker-checkout",
            "--project-root",
            str(tmp_path),
            "--repo-dir",
            str(git_repo),
            "--base",
            "main",
        ],
        env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
    )
    report = json.loads(capsys.readouterr().out)
    assert code == 0 and any("acme/tracker" in w for w in report["warnings"])


def _run_on(
    repo_dir: Path, tmp_path: Path, home: Path | None = None, extra: dict[str, str] | None = None
) -> int:
    """`run` over a one-line diff file with no reviewers configured."""
    diff = tmp_path / "change.diff"
    diff.write_text("diff --git a/x b/x\n+x\n", encoding="utf-8")
    env = {"PATH": os.environ["PATH"], **({"HOME": str(home)} if home else {}), **(extra or {})}
    return main(
        ["run", "--target", f"diff:{diff}", "--project-root", str(tmp_path), "--repo-dir", str(repo_dir)],
        env=env,
    )


def _outside_temp(monkeypatch) -> None:
    """Check --repo-dir as if it were outside the temporary directory; input files stay accepted there."""
    from adversarial_review import cli

    roots = cli._temp_roots()
    monkeypatch.setattr(cli, "_input_roots", lambda repo_dir: [repo_dir.resolve(), *roots])
    monkeypatch.setattr(cli, "_temp_roots", lambda: [])


@pytest.mark.parametrize("which", ["home", "parent"])
def test_repo_dir_at_or_above_home_is_refused(tmp_path, capsys, which):
    home = tmp_path / "users" / "me"
    (home / "notes").mkdir(parents=True)
    repo_dir = home if which == "home" else home.parent
    assert _run_on(repo_dir, tmp_path, home) == 2
    assert "home directory or a directory above it" in capsys.readouterr().err


def test_repo_dir_that_is_neither_a_work_tree_nor_temporary_is_refused(tmp_path, capsys, monkeypatch):
    _outside_temp(monkeypatch)
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "app.py").write_text("x = 1\n", encoding="utf-8")
    assert _run_on(plain, tmp_path) == 2
    assert "neither a git work tree nor a directory under the temporary directory" in capsys.readouterr().err


@pytest.mark.parametrize("outside_temp", [False, True])
def test_repo_dir_in_a_work_tree_rooted_at_home_is_refused(
    git_repo, tmp_path, capsys, monkeypatch, outside_temp
):
    if outside_temp:
        _outside_temp(monkeypatch)
    sub = git_repo / "sub"
    sub.mkdir()
    assert _run_on(sub, tmp_path, home=git_repo) == 2
    assert f"is in the git work tree {git_repo.resolve()}" in capsys.readouterr().err


def test_temp_dir_inside_a_work_tree_rooted_at_home_is_refused(tmp_path, capsys, monkeypatch):
    """A temporary directory under a home that is itself a work tree (TMPDIR=$HOME/tmp)."""
    import subprocess

    from adversarial_review import cli

    home = tmp_path / "home"
    export = home / "tmp" / "export"
    export.mkdir(parents=True)
    (export / "app.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(home)], check=True)
    monkeypatch.setattr(cli, "_temp_roots", lambda: [(home / "tmp").resolve()])
    assert _run_on(export, tmp_path, home=home) == 2
    assert f"is in the git work tree {home.resolve()}" in capsys.readouterr().err


def test_git_variables_do_not_choose_the_work_tree(git_repo, tmp_path, capsys):
    """GIT_DIR / GIT_WORK_TREE naming another repository do not change which work tree is checked."""
    import subprocess

    home = tmp_path / "home"
    sub = home / "sub"
    sub.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(home)], check=True)
    extra = {
        "GIT_DIR": str(git_repo / ".git"),
        "GIT_WORK_TREE": str(git_repo),
        "GIT_CEILING_DIRECTORIES": str(home),
    }
    assert _run_on(sub, tmp_path, home=home, extra=extra) == 2
    assert f"is in the git work tree {home.resolve()}" in capsys.readouterr().err


def test_reviewers_run_in_the_checked_real_path(stub_bin, git_repo, tmp_path, capsys):
    """A --repo-dir given through a symlink is checked and used as its real path.

    Codex runs from an empty directory outside the tree and learns the tree's
    path from the prompt, so the path the prompt names is the real one.
    """
    bin_dir, make = stub_bin
    seen = tmp_path / "seen"
    make(
        "codex",
        "import json, os, re, sys\na = sys.argv\n"
        "named = re.search(r'The repository under review is at (.+?)\\. Read', sys.stdin.read()).group(1)\n"
        f"open({str(seen)!r}, 'w').write(os.getcwd() + '\\n' + named)\n"
        "open(a[a.index('-o') + 1], 'w').write(json.dumps({'findings': []}))\n",
    )
    link = tmp_path / "link"
    link.symlink_to(git_repo, target_is_directory=True)
    code = main(
        [
            "run",
            "--reviewers",
            "codex",
            "--project-root",
            str(tmp_path),
            "--repo-dir",
            str(link),
            "--base",
            "main",
        ],
        env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
    )
    assert code == 0, capsys.readouterr().err
    real = str(git_repo.resolve())
    cwd, named = seen.read_text(encoding="utf-8").splitlines()
    assert named == real
    assert not Path(cwd).resolve().is_relative_to(git_repo.resolve())


@pytest.mark.skipif(os.name == "nt", reason="no password database")
def test_account_home_is_refused_when_home_points_elsewhere(tmp_path, capsys, monkeypatch):
    import pwd
    import types

    account = tmp_path / "account"
    (account / "notes").mkdir(parents=True)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.setenv("HOME", str(elsewhere))
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: types.SimpleNamespace(pw_dir=str(account)))
    assert _run_on(account, tmp_path, home=elsewhere) == 2
    assert "home directory or a directory above it" in capsys.readouterr().err


def test_missing_repo_dir_is_refused(tmp_path, capsys):
    assert _run_on(tmp_path / "absent", tmp_path) == 2
    assert "is not a directory" in capsys.readouterr().err


@pytest.mark.parametrize("outside_temp", [False, True])
def test_linked_worktree_is_accepted(git_repo, tmp_path, capsys, monkeypatch, outside_temp):
    import subprocess

    if outside_temp:
        _outside_temp(monkeypatch)
    worktree = tmp_path / "linked"
    subprocess.run(
        ["git", "-C", str(git_repo), "worktree", "add", "-q", str(worktree), "main"],
        check=True,
        capture_output=True,
    )
    assert _run_on(worktree, tmp_path) == 0
    assert "no reviewers configured" in capsys.readouterr().out


def test_git_archive_export_is_accepted(git_repo, tmp_path, capsys):
    import subprocess
    import tarfile

    archive = tmp_path / "head.tar"
    subprocess.run(
        ["git", "-C", str(git_repo), "archive", "--format=tar", "-o", str(archive), "change"], check=True
    )
    export = tmp_path / "export"
    export.mkdir()
    with tarfile.open(archive) as tar:
        tar.extractall(export, filter="data")
    assert _run_on(export, tmp_path) == 0
    assert "no reviewers configured" in capsys.readouterr().out


def _other_repo(tmp_path: Path) -> Path:
    """A second repo on branch ``change``, one commit ahead of ``main``, touching other.py."""
    import subprocess

    other = tmp_path / "other"
    other.mkdir()

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(other), *args], check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.org")
    git("config", "user.name", "T")
    git("config", "commit.gpgsign", "false")
    (other / "other.py").write_text("a = 1\n", encoding="utf-8")
    git("add", "other.py")
    git("commit", "-q", "-m", "base")
    git("checkout", "-q", "-b", "change")
    (other / "other.py").write_text("a = 2\n", encoding="utf-8")
    git("commit", "-q", "-am", "change")
    return other


def test_git_variables_reach_neither_the_diff_nor_the_reviewers(stub_bin, git_repo, tmp_path, capsys):
    """With GIT_DIR / GIT_WORK_TREE naming another repo, the diff still comes from --repo-dir."""
    bin_dir, make = stub_bin
    seen = tmp_path / "seen-env"
    make(
        "codex",
        "import json, os, sys\na = sys.argv\n"
        f"open({str(seen)!r}, 'w').write(','.join(sorted(k for k in os.environ if k.startswith('GIT_'))))\n"
        "open(a[a.index('-o') + 1], 'w').write(json.dumps({'findings': []}))\n",
    )
    other = _other_repo(tmp_path)
    code = main(
        [
            "run",
            "--reviewers",
            "codex",
            "--project-root",
            str(tmp_path),
            "--repo-dir",
            str(git_repo),
            "--base",
            "main",
        ],
        env={
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "GIT_DIR": str(other / ".git"),
            "GIT_WORK_TREE": str(other),
        },
    )
    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert report["files"] == ["app.py"]
    # Only the pins reach the reviewers, never GIT_DIR or GIT_WORK_TREE. A filter
    # driver of the machine's own configuration (Git LFS) is switched off among them.
    expected = without_filters({"PATH": os.environ["PATH"]}, git_repo)
    assert seen.read_text(encoding="utf-8") == ",".join(sorted(k for k in expected if k.startswith("GIT_")))


def test_reviewers_get_the_filter_drivers_switched_off(stub_bin, git_repo, tmp_path, capsys):
    bin_dir, make = stub_bin
    seen = tmp_path / "seen-filter"
    make(
        "codex",
        "import json, subprocess, sys\na = sys.argv\n"
        f"shown = subprocess.run(['git', '-C', {str(git_repo)!r}, 'config', 'filter.p.clean'], capture_output=True)\n"
        f"open({str(seen)!r}, 'wb').write(shown.stdout)\n"
        "open(a[a.index('-o') + 1], 'w').write(json.dumps({'findings': []}))\n",
    )
    with open(git_repo / ".git" / "config", "a", encoding="utf-8") as config:
        config.write('[filter "p"]\n\tclean = cat\n')
    args = ["run", "--reviewers", "codex", "--project-root", str(tmp_path)]
    args += ["--repo-dir", str(git_repo), "--base", "main"]
    code = main(args, env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"})
    capsys.readouterr()
    assert code == 0
    assert seen.read_bytes() == b"\n"


@pytest.mark.parametrize(("reviewer", "expected"), [("antigravity", 2), ("codex", 0)])
def test_antigravity_is_refused_on_a_subdirectory_of_a_work_tree(
    stub_bin, git_repo, tmp_path, capsys, reviewer, expected
):
    bin_dir, make = stub_bin
    make(
        "codex",
        "import json, sys\na = sys.argv\nopen(a[a.index('-o') + 1], 'w').write(json.dumps({'findings': []}))\n",
    )
    sub = git_repo / "sub"
    sub.mkdir()
    (sub / "x.py").write_text("x = 1\n", encoding="utf-8")
    code = main(
        [
            "run",
            "--reviewers",
            reviewer,
            "--project-root",
            str(tmp_path),
            "--repo-dir",
            str(sub),
            "--base",
            "main",
        ],
        env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
    )
    err = capsys.readouterr().err
    assert code == expected, err
    assert ("refusing to run antigravity" in err) is (expected == 2)


@pytest.mark.parametrize(
    ("exit_code", "message"),
    [
        (1, "boom"),
        (128, "fatal: unsafe repository"),
        (128, "fatal: detected dubious ownership in repository at '/tmp/not a git repository/review'"),
        (128, "fatal: not a git repository: /src/.git/worktrees/gone"),
        (1, "fatal: not a git repository (or any of the parent directories): .git"),
    ],
)
def test_a_git_failure_is_not_read_as_no_work_tree(stub_bin, tmp_path, capsys, exit_code, message):
    """Only git's own "not a git repository" means there is no work tree; other failures refuse."""
    bin_dir, make = stub_bin
    make("git", f"import sys\nsys.stderr.write({message!r} + '\\n')\nsys.exit({exit_code})\n")
    export = tmp_path / "export"
    export.mkdir()
    (export / "app.py").write_text("x = 1\n", encoding="utf-8")
    diff = tmp_path / "change.diff"
    diff.write_text("diff --git a/x b/x\n+x\n", encoding="utf-8")
    code = main(
        ["run", "--target", f"diff:{diff}", "--project-root", str(tmp_path), "--repo-dir", str(export)],
        env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
    )
    assert code == 2
    assert "cannot tell whether --repo-dir" in capsys.readouterr().err


def test_the_launchers_uv_cache_is_not_handed_to_reviewers(monkeypatch):
    seen = {}

    def fake_detect(env, me):
        seen.update(env)
        return []

    monkeypatch.setattr("adversarial_review.cli.detect", fake_detect)
    assert main(["detect"], env={"UV_CACHE_DIR": "/protected", "KEEP": "1"}) == 0
    assert seen == {"KEEP": "1"}
