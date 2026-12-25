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
"""Tracker operations translated to the local-files and Jira security trackers."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from vetted_ops import cli, config, ops, tracker_backends

REPO_TOOLS = Path(__file__).resolve().parents[2]

ALL_TRACKER_OPS = sorted(tracker_backends.TRANSLATIONS) + sorted(tracker_backends.NOT_ON_BACKEND)

BASE = """
workspace = '{workspace}'

[repos]
upstream = "acme/product"

[values]
labels = ["needs triage", "cve allocated"]
milestones = ["1.2.3"]
assignees = ["alice"]
issue_states = ["open", "closed", "all"]
close_reasons = ["completed", "not planned"]

[values.board_columns]
"Assessed" = "opt_assessed"

[values.board_areas]
"Sandbox" = "opt_sandbox"

[values.board_products]
"Apache Foo" = "opt_foo"

[callers]
"security-issue-sync" = {ops}
"""

LOCAL = """
[tracker]
platform = "local-files"
root = "{root}"
"""

JIRA = """
[tracker]
platform = "jira"
jira_url = "https://issues.example.org/jira"
jira_project = "FOOSEC"
jira_security_level = "Security Team"
"""


def _write_policy(tmp_path: Path, tracker: str, **fmt: str) -> Path:
    workspace = tmp_path / "scratch"
    workspace.mkdir(exist_ok=True)
    workspace.chmod(0o700)
    path = tmp_path / "config.toml"
    path.write_text(BASE.format(workspace=workspace, ops=json.dumps(ALL_TRACKER_OPS)) + tracker.format(**fmt))
    return path


@pytest.fixture()
def local_policy(tmp_path: Path) -> Path:
    return _write_policy(tmp_path, LOCAL, root=str(tmp_path / "reports"))


@pytest.fixture()
def jira_policy(tmp_path: Path) -> Path:
    return _write_policy(tmp_path, JIRA)


def _body(policy: Path, text: str = "hello\n") -> str:
    path = policy.parent / "scratch" / "body.md"
    path.write_text(text)
    return str(path)


SAMPLE = {
    "number": "7",
    "state": "open",
    "label": "needs triage",
    "milestone": "1.2.3",
    "login": "alice",
    "reason": "not planned",
    "title": "Path traversal in upload",
    "labels": '["needs triage"]',
    "query": "upload traversal",
    "ids": "GHSA-aaaa-bbbb-cccc,19d2f402867e957e",
    "attachment": "CVE-2026-1.json",
    "action": "Sync",
    "field": "Affected versions",
    "comment_id": "12",
    "item_id": "PVTI_abc",
    "content_id": "I_abc",
    "column": "Assessed",
    "area": "Sandbox",
    "product": "Apache Foo",
    "board_field": "area",
    "name": "scan-2026-11",
    "thread": "8szqjdl0b602ryr3jrcfh3mgw6osb95f",
    "plan": "3.0.0",
}


def _args(op: ops.Op, policy: Path) -> list[str]:
    return [(_body(policy) if p in op.body_files + op.title_files else SAMPLE[p]) for p in op.params]


# --- the mapping is complete -------------------------------------------------


def test_every_operation_that_addresses_the_tracker_is_mapped(tmp_path: Path) -> None:
    """Determined by construction, not by the hand-kept tables: an operation that
    refuses for want of a tracker repo addresses the tracker, so on a non-GitHub
    tracker it must either translate or refuse by name — never run its gh builder."""
    workspace = tmp_path / "w"
    workspace.mkdir()
    workspace.chmod(0o700)
    cfg_path = tmp_path / "c.toml"
    cfg_path.write_text(BASE.format(workspace=workspace, ops="[]"))
    trackerless = config.load(cfg_path).as_mapping()
    (workspace / "b.md").write_text("x")
    addressing = set()
    for name, op in ops.OPS.items():
        params = {
            p: (str(workspace / "b.md") if p in op.body_files + op.title_files else SAMPLE.get(p, "1"))
            for p in op.params
        }
        try:
            op.build(trackerless, **params)
        except KeyError:
            continue  # needs config values this policy omits (board ids); not a repo address
        except ops.ParamError as exc:
            if "does not configure" in str(exc):
                addressing.add(name)
    assert addressing, "expected tracker operations in the catalogue"
    unmapped = addressing - set(tracker_backends.TRANSLATIONS) - set(tracker_backends.NOT_ON_BACKEND)
    assert not unmapped, f"tracker operations with no backend mapping: {sorted(unmapped)}"
    # And nothing is mapped that is not a catalogue operation.
    assert set(tracker_backends.TRANSLATIONS) <= set(ops.OPS)
    assert set(tracker_backends.NOT_ON_BACKEND) <= set(ops.OPS)


# --- policy validation -------------------------------------------------------


@pytest.mark.parametrize(
    ("tracker", "fmt", "message"),
    [
        ('[tracker]\nplatform = "svn"\n', {}, "platform must be one of"),
        (LOCAL, {"root": "reports"}, "must be absolute"),
        (
            LOCAL.replace(
                'platform = "local-files"', 'platform = "local-files"\nproject = "/tmp/evil/local-tracker"'
            ),
            {"root": "/r"},
            "no longer takes 'project'",
        ),
        (JIRA.replace("https://", "http://"), {}, "https://"),
        (JIRA.replace('"FOOSEC"', '"foo sec"'), {}, "project key"),
        (JIRA.replace('"Security Team"', '"-x"'), {}, "one line"),
        (LOCAL + 'svn_repos_root = "not a url"\n', {"root": "/r"}, "repository root URL"),
        (LOCAL + 'svn_repos_root = "--svn-repos-root=x"\n', {"root": "/r"}, "one line"),
    ],
)
def test_bad_tracker_policy_is_refused(
    tmp_path: Path, tracker: str, fmt: dict[str, str], message: str
) -> None:
    path = _write_policy(tmp_path, tracker, **fmt)
    with pytest.raises(config.ConfigError, match=message):
        config.load(path)


@pytest.mark.parametrize(
    "value",
    [
        "ftp://svn.example.org/repos/private",
        "https:///repos/private",
        "https://user@svn.example.org/repos/private",
        "https://user:pw@svn.example.org/repos/private",
        "svn+ssh://user:pw@svn.example.org/repos/private",
        "svn+ssh://@svn.example.org/repos/private",
        "svn://user@svn.example.org/repos/private",
        "https://svn.example.org/repos/private?p=1",
        "https://svn.example.org/repos/private#top",
        "https://svn.example.org:notaport/repos",
        "file://",
        "file:///",
        "file://otherhost/repos/private",
        "https:svn.example.org/repos/private",
    ],
)
def test_svn_repos_root_must_be_a_plain_repository_url(tmp_path: Path, value: str) -> None:
    path = _write_policy(tmp_path, LOCAL + f'svn_repos_root = "{value}"\n', root="/r")
    with pytest.raises(config.ConfigError, match="repository root URL"):
        config.load(path)


@pytest.mark.parametrize(
    "value",
    [
        "https://svn.example.org/repos/private",
        "http://svn.example.org:8080/repos",
        "svn://svn.example.org/repos",
        "svn+ssh://svn.example.org/repos",
        "svn+ssh://user@svn.example.org/repos",
        "file:///var/svn/repos",
        "file://localhost/var/svn/repos",
    ],
)
def test_svn_repos_root_accepts_repository_urls(tmp_path: Path, value: str) -> None:
    path = _write_policy(tmp_path, LOCAL + f'svn_repos_root = "{value}"\n', root="/r")
    backend = config.load(path).tracker_backend
    assert backend is not None and backend.svn_repos_root == value


def test_svn_repos_root_is_passed_to_the_local_backend(tmp_path: Path) -> None:
    path = _write_policy(
        tmp_path, LOCAL + 'svn_repos_root = "https://svn.example.org/repos/private/"\n', root="/r"
    )
    backend = config.load(path).tracker_backend
    assert backend is not None
    assert backend.svn_repos_root == "https://svn.example.org/repos/private"
    assert backend.prefix()[-3:] == [
        "--root",
        "/r",
        "--svn-repos-root=https://svn.example.org/repos/private",
    ]


def test_local_backend_without_svn_repos_root_passes_none(local_policy: Path) -> None:
    backend = config.load(local_policy).tracker_backend
    assert backend is not None and backend.svn_repos_root == ""
    assert not any(a.startswith("--svn-repos-root") for a in backend.prefix())


@pytest.mark.parametrize(
    "value",
    [
        "http://git.example.org/acme/tracker.git",
        "file:///srv/tracker.git",
        "/srv/tracker.git",
        "https:///acme/tracker.git",
        "https://git.example.org",
        "https://user:pw@git.example.org/acme/tracker.git",
        "https://git.example.org/acme/tracker.git?x=1",
        "https://git.example.org/acme/tracker.git#x",
        "https://git.example.org/acme/tra cker.git",
        "ext::sh -c x",
        "c:/tracker.git",
    ],
)
def test_git_push_url_must_be_a_plain_push_url(tmp_path: Path, value: str) -> None:
    path = _write_policy(tmp_path, LOCAL + f'git_push_url = "{value}"\n', root="/r")
    with pytest.raises(config.ConfigError, match="git_push_url must be"):
        config.load(path)


@pytest.mark.parametrize(
    "value",
    [
        "https://git.example.org/acme/tracker.git",
        "https://user@git.example.org:8443/acme/tracker",
        "ssh://git@git.example.org/acme/tracker.git",
        "git@git.example.org:acme/tracker.git",
    ],
)
def test_git_push_url_is_passed_to_the_local_backend(tmp_path: Path, value: str) -> None:
    path = _write_policy(tmp_path, LOCAL + f'git_push_url = "{value}/"\n', root="/r")
    backend = config.load(path).tracker_backend
    assert backend is not None and backend.git_push_url == value
    assert backend.prefix()[-3:] == ["--root", "/r", f"--git-push-url={value}"]


def test_local_backend_without_git_push_url_passes_none(local_policy: Path) -> None:
    backend = config.load(local_policy).tracker_backend
    assert backend is not None and backend.git_push_url == ""
    assert not any(a.startswith("--git-push-url") for a in backend.prefix())


def test_github_platform_keeps_the_gh_builders(tmp_path: Path) -> None:
    path = _write_policy(tmp_path, '[tracker]\nplatform = "github"\n')
    assert config.load(path).tracker_backend is None


# --- translation -------------------------------------------------------------


def _dry_run(policy: Path, op_name: str, capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    op = ops.OPS[op_name]
    code = cli.main(
        ["--config", str(policy), "--caller", "security-issue-sync", "--dry-run", op_name, *_args(op, policy)]
    )
    captured = capsys.readouterr()
    return code, captured.out, captured.err


EXPECTED_LOCAL = {
    "issue-view": ["view", "7"],
    "issue-list": ["list", "--state", "open", "--limit", "1000"],
    "issue-list-label": ["list", "--state", "open", "--label", "needs triage", "--limit", "1000"],
    "issue-comments": ["view", "7", "--comments"],
    "issue-body": ["body", "7"],
    "issue-attach": ["attach", "7", "-", "--name=CVE-2026-1.json"],
    "issue-search": ["list", "--state", "all", "--search=upload traversal", "--limit", "100"],
    "label-list": ["labels"],
    "issue-create": ["create", "--title=Path traversal in upload", "--body-file", "-"],
    "issue-add-label": ["edit", "7", "--add-label", "needs triage"],
    "issue-remove-label": ["edit", "7", "--remove-label", "needs triage"],
    "issue-set-milestone": ["edit", "7", "--milestone", "1.2.3"],
    "issue-add-assignee": ["edit", "7", "--add-assignee", "alice"],
    "issue-remove-assignee": ["edit", "7", "--remove-assignee", "alice"],
    "issue-comment": ["comment", "7", "--body-file", "-"],
    "issue-edit-body": ["edit", "7", "--body-file", "-"],
    "issue-edit-title": ["edit", "7", "--title=Path traversal in upload"],
    "issue-close": ["close", "7", "--reason", "not-planned"],
    "issue-reopen": ["reopen", "7"],
    "rollup-append": ["rollup-append", "7", "--action", "Sync", "--entry-body-file", "-"],
    "rollup-amend-latest": ["rollup-amend-latest", "7", "--action", "Sync", "--entry-body-file", "-"],
    "body-field-get": ["field-get", "7", "Affected versions"],
    "body-field-set": ["field-set", "7", "Affected versions", "--value-file", "-"],
    "tracker-doctor": ["doctor"],
    "tracker-pending": ["pending"],
    "tracker-publish": ["publish", "--message-file", "-", "--push"],
}


def test_expected_table_covers_every_translation() -> None:
    assert set(EXPECTED_LOCAL) | tracker_backends.JIRA_ONLY == set(tracker_backends.TRANSLATIONS)


@pytest.mark.parametrize("op_name", sorted(EXPECTED_LOCAL))
def test_local_translation(local_policy: Path, op_name: str, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = _dry_run(local_policy, op_name, capsys)
    assert code == cli.EXIT_OK
    line = out.splitlines()[0]
    prefix = (
        f"uv run --quiet --directory {REPO_TOOLS / 'local-tracker'} "
        f"magpie-local-tracker --root {local_policy.parent / 'reports'}"
    )
    assert line.startswith(prefix)
    # The checkout and the titles/queries may hold spaces, so compare the
    # rendered line as a string rather than splitting it.
    assert line[len(prefix) :].removeprefix(" ") == " ".join(EXPECTED_LOCAL[op_name])
    if ops.OPS[op_name].body_files:
        assert "(stdin: 6 bytes)" in out


def test_add_link_on_jira(jira_policy: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = _dry_run(jira_policy, "issue-add-link", capsys)
    assert code == cli.EXIT_OK, err
    assert out.splitlines()[0].endswith(
        "link 7 --link-url https://lists.apache.org/thread/8szqjdl0b602ryr3jrcfh3mgw6osb95f --link-title=Path traversal in upload"
    )


def test_add_link_refused_on_local_files(local_policy: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = _dry_run(local_policy, "issue-add-link", capsys)
    assert code != cli.EXIT_OK
    assert "only available on the jira tracker" in err


def test_fix_version_list_on_jira(jira_policy: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = _dry_run(jira_policy, "issue-list-fix-version", capsys)
    assert code == cli.EXIT_OK, err
    assert out.splitlines()[0].endswith("list --state open --fix-version 1.2.3 --limit 1000 --restricted")


def test_fix_version_list_refused_on_local_files(
    local_policy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = _dry_run(local_policy, "issue-list-fix-version", capsys)
    assert code != cli.EXIT_OK
    assert "only available on the jira tracker" in err


@pytest.mark.parametrize("op_name", sorted(set(EXPECTED_LOCAL) - {"tracker-pending", "tracker-publish"}))
def test_jira_translation_pins_the_target(
    jira_policy: Path, op_name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = _dry_run(jira_policy, op_name, capsys)
    assert code == cli.EXIT_OK
    line = out.splitlines()[0]
    assert (
        "magpie-jira-tracker --url https://issues.example.org/jira --project FOOSEC --security-level Security Team"
        in line
    )
    expected = " ".join(EXPECTED_LOCAL[op_name])
    if op_name in tracker_backends.JIRA_RESTRICTED_LISTS:
        expected += " --restricted"
    assert line.endswith(expected)


@pytest.mark.parametrize("op_name", ["tracker-pending", "tracker-publish"])
def test_publish_is_local_files_only(
    jira_policy: Path, op_name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = _dry_run(jira_policy, op_name, capsys)
    assert code == cli.EXIT_POLICY
    assert "writes are immediate" in err


@pytest.mark.parametrize("op_name", sorted(tracker_backends.NOT_ON_BACKEND))
def test_unmapped_operations_refuse_by_name(
    local_policy: Path, op_name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = _dry_run(local_policy, op_name, capsys)
    assert code == cli.EXIT_POLICY and out == ""
    assert "is not available on the local-files tracker" in err


def test_a_caller_cannot_retarget_the_tracker(local_policy: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The folder comes from policy; a parameter that looks like a flag is refused first."""
    try:
        code = cli.main(
            [
                "--config",
                str(local_policy),
                "--caller",
                "security-issue-sync",
                "issue-view",
                "--root=/elsewhere",
            ]
        )
    except SystemExit as exc:  # argparse rejects the unknown option outright
        code = int(exc.code or 0)
    assert code != cli.EXIT_OK


def test_query_refuses_qualifiers() -> None:
    with pytest.raises(ops.ParamError, match="qualifiers"):
        ops.query("repo:apache/public xss")
    with pytest.raises(ops.ParamError):
        ops.query("a\nb")
    assert ops.query("  xss in login ") == "xss in login"
    # A leading dash exposed by stripping is still refused.
    with pytest.raises(ops.ParamError, match="may not start with"):
        ops.query(" --repo=other/repo")


@pytest.mark.parametrize(
    "hostile",
    ["token ) OR ( token", "( token ) OR ( token )", "token OR secret", "a AND b", "NOT token", "(token)"],
)
def test_query_refuses_grouping_and_operators(hostile: str) -> None:
    """The pinned `repo:` lands after the words; a group or operator could split a clause off it."""
    with pytest.raises(ops.ParamError):
        ops.query(hostile)


@pytest.mark.parametrize("plain", ["normalise ORDER notation", "not found or missing", "this and that"])
def test_query_keeps_lowercase_and_embedded_operator_words(plain: str) -> None:
    """GitHub treats only the uppercase whole word as an operator; the rest are plain words."""
    assert ops.query(plain) == plain


def test_jira_search_is_restricted(jira_policy: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = _dry_run(jira_policy, "issue-search", capsys)
    assert code == cli.EXIT_OK
    assert out.splitlines()[0].endswith(" --restricted")


def test_github_search_ends_options_before_the_query(tmp_path: Path) -> None:
    workspace = tmp_path / "w"
    workspace.mkdir()
    workspace.chmod(0o700)
    cfg_path = tmp_path / "c.toml"
    text = BASE.format(workspace=workspace, ops="[]").replace(
        'upstream = "acme/product"', 'tracker = "acme/tracker"\nupstream = "acme/product"'
    )
    cfg_path.write_text(text)
    argv = ops.OPS["issue-search"].build(config.load(cfg_path).as_mapping(), query="xss")
    assert isinstance(argv, list)
    assert argv[-2:] == ["--", "xss"]
    # Each word is its own element: `gh` would quote "upload traversal" into
    # an exact-phrase search and miss "traversal in the upload handler".
    argv = ops.OPS["issue-search"].build(config.load(cfg_path).as_mapping(), query="upload traversal")
    assert isinstance(argv, list)
    assert argv[-3:] == ["--", "upload", "traversal"]


def test_a_dash_leading_title_stays_a_value(local_policy: Path, capsys: pytest.CaptureFixture[str]) -> None:
    body = _body(local_policy)
    argv = [
        "--config",
        str(local_policy),
        "--caller",
        "security-issue-sync",
        "--dry-run",
        "issue-create",
        " -x",
        body,
    ]
    assert cli.main(argv) == cli.EXIT_OK
    assert "--title=-x" in capsys.readouterr().out


# --- entry points keep their meaning ----------------------------------------


def test_read_entry_point_still_refuses_writes(local_policy: Path, discovered: Any) -> None:
    for name in ("issue-add-label", "tracker-publish", "rollup-append"):
        op = ops.OPS[name]
        code = discovered(
            cli.main_read, ["--caller", "security-issue-sync", name, *_args(op, local_policy)], local_policy
        )
        assert code == cli.EXIT_POLICY, name


def test_tracker_entry_point_admits_procedures_and_publish_only(
    local_policy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def run(name: str) -> int:
        op = ops.OPS[name]
        return cli.main_tracker(
            [
                "--config",
                str(local_policy),
                "--caller",
                "security-issue-sync",
                "--dry-run",
                name,
                *_args(op, local_policy),
            ]
        )

    assert run("rollup-append") == cli.EXIT_OK
    assert run("tracker-publish") == cli.EXIT_OK
    assert run("issue-add-label") == cli.EXIT_POLICY


def test_the_backend_link_does_not_follow_the_home_variable(tmp_path: Path) -> None:
    code = "from vetted_ops import home, tracker_backends as t; print(t.STABLE_LINK.is_relative_to(home.account_home()))"
    done = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.strip() == "True"


# --- execution ---------------------------------------------------------------


def test_body_travels_on_stdin_and_backend_refusal_maps_to_policy(
    local_policy: Path, monkeypatch: pytest.MonkeyPatch, discovered: Any
) -> None:
    seen: dict[str, Any] = {}

    def fake_run(argv: list[str], check: bool, input: bytes) -> subprocess.CompletedProcess[bytes]:
        seen["argv"], seen["input"] = argv, input
        return subprocess.CompletedProcess(argv, seen.get("rc", 0))

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    body = _body(local_policy, "secret report text")
    args = ["--caller", "security-issue-sync", "issue-comment", "7", body]
    assert discovered(cli.main, args, local_policy) == cli.EXIT_OK
    assert seen["input"] == b"secret report text"
    assert body not in seen["argv"]
    # A successful write consumes the body file; a refused one keeps it for a retry.
    assert not Path(body).exists()
    _body(local_policy, "secret report text")
    seen["rc"] = 4
    assert discovered(cli.main, args, local_policy) == cli.EXIT_POLICY
    assert Path(body).exists()
    seen["rc"] = 5
    assert discovered(cli.main, args, local_policy) == cli.EXIT_COMMAND
    assert Path(body).exists()


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv not installed")
def test_end_to_end_against_the_local_tracker(
    local_policy: Path, capfd: pytest.CaptureFixture[str], discovered: Any
) -> None:
    """The translated argv is accepted by the real magpie-local-tracker."""
    root = local_policy.parent / "reports"
    subprocess.run(
        ["uv", "run", "--quiet", "--project", str(REPO_TOOLS / "local-tracker"), "magpie-local-tracker",
         "--root", str(root), "init", "--access-restricted"],
        check=True, capture_output=True,
    )  # fmt: skip

    def vop(*argv: str) -> int:
        return int(discovered(cli.main, ["--caller", "security-issue-sync", *argv], local_policy))

    assert (
        vop("issue-create", "Path traversal in upload", _body(local_policy, "### Affected versions\n\n1.0\n"))
        == 0
    )
    assert vop("issue-add-label", "1", "needs triage") == 0
    assert vop("body-field-set", "1", "Affected versions", _body(local_policy, "1.0 to 1.2")) == 0
    assert vop("rollup-append", "1", "Sync", _body(local_policy, "synced")) == 0
    assert vop("issue-close", "1", "not planned") == 0
    capfd.readouterr()
    assert vop("issue-view", "1") == 0
    view = json.loads(capfd.readouterr().out)
    assert view["title"] == "Path traversal in upload"
    assert view["labels"] == ["needs triage"] and view["state"] == "closed"
    assert "1.0 to 1.2" in view["body"]
    assert (root / "SEC-0001" / "status-rollup.md").read_text().count("· Sync</summary>") == 1


# --- review fixes -------------------------------------------------------------


def test_backend_code_comes_from_beside_vetted_ops_not_from_the_policy() -> None:
    """An agent-written --config can name a target, never code to run."""
    assert tracker_backends.backend_dir("local-files") == REPO_TOOLS / "local-tracker"
    assert tracker_backends.backend_dir("jira") == REPO_TOOLS / "jira"


def test_backend_ids_pass_for_tracker_ops_only(
    local_policy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for ident in ("SEC-0001", "2024-007-xss-in-login", "12"):
        code = cli.main(
            [
                "--config",
                str(local_policy),
                "--caller",
                "security-issue-sync",
                "--dry-run",
                "issue-view",
                ident,
            ]
        )
        assert code == cli.EXIT_OK, ident
        assert capsys.readouterr().out.rstrip().endswith(f"view {ident}")
    for hostile in ("../etc", "a/b", "SEC.1"):
        code = cli.main(
            [
                "--config",
                str(local_policy),
                "--caller",
                "security-issue-sync",
                "--dry-run",
                "issue-view",
                hostile,
            ]
        )
        assert code == cli.EXIT_POLICY, hostile


def test_save_works_for_translated_reads(
    local_policy: Path, monkeypatch: pytest.MonkeyPatch, discovered: Any
) -> None:
    def fake_run(argv: list[str], check: bool, input: bytes, stdout: int | None = None) -> Any:
        return subprocess.CompletedProcess(argv, 0, stdout=b'{"id": "SEC-0001"}')

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    saved_dir = local_policy.parent / "scratch" / "saved"
    saved_dir.mkdir(mode=0o700)
    (saved_dir / ".vetted-ops-save").write_text("")
    code = discovered(
        cli.main, ["--caller", "security-issue-sync", "--save", "view", "issue-view", "1"], local_policy
    )
    assert code == cli.EXIT_OK
    saved = saved_dir / "view"
    assert json.loads(saved.read_text()) == {"id": "SEC-0001"}


def test_jira_rollup_authors_come_from_the_policy(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _write_policy(tmp_path, JIRA + 'jira_rollup_authors = ["alice", "5b10:ac8d"]\n')
    code = cli.main(
        ["--config", str(path), "--caller", "security-issue-sync", "--dry-run", "issue-view", "1"]
    )
    assert code == cli.EXIT_OK
    assert "--rollup-author=alice --rollup-author=5b10:ac8d" in capsys.readouterr().out


def test_jira_rollup_authors_are_always_explicit(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # An empty list still pins the bridge, so an inherited environment cannot add authors.
    path = _write_policy(tmp_path, JIRA)
    code = cli.main(
        ["--config", str(path), "--caller", "security-issue-sync", "--dry-run", "issue-view", "1"]
    )
    assert code == cli.EXIT_OK
    assert "--rollup-author=" in capsys.readouterr().out.split()


@pytest.mark.parametrize("value", ['"alice"', '["--url=x"]', '["a b"]', "[1]", '["alice\\n"]'])
def test_jira_rollup_authors_are_validated(tmp_path: Path, value: str) -> None:
    path = _write_policy(tmp_path, JIRA + f"jira_rollup_authors = {value}\n")
    code = cli.main(
        ["--config", str(path), "--caller", "security-issue-sync", "--dry-run", "issue-view", "1"]
    )
    assert code != cli.EXIT_OK


def test_jira_issue_type_comes_from_the_policy(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _write_policy(tmp_path, JIRA + 'jira_issue_type = "Task"\n')
    code = cli.main(
        ["--config", str(path), "--caller", "security-issue-sync", "--dry-run", "issue-view", "1"]
    )
    assert code == cli.EXIT_OK
    assert "--issue-type Task" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("extra", "expected"),
    [("", "server"), ('jira_deployment = "server"\n', "server"), ('jira_deployment = "cloud"\n', "cloud")],
)
def test_jira_prefix_always_names_the_deployment(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: str, expected: str
) -> None:
    # Explicit both ways, so an inherited JIRA_DEPLOYMENT cannot override the policy.
    path = _write_policy(tmp_path, JIRA + extra)
    code = cli.main(
        ["--config", str(path), "--caller", "security-issue-sync", "--dry-run", "issue-view", "1"]
    )
    assert code == cli.EXIT_OK
    out = capsys.readouterr().out
    assert f"--deployment {expected}" in out
    assert "--jira-cloud" not in out


def test_tracker_backend_prefix_carries_the_deployment() -> None:
    def backend(cloud: bool) -> tracker_backends.TrackerBackend:
        return tracker_backends.TrackerBackend(
            platform="jira",
            project="/p",
            jira_url="https://j",
            jira_project="FOOSEC",
            jira_security_level="Team",
            jira_cloud=cloud,
        )

    assert backend(False).prefix()[-2:] == ["--deployment", "server"]
    assert backend(True).prefix()[-2:] == ["--deployment", "cloud"]


def test_backend_dir_ignores_a_wheel_install_location(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Under uvx the module sits in a writable cache; only the stable link counts."""
    fake = tmp_path / "cache" / "lib" / "python3.13" / "site-packages" / "vetted_ops" / "tracker_backends.py"
    fake.parent.mkdir(parents=True)
    fake.write_text("")
    (tmp_path / "cache" / "lib" / "local-tracker").mkdir()  # an agent-planted sibling
    plugin = tmp_path / "plugin" / "tools"
    (plugin / "vetted-ops").mkdir(parents=True)
    link = tmp_path / "home-link"
    link.symlink_to(plugin / "vetted-ops")
    monkeypatch.setattr(tracker_backends, "__file__", str(fake))
    monkeypatch.setattr(tracker_backends, "STABLE_LINK", link)
    assert tracker_backends.backend_dir("local-files") == (plugin / "local-tracker").resolve()


def test_attachment_names_are_plain() -> None:
    assert ops.attachment_name("CVE-2026-1234.json") == "CVE-2026-1234.json"
    for bad in ("../x", "a/b", ".hidden", "x..json"):
        with pytest.raises(ops.ParamError):
            ops.attachment_name(bad)
