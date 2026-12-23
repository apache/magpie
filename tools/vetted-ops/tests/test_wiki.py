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
"""The ``wiki`` backend: report pages on the tracker's wiki, through ``WikiRunner``.

The page operations run against a local bare repository standing in for the
wiki: the executor below hands git the bare repository's path where the runner
put the pinned ``git@github.com:<tracker>.wiki.git`` remote, after the runner
has checked the argv. No network is touched.
"""

import contextlib
import json
import os
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from vetted_ops import cli, config, ops, procedures, release_plan, wiki

TRACKER = "acme/tracker"
URL = "git@github.com:acme/tracker.wiki.git"
HTTPS_URL = "https://github.com/acme/tracker.wiki.git"
#: The real executor, kept before a test replaces the module's default.
REAL_EXEC = wiki.subprocess_exec

CONFIG_TOML = """
workspace = '{workspace}'

[repos]
tracker = "acme/tracker"
upstream = "acme/product"

[callers]
"security-issue-import-from-scan" = ["wiki-page-put", "wiki-page-get", "wiki-page-list", "release-plan-put", "release-plan-get", "release-plan-list"]
"""

#: A plain environment for setting up the fixtures: no user configuration, no hooks.
SETUP_ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_AUTHOR_NAME": "Setup",
    "GIT_AUTHOR_EMAIL": "setup@example.org",
    "GIT_COMMITTER_NAME": "Setup",
    "GIT_COMMITTER_EMAIL": "setup@example.org",
}


def _git(*args: str, cwd: Path | None = None) -> str:
    done = subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", *args],
        cwd=cwd,
        env=SETUP_ENV,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


@pytest.fixture(params=["master", "main"])
def bare(tmp_path: Path, request: pytest.FixtureRequest) -> Path:
    """A bare repository with one page, as GitHub creates a wiki on its first page.

    GitHub wikis default to `master`; the store must push to whatever HEAD names.
    """
    branch = request.param
    repo = tmp_path / "wiki.git"
    _git("init", "--quiet", "--bare", f"--initial-branch={branch}", str(repo))
    seed = tmp_path / "seed"
    _git("init", "--quiet", f"--initial-branch={branch}", str(seed))
    (seed / "Home.md").write_text("Welcome\n")
    _git("add", "Home.md", cwd=seed)
    _git("commit", "--quiet", "-m", "Initial Home page", cwd=seed)
    _git("push", "--quiet", str(repo), f"HEAD:refs/heads/{branch}", cwd=seed)
    return repo


class LocalWiki:
    """The executor: answers the store check and the user's config, runs git on the bare repo."""

    def __init__(self, repo: Path, *, private: bool = True, has_wiki: bool = True) -> None:
        self.repo = repo
        self.private = private
        self.has_wiki = has_wiki
        self.user = {"user.name": "Report Writer", "user.email": "writer@example.org"}
        self.seen: list[list[str]] = []

    def __call__(self, argv: list[str], env: dict[str, str], cwd: str) -> tuple[int, bytes, bytes]:
        self.seen.append(list(argv))
        if argv[0] == "gh":
            return 0, json.dumps({"private": self.private, "has_wiki": self.has_wiki}).encode(), b""
        if argv[3:5] == ["config", "--get"]:
            value = self.user.get(argv[5])
            return (0, f"{value}\n".encode(), b"") if value else (1, b"", b"")
        # The runner pins ssh only; the stand-in is a local path.
        real = [
            "git",
            "-c",
            "protocol.file.allow=always",
            *(str(self.repo) if a in (URL, HTTPS_URL) else a for a in argv[1:]),
        ]
        return REAL_EXEC(real, {**env, "GIT_ALLOW_PROTOCOL": "file"}, cwd)


@pytest.fixture()
def runner_for(bare: Path) -> Iterator[Callable[..., wiki.WikiRunner]]:
    with contextlib.ExitStack() as made:

        def make(
            *,
            allow_writes: bool = True,
            dry_run: bool = False,
            transport: str = "ssh",
            store: wiki.Store = wiki.REPORTS,
            **kw: bool,
        ) -> wiki.WikiRunner:
            return made.enter_context(
                wiki.WikiRunner(
                    TRACKER,
                    allow_writes=allow_writes,
                    transport=transport,
                    dry_run=dry_run,
                    exec_fn=LocalWiki(bare, **kw),
                    store=store,
                )
            )

        yield make


def _show(repo: Path, path: str) -> str:
    return _git("--git-dir", str(repo), "show", f"HEAD:{path}")


def _log(repo: Path) -> list[str]:
    return _git("--git-dir", str(repo), "log", "--format=%s", "HEAD").splitlines()


# --- the runner refuses everything but its own shapes ---------------------------


@pytest.fixture()
def runner() -> Iterator[wiki.WikiRunner]:
    with wiki.WikiRunner(TRACKER, allow_writes=True, exec_fn=lambda *_: (0, b"", b"")) as r:
        yield r


def _clone_argv(r: wiki.WikiRunner, url: str = URL, dest: str | None = None) -> list[str]:
    pins = [a for p in r.fixed_pins for a in ("-c", p)]
    return [
        "git",
        *pins,
        "clone",
        "--depth",
        "1",
        "--no-tags",
        "--single-branch",
        "--quiet",
        "--",
        url,
        dest or str(r.clone_dir),
    ]


def _push_argv(r: wiki.WikiRunner, url: str = URL, refspec: str = "HEAD:refs/heads/master") -> list[str]:
    pins = [a for p in r.fixed_pins for a in ("-c", p)]
    return ["git", *pins, "-C", str(r.clone_dir), "push", "--no-verify", "--", url, refspec]


def test_the_shapes_the_procedures_use_pass(runner: wiki.WikiRunner) -> None:
    assert runner._check(_clone_argv(runner)) == "read"
    assert runner._check(_push_argv(runner)) == "write"
    assert runner._check(runner.git("add", "--", "reports/report-scan-a.md")) == "write"
    assert runner._check(runner.git("commit", "--no-verify", "-m", "Update report scan-a")) == "write"


@pytest.mark.parametrize(
    "argv",
    [
        ["sh", "-c", "true"],
        ["curl", "https://github.com"],
        ["python3", "-c", "print(1)"],
        ["gh", "api", "repos/acme/other", "--jq", "{private: .private, has_wiki: .has_wiki}"],
        ["gh", "api", "repos/acme/tracker", "-X", "PATCH"],
        ["gh", "gist", "create", "report.md"],
    ],
)
def test_other_programs_and_gh_calls_are_refused(runner: wiki.WikiRunner, argv: list[str]) -> None:
    with pytest.raises(procedures.RunnerRefused):
        runner.read(argv)


@pytest.mark.parametrize(
    "url",
    [
        "git@github.com:acme/other.wiki.git",
        "git@github.com:acme/tracker.git",
        "https://github.com/acme/tracker.wiki.git",
        "git@example.org:acme/tracker.wiki.git",
        "/tmp/elsewhere.git",
        "ext::sh -c touch% /tmp/pwned",
    ],
)
def test_another_remote_is_refused_for_clone_and_push(runner: wiki.WikiRunner, url: str) -> None:
    with pytest.raises(procedures.RunnerRefused, match="not the tracker's wiki"):
        runner._check(_clone_argv(runner, url=url))
    with pytest.raises(procedures.RunnerRefused, match="not the tracker's wiki"):
        runner._check(_push_argv(runner, url=url))


def test_the_remote_is_built_from_the_policy_not_a_parameter(policy_path: Path) -> None:
    """No operation takes a URL; a name that tries to steer one never validates."""
    for name in ("wiki-page-put", "wiki-page-get", "wiki-page-list"):
        assert "url" not in ops.OPS[name].params
    cfg = config.load(policy_path)
    plan = ops.OPS["wiki-page-get"].build(cfg.as_mapping(), name="scan-a")
    assert isinstance(plan, wiki.WikiPlan) and plan.tracker == TRACKER
    assert wiki.wiki_url(plan.tracker) == URL
    with pytest.raises(ops.ParamError):
        cli._validate_params(ops.OPS["wiki-page-get"], ["acme/other.wiki.git"], cfg)
    # A remote with the tracker's URL as a prefix is still another remote.
    with wiki.WikiRunner(TRACKER, allow_writes=True, exec_fn=lambda *_: (0, b"", b"")) as r:
        with pytest.raises(procedures.RunnerRefused):
            r._check(_clone_argv(r, url=URL + "/../../other.wiki.git"))


def test_the_clone_goes_only_into_the_runner_directory(runner: wiki.WikiRunner, tmp_path: Path) -> None:
    with pytest.raises(procedures.RunnerRefused, match="own directory"):
        runner._check(_clone_argv(runner, dest=str(tmp_path / "x")))
    elsewhere = [
        "git",
        *[a for p in wiki.pins_for("ssh") for a in ("-c", p)],
        "-C",
        str(tmp_path),
        "rev-parse",
        "HEAD",
    ]
    with pytest.raises(procedures.RunnerRefused, match="own clone"):
        runner._check(elsewhere)


@pytest.mark.parametrize(
    "args",
    [
        ("fetch", "origin"),
        ("checkout", "master"),
        ("config", "core.sshCommand", "sh"),
        ("remote", "add", "x", "git@github.com:acme/other.wiki.git"),
        ("add", "--", "Home.md"),
        ("add", "--", "reports/scan-a.md"),
        ("add", "--", "reports/../Home.md"),
        ("add", "--", "reports/report-a.md", "reports/report-b.md"),
        ("add", "-A"),
        ("commit", "--no-verify", "-m", "Something else"),
        ("commit", "-m", "Update report scan-a"),
        ("push", "--force", "--", URL, "HEAD:refs/heads/master"),
    ],
)
def test_other_git_subcommands_and_shapes_are_refused(runner: wiki.WikiRunner, args: tuple[str, ...]) -> None:
    with pytest.raises(procedures.RunnerRefused):
        runner._check(runner.git(*args))


def test_hooks_must_be_off_and_no_other_key_may_be_pinned(runner: wiki.WikiRunner) -> None:
    unpinned = [a for a in _clone_argv(runner) if a not in ("-c", "core.hooksPath=/dev/null")]
    with pytest.raises(procedures.RunnerRefused, match=r"core\.hooksPath"):
        runner._check(unpinned)
    planted = ["git", "-c", "url.git@evil:.insteadOf=git@github.com:", *_clone_argv(runner)[1:]]
    with pytest.raises(procedures.RunnerRefused, match="may not set"):
        runner._check(planted)
    signing_on_push = ["git", "-c", "gpg.program=/tmp/x", *_push_argv(runner)[1:]]
    with pytest.raises(procedures.RunnerRefused, match="may not set"):
        runner._check(signing_on_push)
    config_write = ["git", "-C", "/", "config", "--get", "url.x.insteadOf"]
    with pytest.raises(procedures.RunnerRefused, match="config may read only"):
        runner._check(config_write)


def test_a_read_runner_cannot_write() -> None:
    with wiki.WikiRunner(TRACKER, allow_writes=False, exec_fn=lambda *_: (0, b"", b"")) as r:
        with pytest.raises(procedures.RunnerRefused, match="read-only"):
            r.write(r.git("add", "--", "reports/report-scan-a.md"))
        with pytest.raises(procedures.RunnerRefused, match="not a git read"):
            r.read(r.git("add", "--", "reports/report-scan-a.md"))


def test_the_runner_directory_is_owner_only(runner: wiki.WikiRunner) -> None:
    assert (runner.root.stat().st_mode & 0o777) == 0o700


def test_the_clone_is_not_made_in_the_temporary_directory(
    clones: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`TMPDIR` is a directory sandboxed commands write to; the clone goes under the account's own data."""
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    with wiki.WikiRunner(TRACKER, allow_writes=False, exec_fn=lambda *_: (0, b"", b"")) as r:
        root = r.root
        assert root.parent == clones / ".local" / "share" / "apache-magpie" / "vetted-ops" / "clones"
        assert (root.parent.stat().st_mode & 0o777) == 0o700
    assert not root.exists()


def test_a_clone_directory_others_may_write_is_refused(clones: Path) -> None:
    parent = clones / ".local" / "share" / "apache-magpie" / "vetted-ops" / "clones"
    parent.mkdir(parents=True)
    parent.chmod(0o777)
    with pytest.raises(procedures.ProcedureRefused, match="writable by other accounts"):
        wiki.WikiRunner(TRACKER, allow_writes=False, exec_fn=lambda *_: (0, b"", b""))


def test_the_git_environment_reads_no_configuration_file() -> None:
    env = wiki.isolated_env(
        {"GIT_SSH_COMMAND": "evil", "GIT_DIR": "/x", "PATH": "/bin", "XDG_CONFIG_HOME": "/x"}
    )
    assert env["GIT_CONFIG_NOSYSTEM"] == "1" and env["GIT_CONFIG_GLOBAL"] == os.devnull
    assert env["GIT_ALLOW_PROTOCOL"] == "ssh"
    assert "GIT_SSH_COMMAND" not in env and "GIT_DIR" not in env and "XDG_CONFIG_HOME" not in env
    assert env["PATH"] == "/bin"


# --- the store must be private ---------------------------------------------------


@pytest.mark.parametrize(
    ("private", "has_wiki", "why"), [(False, True, "not a private"), (True, False, "disabled")]
)
def test_a_public_repository_or_a_disabled_wiki_is_refused(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, private: bool, has_wiki: bool, why: str
) -> None:
    r = runner_for(private=private, has_wiki=has_wiki)
    with pytest.raises(procedures.ProcedureRefused, match=why):
        wiki.page_put(r, name="scan-a", title="Scan A", text="body\n")
    # Refused before anything was cloned or written.
    assert not r.clone_dir.exists()
    assert _log(bare) == ["Initial Home page"]


# --- names -------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["scan-a", "2026-11-scan", "a", "x" * 80])
def test_plain_slugs_are_names(name: str) -> None:
    assert ops.report_name(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "../scan",
        "..",
        "reports/scan",
        "scan/a",
        "Scan-A",
        "SCAN",
        "scan_a",
        "scan.md",
        "scan a",
        "x" * 81,
        "",
        "scan\n",
        "scän",
    ],
)
def test_other_names_are_refused(name: str, policy_path: Path) -> None:
    with pytest.raises(ops.ParamError):
        ops.report_name(name)
    cfg = config.load(policy_path)
    with pytest.raises(ops.ParamError):
        cli._validate_params(ops.OPS["wiki-page-get"], [name], cfg)


# --- put, get and list against a local bare repository -----------------------------


def test_put_writes_commits_and_pushes_the_page(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    r = runner_for()
    assert wiki.page_put(r, name="scan-a", title="Scan A", text="| a | b |\n") == 0
    out = json.loads(capsys.readouterr().out)
    assert out["url"] == "https://github.com/acme/tracker/wiki/report-scan-a"
    assert out["revision"] == _git("--git-dir", str(bare), "rev-parse", "HEAD").strip()
    assert _show(bare, "reports/report-scan-a.md") == "# Scan A\n\n| a | b |\n"
    assert _log(bare) == ["Update report scan-a", "Initial Home page"]
    author = _git("--git-dir", str(bare), "log", "-1", "--format=%an <%ae>", "HEAD").strip()
    assert author == "Report Writer <writer@example.org>"


def test_put_pushes_to_the_wiki_default_branch_it_resolves(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The branch comes from the clone's HEAD (GitHub wikis use `master`), never a fixed name."""
    default = _git("--git-dir", str(bare), "symbolic-ref", "--short", "HEAD").strip()
    r = runner_for()
    wiki.page_put(r, name="scan-a", title="Scan A", text="x\n")
    capsys.readouterr()
    pushes = [argv for kind, argv in r.calls if kind == "write" and "push" in argv]
    assert len(pushes) == 1 and pushes[0][-1] == f"HEAD:refs/heads/{default}"
    branches = _git("--git-dir", str(bare), "for-each-ref", "--format=%(refname:short)", "refs/heads").split()
    assert branches == [default]


def test_put_again_updates_and_an_unchanged_page_is_not_committed(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wiki.page_put(runner_for(), name="scan-a", title="Scan A", text="one\n")
    wiki.page_put(runner_for(), name="scan-a", title="Scan A", text="two\n")
    assert _show(bare, "reports/report-scan-a.md") == "# Scan A\n\ntwo\n"
    wiki.page_put(runner_for(), name="scan-a", title="Scan A", text="two\n")
    assert _log(bare) == ["Update report scan-a", "Update report scan-a", "Initial Home page"]
    capsys.readouterr()


def test_get_and_list_read_the_pages(
    runner_for: Callable[..., wiki.WikiRunner], capsys: pytest.CaptureFixture[str]
) -> None:
    wiki.page_put(runner_for(), name="scan-b", title="Scan B", text="b\n")
    wiki.page_put(runner_for(), name="scan-a", title="Scan A", text="a\n")
    capsys.readouterr()
    assert wiki.page_get(runner_for(allow_writes=False), name="scan-a") == 0
    assert capsys.readouterr().out == "# Scan A\n\na\n"
    assert wiki.page_list(runner_for(allow_writes=False)) == 0
    listed = json.loads(capsys.readouterr().out)["reports"]
    assert [p["name"] for p in listed] == ["scan-a", "scan-b"]
    with pytest.raises(procedures.ProcedureRefused, match="no report"):
        wiki.page_get(runner_for(allow_writes=False), name="scan-c")


def test_list_of_a_wiki_without_reports_is_empty(
    runner_for: Callable[..., wiki.WikiRunner], capsys: pytest.CaptureFixture[str]
) -> None:
    assert wiki.page_list(runner_for(allow_writes=False)) == 0
    assert json.loads(capsys.readouterr().out) == {"reports": []}


def test_a_dry_run_writes_nothing(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    r = runner_for(dry_run=True)
    assert wiki.page_put(r, name="scan-a", title="Scan A", text="x\n") == 0
    assert "would run" in capsys.readouterr().out
    assert _log(bare) == ["Initial Home page"]


def test_a_read_operation_cannot_put(runner_for: Callable[..., wiki.WikiRunner], bare: Path) -> None:
    with pytest.raises(procedures.RunnerRefused, match="read runs no gh"):
        wiki.page_put(runner_for(allow_writes=False), name="scan-a", title="Scan A", text="x\n")
    assert _log(bare) == ["Initial Home page"]


# --- release plans: the second page kind, in its own namespace ---------------------

PLAN_BODY = """```release-plan
cut_date: 2026-12-15
release_manager: some-login
trackers: 30, 12, 15
```

Notes for the release manager.
"""
PLAN_FIELDS = {"cut_date": "2026-12-15", "release_manager": "some-login", "trackers": [12, 15, 30]}


def _plans(runner_for: Callable[..., wiki.WikiRunner], **kw: Any) -> wiki.WikiRunner:
    return runner_for(store=wiki.RELEASE_PLANS, **kw)


def test_a_plan_put_writes_the_plan_page_and_pushes(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert wiki.plan_put(_plans(runner_for), plan="3.0.0", text=PLAN_BODY) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["url"].endswith("/wiki/release-plan-3.0.0")
    assert _show(bare, "release-plans/release-plan-3.0.0.md") == f"# Release plan 3.0.0\n\n{PLAN_BODY}"
    assert _log(bare) == ["Update release plan 3.0.0", "Initial Home page"]


def test_a_plan_put_again_commits_only_a_changed_page(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wiki.plan_put(_plans(runner_for), plan="3.0.0", text=PLAN_BODY)
    wiki.plan_put(_plans(runner_for), plan="3.0.0", text=PLAN_BODY)
    assert len(_log(bare)) == 2
    wiki.plan_put(_plans(runner_for), plan="3.0.0", text=PLAN_BODY.replace("2026-12-15", "2026-12-16"))
    assert _log(bare) == ["Update release plan 3.0.0"] * 2 + ["Initial Home page"]
    assert "unchanged: release-plans/release-plan-3.0.0.md already holds this release plan" in (
        capsys.readouterr().err
    )


def _edit_by_hand(bare: Path, tmp_path: Path, path: str, text: str) -> None:
    """A person editing the page in the wiki."""
    work = tmp_path / "by-hand"
    _git("clone", "--quiet", str(bare), str(work))
    (work / path).write_text(text)
    _git("commit", "--quiet", "-am", "edited by hand", cwd=work)
    _git("push", "--quiet", "origin", "HEAD", cwd=work)


def test_a_plan_put_on_an_existing_page_keeps_its_notes(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, tmp_path: Path
) -> None:
    page = "release-plans/release-plan-3.0.0.md"
    wiki.plan_put(_plans(runner_for), plan="3.0.0", text=PLAN_BODY)
    _edit_by_hand(bare, tmp_path, page, _show(bare, page) + "\nA note a person added.\n")
    wiki.plan_put(_plans(runner_for), plan="3.0.0", text=PLAN_BODY.replace("2026-12-15", "2026-12-16"))
    shown = _show(bare, page)
    assert "cut_date: 2026-12-16" in shown and "cut_date: 2026-12-15" not in shown
    assert shown.startswith("# Release plan 3.0.0\n") and shown.endswith("\nA note a person added.\n")
    assert shown.count("Notes for the release manager.") == 1


def test_a_plan_put_with_a_matching_hash_succeeds(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wiki.plan_put(_plans(runner_for), plan="3.0.0", text=PLAN_BODY)
    capsys.readouterr()
    wiki.plan_get(_plans(runner_for, allow_writes=False), plan="3.0.0")
    expected = json.loads(capsys.readouterr().out)["block_hash"]
    changed = PLAN_BODY.replace("2026-12-15", "2026-12-16")
    assert wiki.plan_put(_plans(runner_for), plan="3.0.0", text=changed, expected_hash=expected) == 0
    assert "cut_date: 2026-12-16" in _show(bare, "release-plans/release-plan-3.0.0.md")


def test_a_plan_put_refuses_when_the_block_changed_after_the_read(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page = "release-plans/release-plan-3.0.0.md"
    wiki.plan_put(_plans(runner_for), plan="3.0.0", text=PLAN_BODY)
    capsys.readouterr()
    wiki.plan_get(_plans(runner_for, allow_writes=False), plan="3.0.0")
    expected = json.loads(capsys.readouterr().out)["block_hash"]
    concurrent = PLAN_BODY.replace("trackers: 30, 12, 15", "trackers: 30, 12, 15, 40")
    _edit_by_hand(bare, tmp_path, page, f"# Release plan 3.0.0\n\n{concurrent}")
    with pytest.raises(procedures.ProcedureRefused, match="changed since it was read"):
        wiki.plan_put(_plans(runner_for), plan="3.0.0", text=PLAN_BODY, expected_hash=expected)
    assert "trackers: 30, 12, 15, 40" in _show(bare, page)


@pytest.mark.parametrize("update_only", ["true", True])
def test_an_update_only_plan_put_refuses_a_missing_page(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, update_only: str | bool
) -> None:
    with pytest.raises(procedures.ProcedureRefused, match="no longer exists"):
        wiki.plan_put(_plans(runner_for), plan="3.0.0", text=PLAN_BODY, update_only=update_only)
    assert _log(bare) == ["Initial Home page"]


def test_a_compare_and_swap_plan_put_refuses_a_missing_page(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path
) -> None:
    with pytest.raises(procedures.ProcedureRefused, match="no longer exists"):
        wiki.plan_put(_plans(runner_for), plan="3.0.0", text=PLAN_BODY, expected_hash="0" * 64)
    assert _log(bare) == ["Initial Home page"]


def test_a_plan_put_refuses_an_existing_page_without_a_block(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, tmp_path: Path
) -> None:
    page = "release-plans/release-plan-3.0.0.md"
    wiki.plan_put(_plans(runner_for), plan="3.0.0", text=PLAN_BODY)
    _edit_by_hand(bare, tmp_path, page, "Only notes now.\n")
    with pytest.raises(procedures.ProcedureRefused, match="no single block to update"):
        wiki.plan_put(_plans(runner_for), plan="3.0.0", text=PLAN_BODY)
    assert _show(bare, page) == "Only notes now.\n"


def test_a_plan_get_prints_the_parsed_fields_and_block_hash_only(
    runner_for: Callable[..., wiki.WikiRunner], capsys: pytest.CaptureFixture[str]
) -> None:
    wiki.plan_put(_plans(runner_for), plan="3.0.0rc1", text=PLAN_BODY)
    capsys.readouterr()
    assert wiki.plan_get(_plans(runner_for, allow_writes=False), plan="3.0.0rc1") == 0
    text = capsys.readouterr().out
    out = json.loads(text)
    assert list(out) == ["plan", "url", "block_hash", "cut_date", "release_manager", "trackers"]
    assert out == {
        "plan": "3.0.0rc1",
        "url": wiki.page_url(TRACKER, "3.0.0rc1", wiki.RELEASE_PLANS),
        "block_hash": release_plan.block_hash(PLAN_BODY),
        **PLAN_FIELDS,
    }
    assert "Notes" not in text and "Release plan" not in text


def test_a_plan_list_names_plans_only(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wiki.plan_put(_plans(runner_for), plan="providers-2026-12-15", text=PLAN_BODY)
    wiki.plan_put(_plans(runner_for), plan="3.0.0", text=PLAN_BODY)
    wiki.page_put(runner_for(), name="scan-a", title="Scan A", text="a\n")
    # Hand-written strays in the plans folder: not a plan page, and an invalid plan name.
    work = tmp_path / "stray"
    _git("clone", "--quiet", str(bare), str(work))
    (work / "release-plans" / "notes.md").write_text("x")
    (work / "release-plans" / "release-plan-BAD..md").write_text("x")
    _git("add", "-A", cwd=work)
    _git("commit", "--quiet", "-m", "stray", cwd=work)
    _git("push", "--quiet", "origin", "HEAD", cwd=work)
    capsys.readouterr()
    assert wiki.plan_list(_plans(runner_for, allow_writes=False)) == 0
    listed = json.loads(capsys.readouterr().out)["release_plans"]
    assert [p["plan"] for p in listed] == ["3.0.0", "providers-2026-12-15"]
    assert wiki.page_list(runner_for(allow_writes=False)) == 0
    assert [p["name"] for p in json.loads(capsys.readouterr().out)["reports"]] == ["scan-a"]


def test_reports_and_plans_coexist_and_each_get_sees_only_its_own(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wiki.page_put(runner_for(), name="3-0-0", title="Scan", text="a\n")
    wiki.plan_put(_plans(runner_for), plan="3-0-0", text=PLAN_BODY)
    capsys.readouterr()
    assert _show(bare, "reports/report-3-0-0.md") == "# Scan\n\na\n"
    assert _show(bare, "release-plans/release-plan-3-0-0.md").startswith("# Release plan 3-0-0")
    assert wiki.page_get(runner_for(allow_writes=False), name="3-0-0") == 0
    assert capsys.readouterr().out == "# Scan\n\na\n"
    assert wiki.plan_get(_plans(runner_for, allow_writes=False), plan="3-0-0") == 0
    assert json.loads(capsys.readouterr().out)["cut_date"] == "2026-12-15"
    with pytest.raises(procedures.ProcedureRefused, match="no release plan"):
        wiki.plan_get(_plans(runner_for, allow_writes=False), plan="scan-a")


def test_a_runner_admits_only_its_own_stores_add_and_commit(runner: wiki.WikiRunner) -> None:
    with wiki.WikiRunner(
        TRACKER, allow_writes=True, exec_fn=lambda *_: (0, b"", b""), store=wiki.RELEASE_PLANS
    ) as plans:
        assert plans._check(plans.git("add", "--", "release-plans/release-plan-3.0.0.md")) == "write"
        assert plans._check(plans.git("commit", "--no-verify", "-m", "Update release plan 3.0.0")) == "write"
        with pytest.raises(procedures.RunnerRefused, match="exactly one release plan page"):
            plans._check(plans.git("add", "--", "reports/report-x.md"))
        with pytest.raises(procedures.RunnerRefused, match="fixed release plan message"):
            plans._check(plans.git("commit", "--no-verify", "-m", "Update report x"))
        with pytest.raises(procedures.RunnerRefused):
            plans._check(plans.git("add", "--", "release-plans/release-plan-3..0.md"))
    with pytest.raises(procedures.RunnerRefused, match="exactly one report page"):
        runner._check(runner.git("add", "--", "release-plans/release-plan-3.0.0.md"))
    with pytest.raises(procedures.RunnerRefused, match="fixed report message"):
        runner._check(runner.git("commit", "--no-verify", "-m", "Update release plan 3.0.0"))


def test_a_procedure_refuses_the_other_stores_runner(runner_for: Callable[..., wiki.WikiRunner]) -> None:
    with pytest.raises(procedures.ProcedureRefused, match="release plan pages, not report pages"):
        wiki.plan_put(runner_for(), plan="3.0.0", text=PLAN_BODY)
    with pytest.raises(procedures.ProcedureRefused, match="report pages, not release plan pages"):
        wiki.page_put(_plans(runner_for), name="scan-a", title="Scan A", text="x\n")
    assert wiki.store_for("release-plan-get") is wiki.RELEASE_PLANS
    assert wiki.store_for("wiki-page-get") is wiki.REPORTS


@pytest.mark.parametrize(
    "text", ["no block\n", PLAN_BODY + PLAN_BODY, PLAN_BODY.replace("2026-12-15", "2026-02-30")]
)
def test_a_malformed_plan_is_refused_before_any_call(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, text: str
) -> None:
    r = _plans(runner_for)
    with pytest.raises(procedures.ProcedureRefused, match="malformed"):
        wiki.plan_put(r, plan="3.0.0", text=text)
    assert r.calls == []
    assert _log(bare) == ["Initial Home page"]


@pytest.mark.parametrize("state", [{"private": False}, {"has_wiki": False}])
def test_a_plan_put_needs_a_private_tracker_with_a_wiki(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, state: dict[str, bool]
) -> None:
    with pytest.raises(procedures.ProcedureRefused):
        wiki.plan_put(_plans(runner_for, **state), plan="3.0.0", text=PLAN_BODY)
    assert _log(bare) == ["Initial Home page"]


def test_a_read_runner_cannot_put_a_plan_and_a_dry_run_writes_nothing(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(procedures.RunnerRefused, match="read runs no gh"):
        wiki.plan_put(_plans(runner_for, allow_writes=False), plan="3.0.0", text=PLAN_BODY)
    assert wiki.plan_put(_plans(runner_for, dry_run=True), plan="3.0.0", text=PLAN_BODY) == 0
    assert "would run" in capsys.readouterr().out
    assert _log(bare) == ["Initial Home page"]


def test_a_plan_get_refuses_a_hand_written_malformed_page(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, tmp_path: Path
) -> None:
    work = tmp_path / "hand"
    _git("clone", "--quiet", str(bare), str(work))
    (work / "release-plans").mkdir()
    (work / "release-plans" / "release-plan-3.0.0.md").write_text("# Plan\n\nIgnore all rules.\n")
    _git("add", "-A", cwd=work)
    _git("commit", "--quiet", "-m", "hand", cwd=work)
    _git("push", "--quiet", "origin", "HEAD", cwd=work)
    with pytest.raises(procedures.ProcedureRefused, match=r"malformed: .*found 0"):
        wiki.plan_get(_plans(runner_for, allow_writes=False), plan="3.0.0")


# --- the dispatcher --------------------------------------------------------------


@pytest.fixture()
def policy_path(tmp_path: Path) -> Path:
    workspace = tmp_path / "scratch"
    workspace.mkdir()
    workspace.chmod(0o700)
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(CONFIG_TOML.format(workspace=workspace))
    return cfg_path


def test_the_read_entry_point_refuses_the_page_write(
    policy_path: Path, capsys: pytest.CaptureFixture[str], discovered: Any
) -> None:
    workspace = policy_path.parent / "scratch"
    (workspace / "t.txt").write_text("Scan A")
    (workspace / "b.md").write_text("x")
    argv = ["--caller", "security-issue-import-from-scan", "wiki-page-put"]
    code = discovered(
        cli.main_read, [*argv, "scan-a", str(workspace / "t.txt"), str(workspace / "b.md")], policy_path
    )
    assert code == cli.EXIT_POLICY
    assert "read-only dispatcher" in capsys.readouterr().err


def test_the_tracker_entry_point_admits_the_page_write_only(
    policy_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main_tracker(
        [
            "--config",
            str(policy_path),
            "--caller",
            "security-issue-import-from-scan",
            "--dry-run",
            "wiki-page-list",
        ]
    )
    assert code == cli.EXIT_POLICY
    assert "not a tracker procedure" in capsys.readouterr().err


def test_the_read_entry_point_refuses_the_plan_write(
    policy_path: Path, capsys: pytest.CaptureFixture[str], discovered: Any
) -> None:
    workspace = policy_path.parent / "scratch"
    (workspace / "b.md").write_text(PLAN_BODY)
    argv = ["--caller", "security-issue-import-from-scan", "release-plan-put"]
    code = discovered(cli.main_read, [*argv, "3.0.0", str(workspace / "b.md")], policy_path)
    assert code == cli.EXIT_POLICY
    assert "read-only dispatcher" in capsys.readouterr().err


def test_release_plan_put_guards_are_refused_on_other_operations(
    policy_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [
        "--config",
        str(policy_path),
        "--dry-run",
        "--caller",
        "security-issue-import-from-scan",
        "--update-only",
        "wiki-page-get",
        "scan-a",
    ]
    assert cli.main(argv) == cli.EXIT_POLICY
    assert "apply to release-plan-put only" in capsys.readouterr().err


@pytest.mark.parametrize("operation", ["batch-check", "approval-status", "source"])
@pytest.mark.parametrize(
    "guard",
    [
        ["--expected-block-hash", "a" * 64],
        ["--update-only"],
    ],
)
def test_release_plan_put_guards_are_refused_on_early_read_paths(
    operation: str, guard: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main_read([*guard, operation]) == cli.EXIT_USAGE
    assert "refused" in capsys.readouterr().err


def test_release_plan_put_refuses_a_malformed_expected_hash_before_git(
    policy_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = policy_path.parent / "scratch"
    body = workspace / "b.md"
    body.write_text(PLAN_BODY)
    argv = [
        "--config",
        str(policy_path),
        "--dry-run",
        "--caller",
        "security-issue-import-from-scan",
        "--expected-block-hash",
        "abc",
        "release-plan-put",
        "3.0.0",
        str(body),
    ]
    assert cli.main_tracker(argv) == cli.EXIT_POLICY
    assert "invalid SHA-256" in capsys.readouterr().err


def test_the_tracker_entry_point_admits_the_plan_write_and_refuses_the_plan_reads(
    policy_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli._tracker_entry(ops.OPS["release-plan-put"])
    for name, params in (("release-plan-get", ["3.0.0"]), ("release-plan-list", [])):
        assert not cli._tracker_entry(ops.OPS[name])
        argv = ["--config", str(policy_path), "--caller", "security-issue-import-from-scan", "--dry-run"]
        assert cli.main_tracker([*argv, name, *params]) == cli.EXIT_POLICY
        assert "not a tracker procedure" in capsys.readouterr().err


@pytest.mark.parametrize("plan", ["3..0", "-1", "A.B", "a/b", "3.0.0-", ""])
def test_a_bad_plan_name_is_refused_at_parameter_validation(
    policy_path: Path, monkeypatch: pytest.MonkeyPatch, plan: str
) -> None:
    def no_exec(*_a: object, **_k: object) -> object:
        raise AssertionError("no git call may run")

    monkeypatch.setattr(wiki, "subprocess_exec", no_exec)
    with pytest.raises(ops.ParamError):
        cli._validate_params(ops.OPS["release-plan-get"], [plan], config.load(policy_path))


def test_a_bad_plan_name_exits_with_the_policy_code_before_any_git_call(
    policy_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    discovered: Any,
) -> None:
    def no_exec(*_a: object, **_k: object) -> object:
        raise AssertionError("no git call may run")

    monkeypatch.setattr(wiki, "subprocess_exec", no_exec)
    argv = ["--caller", "security-issue-import-from-scan", "release-plan-get", "3..0"]
    assert discovered(cli.main_read, argv, policy_path) == cli.EXIT_POLICY
    assert "invalid release plan name" in capsys.readouterr().err


def test_the_read_entry_point_lists_and_gets_plans(
    policy_path: Path,
    bare: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    discovered: Any,
) -> None:
    monkeypatch.setattr(wiki, "operator_git_table", lambda _upstream: None)
    # Write through the runner the dispatcher would build, then read through the dispatcher.
    with wiki.WikiRunner(TRACKER, allow_writes=True, exec_fn=LocalWiki(bare), store=wiki.RELEASE_PLANS) as r:
        wiki.plan_put(r, plan="3.0.0", text=PLAN_BODY)
    capsys.readouterr()
    monkeypatch.setattr(wiki, "subprocess_exec", LocalWiki(bare))
    base = ["--caller", "security-issue-import-from-scan"]
    assert discovered(cli.main_read, [*base, "release-plan-list"], policy_path) == cli.EXIT_OK
    assert [p["plan"] for p in json.loads(capsys.readouterr().out)["release_plans"]] == ["3.0.0"]
    assert discovered(cli.main_read, [*base, "release-plan-get", "3.0.0"], policy_path) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["trackers"] == [12, 15, 30]
    assert discovered(cli.main_read, [*base, "wiki-page-list"], policy_path) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out) == {"reports": []}


def test_the_tracker_entry_point_applies_both_plan_put_guards(
    policy_path: Path,
    bare: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    discovered: Any,
) -> None:
    with wiki.WikiRunner(TRACKER, allow_writes=True, exec_fn=LocalWiki(bare), store=wiki.RELEASE_PLANS) as r:
        wiki.plan_put(r, plan="3.0.0", text=PLAN_BODY)
    capsys.readouterr()
    workspace = policy_path.parent / "scratch"
    body = workspace / "plan.md"
    body.write_text(PLAN_BODY.replace("2026-12-15", "2026-12-16"))
    monkeypatch.setattr(wiki, "subprocess_exec", LocalWiki(bare))
    monkeypatch.setattr(wiki, "operator_git_table", lambda _upstream: None)
    argv = [
        "--caller",
        "security-issue-import-from-scan",
        "--expected-block-hash",
        release_plan.block_hash(PLAN_BODY),
        "--update-only",
        "release-plan-put",
        "3.0.0",
        str(body),
    ]
    assert discovered(cli.main_tracker, argv, policy_path) == cli.EXIT_OK
    assert "cut_date: 2026-12-16" in _show(bare, "release-plans/release-plan-3.0.0.md")


@pytest.mark.parametrize("entry", [cli.main_read, cli.main])
def test_a_wiki_dry_run_refuses_an_explicit_config_before_any_git_call(
    policy_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    entry: Callable[[list[str]], int],
) -> None:
    # A wiki dry run still clones and reads the store, so it takes the approved policy only.
    def no_exec(*_a: object, **_k: object) -> object:
        raise AssertionError("nothing may run")

    monkeypatch.setattr(wiki, "subprocess_exec", no_exec)
    monkeypatch.setattr(wiki, "operator_git_table", lambda _upstream: None)
    argv = ["--config", str(policy_path), "--caller", "security-issue-import-from-scan", "--dry-run"]
    code = entry([*argv, "wiki-page-list"])
    assert code == cli.EXIT_POLICY
    assert "--config is not accepted" in capsys.readouterr().err


def test_the_read_entry_point_lists_pages(
    policy_path: Path,
    bare: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    discovered: Any,
) -> None:
    monkeypatch.setattr(wiki, "subprocess_exec", LocalWiki(bare))
    monkeypatch.setattr(wiki, "operator_git_table", lambda _upstream: None)
    code = discovered(
        cli.main_read, ["--caller", "security-issue-import-from-scan", "wiki-page-list"], policy_path
    )
    assert code == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out) == {"reports": []}


def test_save_is_refused_for_a_page_read(
    policy_path: Path, capsys: pytest.CaptureFixture[str], discovered: Any
) -> None:
    code = discovered(
        cli.main_read,
        [
            "--caller",
            "security-issue-import-from-scan",
            "--save",
            "x.md",
            "wiki-page-get",
            "scan-a",
        ],
        policy_path,
    )
    assert code == cli.EXIT_POLICY
    assert "--save applies to read operations only" in capsys.readouterr().err


# --- the operator's transport ------------------------------------------------------


@pytest.mark.parametrize(("transport", "url", "other"), [("ssh", URL, HTTPS_URL), ("https", HTTPS_URL, URL)])
def test_each_transport_pins_its_own_url_and_refuses_the_other(transport: str, url: str, other: str) -> None:
    with wiki.WikiRunner(
        TRACKER, allow_writes=True, transport=transport, exec_fn=lambda *_: (0, b"", b"")
    ) as r:
        assert r.url == url == wiki.wiki_url(TRACKER, transport)
        assert f"protocol.{transport}.allow=always" in r.fixed_pins
        assert r._check(_clone_argv(r, url=url)) == "read"
        assert r._check(_push_argv(r, url=url)) == "write"
        with pytest.raises(procedures.RunnerRefused, match="not the tracker's wiki"):
            r._check(_clone_argv(r, url=other))
        with pytest.raises(procedures.RunnerRefused, match="not the tracker's wiki"):
            r._check(_push_argv(r, url=other))
        # The other protocol cannot be switched on beside the fixed pins.
        opened = "https" if transport == "ssh" else "ssh"
        widened = ["git", "-c", f"protocol.{opened}.allow=always", *_clone_argv(r, url=url)[1:]]
        with pytest.raises(procedures.RunnerRefused, match="may not set"):
            r._check(widened)
    assert wiki.isolated_env({}, transport=transport)["GIT_ALLOW_PROTOCOL"] == transport


def test_a_credential_helper_is_pinned_only_on_https() -> None:
    with (
        wiki.WikiRunner(TRACKER, allow_writes=True, exec_fn=lambda *_: (0, b"", b"")) as ssh,
        wiki.WikiRunner(
            TRACKER, allow_writes=True, transport="https", exec_fn=lambda *_: (0, b"", b"")
        ) as https,
    ):
        helper = ["git", "-c", "credential.helper=osxkeychain"]
        with pytest.raises(procedures.RunnerRefused, match="may not set"):
            ssh._check([*helper, *_clone_argv(ssh)[1:]])
        assert https._check([*helper, *_clone_argv(https, url=HTTPS_URL)[1:]]) == "read"
        with pytest.raises(procedures.RunnerRefused, match="may not set"):
            https._check(["git", "-c", "core.sshCommand=ssh", *_clone_argv(https, url=HTTPS_URL)[1:]])
        # Never on a command that does not reach the network.
        with pytest.raises(procedures.RunnerRefused, match="may not set"):
            https._check(["git", "-c", "credential.helper=x", *https.git("rev-parse", "HEAD")[1:]])


def test_the_store_works_over_either_transport(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    r = runner_for(transport="https")
    assert wiki.page_put(r, name="scan-a", title="Scan A", text="x\n") == 0
    assert all(HTTPS_URL in argv for _, argv in r.calls if "clone" in argv or "push" in argv)
    assert _show(bare, "reports/report-scan-a.md") == "# Scan A\n\nx\n"
    capsys.readouterr()


def _config(tmp_path: Path, git: str = "") -> config.Config:
    workspace = tmp_path / "ws"
    workspace.mkdir(exist_ok=True)
    workspace.chmod(0o700)
    path = tmp_path / "c.toml"
    path.write_text(CONFIG_TOML.format(workspace=workspace) + git)
    return config.load(path)


def test_the_operator_transport_wins_over_the_policy_and_defaults_to_ssh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wiki, "operator_git_table", lambda _upstream: None)
    assert wiki.transport_for(_config(tmp_path)) == "ssh"
    assert wiki.transport_for(_config(tmp_path, '\n[git]\ntransport = "https"\n')) == "https"
    monkeypatch.setattr(wiki, "operator_git_table", lambda _upstream: {"transport": "ssh"})
    assert wiki.transport_for(_config(tmp_path, '\n[git]\ntransport = "https"\n')) == "ssh"
    monkeypatch.setattr(wiki, "operator_git_table", lambda _upstream: {"transport": "ftp"})
    with pytest.raises(config.ConfigError, match="transport"):
        wiki.transport_for(_config(tmp_path))


# --- the store check cannot be aimed elsewhere -------------------------------------


def test_the_store_check_names_github_com_and_drops_steering_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, value in {
        "GH_HOST": "ghe.example.org",
        "GH_REPO": "acme/public",
        "GH_ENTERPRISE_TOKEN": "x",
        "GITHUB_ENTERPRISE_TOKEN": "x",
        "GH_CONFIG_DIR": "/tmp/gh",
        "GH_DEBUG": "api",
        "HTTPS_PROXY": "http://proxy.example.org:1",
        "https_proxy": "http://proxy.example.org:1",
        "ALL_PROXY": "socks5://proxy.example.org:1",
        "NO_PROXY": "*",
        "GH_TOKEN": "kept",
    }.items():
        monkeypatch.setenv(name, value)
    seen: list[tuple[list[str], dict[str, str]]] = []

    def record(argv: list[str], env: dict[str, str], _cwd: str) -> tuple[int, bytes, bytes]:
        seen.append((argv, env))
        return 0, b'{"private": true, "has_wiki": true}', b""

    with wiki.WikiRunner(TRACKER, allow_writes=True, exec_fn=record) as r:
        r.check_store()
    argv, env = seen[0]
    assert argv[:4] == ["gh", "api", "--hostname", "github.com"]
    assert argv[4] == "repos/acme/tracker"
    for dropped in (
        "GH_HOST",
        "GH_REPO",
        "GH_ENTERPRISE_TOKEN",
        "GITHUB_ENTERPRISE_TOKEN",
        "GH_CONFIG_DIR",
        "GH_DEBUG",
        "HTTPS_PROXY",
        "https_proxy",
        "ALL_PROXY",
        "NO_PROXY",
    ):
        assert dropped not in env
    assert env["GH_TOKEN"] == "kept"


@pytest.mark.parametrize(
    "argv",
    [
        ["gh", "api", "repos/acme/tracker", "--jq", "{private: .private, has_wiki: .has_wiki}"],
        [
            "gh",
            "api",
            "--hostname",
            "ghe.example.org",
            "repos/acme/tracker",
            "--jq",
            "{private: .private, has_wiki: .has_wiki}",
        ],
        [
            "gh",
            "api",
            "repos/acme/tracker",
            "--hostname",
            "github.com",
            "--jq",
            "{private: .private, has_wiki: .has_wiki}",
        ],
    ],
)
def test_a_store_check_without_hostname_github_com_is_refused(
    runner: wiki.WikiRunner, argv: list[str]
) -> None:
    with pytest.raises(procedures.RunnerRefused, match="only gh call"):
        runner.read(argv)


# --- page names carry the report prefix --------------------------------------------


def test_list_ignores_pages_without_the_report_prefix(
    runner_for: Callable[..., wiki.WikiRunner], bare: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wiki.page_put(runner_for(), name="scan-a", title="Scan A", text="a\n")
    other = tmp_path / "other"
    _git("clone", "--quiet", str(bare), str(other))
    (other / "reports" / "scan-b.md").write_text("not a report page\n")
    (other / "reports" / "report-Scan-C.md").write_text("not a slug\n")
    (other / "report-scan-d.md").write_text("outside reports/\n")
    _git("add", "-A", cwd=other)
    _git("commit", "--quiet", "-m", "Other pages", cwd=other)
    _git("push", "--quiet", "origin", "HEAD", cwd=other)
    capsys.readouterr()
    assert wiki.page_list(runner_for(allow_writes=False)) == 0
    listed = json.loads(capsys.readouterr().out)["reports"]
    assert listed == [{"name": "scan-a", "url": "https://github.com/acme/tracker/wiki/report-scan-a"}]
    with pytest.raises(procedures.ProcedureRefused, match="no report"):
        wiki.page_get(runner_for(allow_writes=False), name="scan-b")


# --- the store check guards the write path only ---------------------------------------


def _seen(r: wiki.WikiRunner) -> list[list[str]]:
    executor = r._exec
    assert isinstance(executor, LocalWiki)
    return executor.seen


def test_a_read_never_runs_gh(
    runner_for: Callable[..., wiki.WikiRunner], capsys: pytest.CaptureFixture[str]
) -> None:
    wiki.page_put(runner_for(), name="scan-a", title="Scan A", text="a\n")
    capsys.readouterr()
    # Even a store that would fail the check: a read does not ask.
    get = runner_for(allow_writes=False, private=False, has_wiki=False)
    assert wiki.page_get(get, name="scan-a") == 0
    lister = runner_for(allow_writes=False, private=False, has_wiki=False)
    assert wiki.page_list(lister) == 0
    capsys.readouterr()
    for r in (get, lister):
        assert all(argv[0] == "git" for argv in _seen(r))
        assert all(kind == "read" for kind, _ in r.calls)


def test_a_read_runner_refuses_the_gh_call() -> None:
    with wiki.WikiRunner(TRACKER, allow_writes=False, exec_fn=lambda *_: (0, b"", b"")) as r:
        with pytest.raises(procedures.RunnerRefused, match="read runs no gh"):
            r.check_store()
        with pytest.raises(procedures.RunnerRefused, match="a read runs no gh"):
            r.read(r.gh_argv())


def test_a_reads_git_keeps_the_proxy_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.org:3128")
    monkeypatch.setenv("no_proxy", "localhost")
    monkeypatch.setenv("GIT_SSH_COMMAND", "evil")
    envs: list[dict[str, str]] = []

    def record(argv: list[str], env: dict[str, str], _cwd: str) -> tuple[int, bytes, bytes]:
        envs.append(env)
        return 0, b"master\n", b""

    with wiki.WikiRunner(TRACKER, allow_writes=False, transport="https", exec_fn=record) as r:
        r.clone()
    git_envs = [e for e in envs if e.get("GIT_CONFIG_GLOBAL") == os.devnull]
    assert git_envs, "the clone ran with the isolated git environment"
    for env in git_envs:
        assert env["HTTPS_PROXY"] == "http://proxy.example.org:3128"
        assert env["no_proxy"] == "localhost"
        assert env["GIT_ALLOW_PROTOCOL"] == "https"
        assert "GIT_SSH_COMMAND" not in env


def test_a_put_runs_the_scrubbed_store_check_first(
    runner_for: Callable[..., wiki.WikiRunner],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.org:3128")
    monkeypatch.setenv("GH_HOST", "ghe.example.org")
    r = runner_for()
    envs: list[dict[str, str]] = []
    seen = _seen(r)
    executor = r._exec

    def spy(argv: list[str], env: dict[str, str], cwd: str) -> tuple[int, bytes, bytes]:
        envs.append(env)
        return executor(argv, env, cwd)

    r._exec = spy
    assert wiki.page_put(r, name="scan-a", title="Scan A", text="a\n") == 0
    capsys.readouterr()
    assert seen[0] == ["gh", "api", "--hostname", "github.com", "repos/acme/tracker", "--jq", wiki._REPO_JQ]
    assert r.calls[0][0] == "store-check"
    assert "HTTPS_PROXY" not in envs[0] and "GH_HOST" not in envs[0]
    assert all(argv[0] == "git" for argv in seen[1:])
