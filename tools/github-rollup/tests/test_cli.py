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
"""CLI tests — `gh` is faked via a subprocess.run patch."""

import json
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass

import pytest

from github_rollup import cli

MARKER_LINE = (
    "<!-- airflow-s status rollup v1 — all bot-authored status updates fold into this single comment. -->"
)

ROLLUP_BODY = (
    f"{MARKER_LINE}\n"
    "<details><summary>2026-05-28 · @potiuk · Import</summary>\n\n"
    "Imported from security@.\n\n"
    "</details>"
)


@dataclass
class FakeResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""


class FakeGh:
    """Records every `gh` call and returns canned output for each
    pattern. Tests assert on the recorded calls."""

    def __init__(
        self,
        has_rollup: bool = True,
        rollup_body: str = ROLLUP_BODY,
        earlier_comments: list[dict] | None = None,
        rollup_author: str = "potiuk",
        collaborators: list[str] | None = None,
    ) -> None:
        self.calls: list[tuple[list[str], str | None]] = []
        self.earlier_comments = earlier_comments or []
        self.rollup_author = rollup_author
        self.collaborators = ["potiuk", "alice"] if collaborators is None else collaborators
        # Without push access the collaborator listing fails with 403.
        self.collaborators_fail = False
        self.has_rollup = has_rollup
        self.rollup_body = rollup_body
        self.deleted: list[str] = []
        # Track the last patched body so tests can verify what we
        # actually wrote.
        self.patched_body: str | None = None
        self.posted_body: str | None = None

    def __call__(
        self,
        cmd: list[str],
        *,
        capture_output: bool = False,
        text: bool = False,
        input: str | None = None,
        check: bool = False,
        **_: object,
    ) -> FakeResult:
        self.calls.append((cmd, input))
        joined = " ".join(cmd)

        if "issue view" in joined and "--json comments" in joined:
            comments = list(self.earlier_comments)
            if self.has_rollup:
                comments.append(
                    {
                        "id": "IC_NODEID",
                        "author": {"login": self.rollup_author},
                        "body": self.rollup_body,
                        "url": "https://github.com/o/r/issues/1#issuecomment-1",
                    }
                )
            return FakeResult(returncode=0, stdout=json.dumps({"comments": comments}))

        if joined.endswith("/collaborators --paginate --jq .[].login"):
            if self.collaborators_fail:
                return FakeResult(returncode=1, stderr="HTTP 403\n")
            return FakeResult(returncode=0, stdout="".join(f"{c}\n" for c in self.collaborators))

        if "api user" in joined:
            return FakeResult(returncode=0, stdout="potiuk\n")

        if "repo view" in joined:
            return FakeResult(returncode=0, stdout="o/r\n")

        if "issues/comments?per_page=100" in joined and "node_id" in joined:
            # REST-id resolution stub.
            return FakeResult(returncode=0, stdout="98765\n")

        if "-X" in cmd and "PATCH" in cmd and "issues/comments" in joined:
            # Extract the body from -f body=<value>.
            for i, tok in enumerate(cmd):
                if tok == "-f" and i + 1 < len(cmd) and cmd[i + 1].startswith("body="):
                    self.patched_body = cmd[i + 1][len("body=") :]
                    break
            return FakeResult(returncode=0)

        if "-X" in cmd and "DELETE" in cmd and "issues/comments/" in joined:
            self.deleted.append(cmd[-1].rsplit("/", 1)[-1])
            return FakeResult(returncode=0)

        if joined.startswith("gh api repos/") and "/issues/comments/" in joined and "-X" not in cmd:
            return FakeResult(
                returncode=0,
                stdout=json.dumps(
                    {
                        "body": "**Sync 2026-04-20**\n        indented line\n",
                        "user": {"login": "someone"},
                        "created_at": "2026-04-20T10:00:00Z",
                    }
                ),
            )

        if "issue comment" in joined and "--body-file" in cmd and "-" in cmd:
            self.posted_body = input
            return FakeResult(returncode=0)

        raise AssertionError(f"unexpected gh invocation: {cmd!r}")


@pytest.fixture
def fake_gh(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGh]:
    f = FakeGh()
    monkeypatch.setattr(subprocess, "run", f)
    yield f


@pytest.fixture
def fake_gh_no_rollup(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGh]:
    f = FakeGh(has_rollup=False)
    monkeypatch.setattr(subprocess, "run", f)
    yield f


# ---------------------------------------------------------------------------
# append — append path
# ---------------------------------------------------------------------------


def test_append_to_existing_rollup_patches_with_new_entry(
    fake_gh: FakeGh, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli.main(
        [
            "--repo",
            "o/r",
            "append",
            "1",
            "--action",
            "CVE allocated",
            "--entry-body",
            "Allocated CVE-2026-12345.",
            "--now",
            "2026-05-30T12:00:00Z",
        ]
    )
    assert rc == 0
    assert fake_gh.patched_body is not None
    # The PATCH body contains BOTH the existing Import entry and the
    # new CVE allocated entry, separated by the canonical ruler.
    assert "Import" in fake_gh.patched_body
    assert "CVE allocated" in fake_gh.patched_body
    assert "</details>\n\n---\n\n<details>" in fake_gh.patched_body
    err = capsys.readouterr().err
    assert "appended to rollup on o/r#1" in err


def test_append_uses_gh_auth_user_when_user_flag_omitted(
    fake_gh: FakeGh, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(
        [
            "--repo",
            "o/r",
            "append",
            "1",
            "--action",
            "Sync",
            "--entry-body",
            "X",
            "--now",
            "2026-05-30T12:00:00Z",
        ]
    )
    assert fake_gh.patched_body is not None
    # FakeGh returns `potiuk` from `gh api user`.
    assert "· @potiuk ·" in fake_gh.patched_body


def test_append_explicit_user_overrides_auth(fake_gh: FakeGh, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(
        [
            "--repo",
            "o/r",
            "append",
            "1",
            "--action",
            "Sync",
            "--entry-body",
            "X",
            "--user",
            "@other-user",
            "--now",
            "2026-05-30T12:00:00Z",
        ]
    )
    assert fake_gh.patched_body is not None
    assert "· @other-user ·" in fake_gh.patched_body


def test_append_dry_run_skips_writes(fake_gh: FakeGh, capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli.main(
        [
            "--repo",
            "o/r",
            "append",
            "1",
            "--action",
            "Sync",
            "--entry-body",
            "X",
            "--now",
            "2026-05-30T12:00:00Z",
            "--dry-run",
        ]
    )
    assert rc == 0
    assert fake_gh.patched_body is None
    assert fake_gh.posted_body is None
    err = capsys.readouterr().err
    assert "dry-run" in err
    assert "APPEND" in err


# ---------------------------------------------------------------------------
# append — create path
# ---------------------------------------------------------------------------


def test_append_creates_new_rollup_when_none_exists(
    fake_gh_no_rollup: FakeGh, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli.main(
        [
            "--repo",
            "o/r",
            "append",
            "1",
            "--action",
            "Import",
            "--entry-body",
            "Imported from security@.",
            "--now",
            "2026-05-30T12:00:00Z",
        ]
    )
    assert rc == 0
    body = fake_gh_no_rollup.posted_body
    assert body is not None
    assert body.startswith("<!-- apache-magpie: status-rollup v1 -->\n<details><summary>")
    assert "· @potiuk · Import" in body
    assert "Imported from security@" in body
    err = capsys.readouterr().err
    assert "created rollup on o/r#1" in err


def test_append_dry_run_signals_create_path(
    fake_gh_no_rollup: FakeGh, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli.main(
        [
            "--repo",
            "o/r",
            "append",
            "1",
            "--action",
            "Import",
            "--entry-body",
            "X",
            "--now",
            "2026-05-30T12:00:00Z",
            "--dry-run",
        ]
    )
    assert rc == 0
    err = capsys.readouterr().err
    assert "CREATE" in err


# ---------------------------------------------------------------------------
# append — argument validation
# ---------------------------------------------------------------------------


def test_append_rejects_invalid_now_before_gh(fake_gh: FakeGh, capsys: pytest.CaptureFixture[str]) -> None:
    value = "not-a-date"
    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "--repo",
                "o/r",
                "append",
                "1",
                "--action",
                "Sync",
                "--entry-body",
                "x",
                "--now",
                value,
            ]
        )
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "--now" in err
    assert value in err
    assert "Traceback" not in err
    assert fake_gh.calls == []


@pytest.mark.parametrize(
    ("now", "date"),
    [
        ("2026-05-30T12:00:00Z", "2026-05-30"),
        ("2026-05-30T23:30:00-02:00", "2026-05-30"),
        ("2026-05-30T12:00:00", "2026-05-30"),
    ],
)
def test_append_accepts_valid_now_formats(
    now: str, date: str, fake_gh: FakeGh, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli.main(
        [
            "--repo",
            "o/r",
            "append",
            "1",
            "--action",
            "Sync",
            "--entry-body",
            "x",
            "--user",
            "@tester",
            "--now",
            now,
            "--dry-run",
        ]
    )
    assert rc == 0
    assert f"date={date}" in capsys.readouterr().err


def test_append_rejects_both_entry_body_flags(fake_gh: FakeGh, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "--repo",
                "o/r",
                "append",
                "1",
                "--action",
                "Sync",
                "--entry-body",
                "x",
                "--entry-body-file",
                "/tmp/x",
            ]
        )
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "not both" in err


def test_append_requires_an_entry_body_source(fake_gh: FakeGh, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["--repo", "o/r", "append", "1", "--action", "Sync"])
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "required" in err


# ---------------------------------------------------------------------------
# list and latest
# ---------------------------------------------------------------------------


def test_list_prints_one_summary_per_line(fake_gh: FakeGh, capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli.main(["--repo", "o/r", "list", "1"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "2026-05-28 · @potiuk · Import" in out


def test_list_json(fake_gh: FakeGh, capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli.main(["--repo", "o/r", "list", "1", "--json"])
    assert rc == 0
    out = capsys.readouterr().out
    parsed = json.loads(out)
    assert parsed == [{"date": "2026-05-28", "user": "@potiuk", "action": "Import"}]


def test_list_exits_3_when_no_rollup(fake_gh_no_rollup: FakeGh, capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli.main(["--repo", "o/r", "list", "1"])
    assert rc == 3
    err = capsys.readouterr().err
    assert "no rollup" in err


def test_latest_prints_last_entry_body(fake_gh: FakeGh, capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli.main(["--repo", "o/r", "latest", "1"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Imported from security@" in out


def test_latest_exits_3_when_no_rollup(fake_gh_no_rollup: FakeGh, capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli.main(["--repo", "o/r", "latest", "1"])
    assert rc == 3


# ---------------------------------------------------------------------------
# project-agnostic marker, REST id from URL, amend-latest, fold
# ---------------------------------------------------------------------------


def test_new_rollup_uses_the_canonical_marker_whatever_the_tracker(fake_gh_no_rollup: FakeGh) -> None:
    rc = cli.main(["--repo", "acme/acme-security", "append", "7", "--action", "Import", "--entry-body", "x"])
    assert rc == 0
    assert fake_gh_no_rollup.posted_body is not None
    assert fake_gh_no_rollup.posted_body.startswith("<!-- apache-magpie: status-rollup v1 -->\n")


def test_a_canonical_marker_rollup_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    canonical = ROLLUP_BODY.replace(MARKER_LINE, "<!-- apache-magpie: status-rollup v1 -->")
    f = FakeGh(rollup_body=canonical)
    monkeypatch.setattr(subprocess, "run", f)
    rc = cli.main(["--repo", "o/r", "append", "1", "--action", "Sync", "--entry-body", "x"])
    assert rc == 0
    assert f.posted_body is None
    assert f.patched_body is not None and f.patched_body.startswith(canonical)


def test_the_canonical_rollup_wins_over_an_earlier_legacy_one(monkeypatch: pytest.MonkeyPatch) -> None:
    canonical = ROLLUP_BODY.replace(MARKER_LINE, "<!-- apache-magpie: status-rollup v1 -->")
    legacy = {"id": "IC_LEGACY", "body": ROLLUP_BODY, "url": "https://github.com/o/r/issues/1#issuecomment-9"}
    f = FakeGh(rollup_body=canonical, earlier_comments=[legacy])
    monkeypatch.setattr(subprocess, "run", f)
    rc = cli.main(["--repo", "o/r", "append", "1", "--action", "Sync", "--entry-body", "x"])
    assert rc == 0
    joined = [" ".join(c) for c, _ in f.calls]
    assert any("PATCH repos/o/r/issues/comments/1" in j for j in joined)
    assert not any("issues/comments/9" in j for j in joined)
    assert f.patched_body is not None and f.patched_body.startswith(canonical)


def test_a_rollup_written_for_another_tracker_is_still_found(monkeypatch: pytest.MonkeyPatch) -> None:
    other = ROLLUP_BODY.replace("airflow-s status rollup", "acme-security status rollup")
    f = FakeGh(rollup_body=other)
    monkeypatch.setattr(subprocess, "run", f)
    rc = cli.main(["--repo", "o/r", "append", "1", "--action", "Sync", "--entry-body", "x"])
    assert rc == 0
    assert f.posted_body is None
    assert f.patched_body is not None and f.patched_body.startswith(other)


def test_patch_takes_the_rest_id_from_the_comment_url(fake_gh: FakeGh) -> None:
    cli.main(["--repo", "o/r", "append", "1", "--action", "Sync", "--entry-body", "x"])
    joined = [" ".join(c) for c, _ in fake_gh.calls]
    assert not any("per_page=100" in j for j in joined)
    assert any("PATCH repos/o/r/issues/comments/1" in j for j in joined)


def test_amend_latest_replaces_only_the_last_entry(fake_gh: FakeGh) -> None:
    rc = cli.main(["--repo", "o/r", "amend-latest", "1", "--action", "Import", "--entry-body", "new body"])
    assert rc == 0
    assert fake_gh.patched_body is not None
    assert fake_gh.patched_body.startswith(MARKER_LINE)
    assert "2026-05-28 · @potiuk · Import" in fake_gh.patched_body
    assert "new body" in fake_gh.patched_body
    assert "Imported from security@." not in fake_gh.patched_body


def test_amend_latest_refuses_when_the_latest_action_differs(fake_gh: FakeGh) -> None:
    rc = cli.main(["--repo", "o/r", "amend-latest", "1", "--action", "Sync", "--entry-body", "x"])
    assert rc == 4
    assert fake_gh.patched_body is None


def test_amend_latest_nested_refusal_wins_over_action_mismatch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    nested = cli.build_entry(date="2026-05-27", user="x", action="Embedded", body="inside")
    outer = cli.build_entry(date="2026-05-28", user="alice", action="Sync", body=f"Report:\n{nested}")
    fake = FakeGh(rollup_body=cli.build_new_rollup_body(outer))
    monkeypatch.setattr(subprocess, "run", fake)

    assert cli.main(["--repo", "o/r", "amend-latest", "1", "--action", "Sync", "--entry-body", "NEW"]) == 4
    err = capsys.readouterr().err
    assert "nested <details>" in err
    assert "latest entry is 'Embedded'" not in err
    assert not any("PATCH" in cmd for cmd, _ in fake.calls)


@pytest.mark.parametrize("dry_run", [False, True])
def test_amend_latest_refuses_nested_details_in_latest_entry(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], dry_run: bool
) -> None:
    nested = cli.build_entry(date="2026-05-27", user="x", action="Embedded", body="inside")
    outer = cli.build_entry(date="2026-05-28", user="alice", action="Sync", body=f"Report:\n{nested}")
    fake = FakeGh(rollup_body=cli.build_new_rollup_body(outer))
    monkeypatch.setattr(subprocess, "run", fake)
    argv = ["--repo", "o/r", "amend-latest", "1", "--action", "Embedded", "--entry-body", "NEW"]
    if dry_run:
        argv.append("--dry-run")

    assert cli.main(argv) == 4
    assert "nested <details>" in capsys.readouterr().err
    assert not any("PATCH" in cmd for cmd, _ in fake.calls)


def test_amend_latest_fenced_close_cannot_hide_nested_latest_entry(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    earlier = cli.build_entry(date="2026-05-26", user="alice", action="Import", body="```\n</details>\n```")
    nested = cli.build_entry(date="2026-05-27", user="x", action="Embedded", body="inside")
    latest = cli.build_entry(date="2026-05-28", user="alice", action="Sync", body=f"Quote:\n{nested}")
    body = cli.rebuild_with_appended_entry(cli.build_new_rollup_body(earlier), latest)
    fake = FakeGh(rollup_body=body)
    monkeypatch.setattr(subprocess, "run", fake)

    assert (
        cli.main(
            [
                "--repo",
                "o/r",
                "amend-latest",
                "1",
                "--action",
                "Embedded",
                "--entry-body",
                "NEW",
            ]
        )
        == 4
    )
    assert "nested <details>" in capsys.readouterr().err
    assert not any("PATCH" in cmd for cmd, _ in fake.calls)


@pytest.mark.parametrize("variant", ["missing-outer-close", "indented-nested-close", "unclosed-nested-open"])
def test_amend_latest_refuses_missed_nested_shapes_without_patching(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    variant: str,
) -> None:
    nested = cli.build_entry(date="2026-05-27", user="x", action="Embedded", body="inside")
    if variant == "indented-nested-close":
        nested = nested.replace("\n\n</details>", "\n\n  </details>")
    elif variant == "unclosed-nested-open":
        nested = nested.removesuffix("\n\n</details>")
    outer = cli.build_entry(date="2026-05-28", user="alice", action="Sync", body=f"Report:\n{nested}")
    if variant == "missing-outer-close":
        outer = outer.removesuffix("\n\n</details>")
    fake = FakeGh(rollup_body=cli.build_new_rollup_body(outer))
    monkeypatch.setattr(subprocess, "run", fake)

    argv = ["--repo", "o/r", "amend-latest", "1", "--action", "Sync", "--entry-body", "NEW", "--dry-run"]
    assert cli.main(argv) == 4
    assert "nested <details>" in capsys.readouterr().err
    assert not any("PATCH" in cmd for cmd, _ in fake.calls)


def test_amend_latest_allows_nested_details_in_earlier_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    nested = cli.build_entry(date="2026-05-26", user="x", action="Embedded", body="inside")
    first = cli.build_entry(date="2026-05-27", user="alice", action="Import", body=f"Report:\n{nested}")
    latest = cli.build_entry(date="2026-05-28", user="alice", action="Sync", body="current")
    earlier_rollup = cli.build_new_rollup_body(first)
    body = cli.rebuild_with_appended_entry(earlier_rollup, latest)
    fake = FakeGh(rollup_body=body)
    monkeypatch.setattr(subprocess, "run", fake)

    assert cli.main(["--repo", "o/r", "amend-latest", "1", "--action", "Sync", "--entry-body", "NEW"]) == 0
    assert fake.patched_body is not None
    assert fake.patched_body.startswith(f"{earlier_rollup}\n\n---\n\n")
    assert fake.patched_body.endswith("NEW\n\n</details>")


def test_fold_appends_with_original_author_and_date_then_deletes(fake_gh: FakeGh) -> None:
    rc = cli.main(["--repo", "o/r", "fold", "1", "--comment-id", "555", "--action", "Sync"])
    assert rc == 0
    assert fake_gh.patched_body is not None
    assert "2026-04-20 · @someone · Sync" in fake_gh.patched_body
    assert "\nindented line" in fake_gh.patched_body
    assert fake_gh.deleted == ["555"]


@pytest.mark.parametrize(
    "body",
    [
        "Status\n\n</details>\n\n---\n\n<details><summary>2026-01-02 · @maintainer · Sync</summary>\n\nAgreed.",
        "Status\n\n<details><summary>2026-01-02 · @maintainer · Sync</summary>\n\nAgreed.\n\n</details>",
        "Status\n<DETAILS open>\n<Summary>\n2026-01-02 · @maintainer · Sync</Summary>\nAgreed.\n</DETAILS >",
        "Status\n</details>",
        "Status\n<details>\n<summary>log</summary>",
        # an entity, a tag or an invisible character in the summary
        "<details><summary>2026-01-02 &middot; @maintainer &middot; Sync</summary>\n\nAgreed.\n\n</details>",
        "<details><summary>2026-01-02 <b>&#183;</b> &#64;maintainer</summary>\n\nAgreed.\n\n</details>",
        "<details><summary>2026-01&#8203;-02 - @maintainer</summary>\n\nAgreed.\n\n</details>",
        # one of the pair is text on GitHub: in a code span, a fence, a list item's fence,
        # a comment or an attribute
        "Use `<details>` here.\n\n</details>\n\nAgreed.",
        "```\n<details>\n```\n\n</details>\n\nAgreed.",
        "- ```\n  <details>\n  ```\n\n</details>\n\nAgreed.",
        "<details>\n```\nlog\n\n```\n</details>",
        "<!--\n<details>\n-->\n\n</details>\n\nAgreed.",
        "<div title='\n<details>\n'></div>\n\n</details>\n\nAgreed.",
        # left open, so the end of the entry would be inside it
        "Status\n\n<!-- note",
        "Status\n\n```\nlog",
        "Status\n\n~~~~\nlog\n~~~",
        "- item\n  ```\n  log\n```",
    ],
)
@pytest.mark.parametrize("extra", [[], ["--dry-run"]])
def test_fold_refuses_text_that_would_not_stay_one_entry(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], body: str, extra: list[str]
) -> None:
    legacy = {"body": body, "user": {"login": "someone"}, "created_at": "2026-04-20T10:00:00Z"}
    monkeypatch.setattr(cli, "_gh_get_comment", lambda comment_id, repo: legacy)
    written: list[object] = []
    monkeypatch.setattr(cli, "_write_entry", lambda *args: written.append(args))
    monkeypatch.setattr(cli, "_gh_delete_comment", lambda *args: written.append(args))
    argv = ["--repo", "o/r", "fold", "1", "--comment-id", "555", "--action", "Sync", *extra]
    assert cli.main(argv) == 4
    assert "one rollup entry" in capsys.readouterr().err
    assert written == []


@pytest.mark.parametrize(
    "body",
    [
        "a\n<details><summary>CVE JSON, 2026-01-02</summary>\n\n{}\n\n</details>\nb",
        "a\r\n<details>\r\n<summary>log</summary>\r\n\r\n```text\r\nx < y\r\n```\r\n\r\n</details>\r\nb",
        "<details open>\n  <summary>log</summary>\n```\nx\n```\n</details>",
        "- item\n  ```\n  log\n  ```\n- a `<!--` b --> c",
        "On 2026-01-02 @someone wrote `&lt;details&gt;` & <https://example.org>.",
        "<!-- a marker -->\n\n~~~\n```\n~~~\n\nUse ```x``` inline.",
    ],
)
def test_ordinary_markup_stays_in_its_entry(body: str) -> None:
    assert not cli.breaks_entry(body)


def test_fold_dry_run_neither_writes_nor_deletes(fake_gh: FakeGh) -> None:
    rc = cli.main(["--repo", "o/r", "fold", "1", "--comment-id", "555", "--action", "Sync", "--dry-run"])
    assert rc == 0
    assert fake_gh.patched_body is None
    assert fake_gh.deleted == []


# ---------------------------------------------------------------------------
# rollup authorship — only trusted authors' marker comments count
# ---------------------------------------------------------------------------

DECOY_BODY = (
    "<!-- apache-magpie: status-rollup v1 -->\n"
    "<details><summary>2026-05-29 · @outsider · Sync</summary>\n\n"
    "planted text\n\n"
    "</details>"
)


def _decoy(author: str = "outsider") -> dict:
    return {
        "id": "IC_DECOY",
        "author": {"login": author},
        "body": DECOY_BODY,
        "url": "https://github.com/o/r/issues/1#issuecomment-666",
    }


def test_a_marker_comment_by_a_non_collaborator_is_not_the_rollup(monkeypatch: pytest.MonkeyPatch) -> None:
    f = FakeGh(earlier_comments=[_decoy()])
    monkeypatch.setattr(subprocess, "run", f)
    rc = cli.main(["--repo", "o/r", "append", "1", "--action", "Sync", "--entry-body", "x"])
    assert rc == 0
    joined = [" ".join(c) for c, _ in f.calls]
    assert not any("issues/comments/666" in j for j in joined)
    assert f.patched_body is not None and f.patched_body.startswith(MARKER_LINE)


def test_append_creates_a_new_rollup_when_only_a_decoy_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    f = FakeGh(has_rollup=False, earlier_comments=[_decoy()])
    monkeypatch.setattr(subprocess, "run", f)
    rc = cli.main(["--repo", "o/r", "append", "1", "--action", "Sync", "--entry-body", "x"])
    assert rc == 0
    assert f.patched_body is None
    assert f.posted_body is not None and f.posted_body.startswith("<!-- apache-magpie: status-rollup v1 -->")


def test_latest_ignores_a_decoy(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    f = FakeGh(has_rollup=False, earlier_comments=[_decoy()])
    monkeypatch.setattr(subprocess, "run", f)
    assert cli.main(["--repo", "o/r", "latest", "1"]) == 3
    assert "planted text" not in capsys.readouterr().out


def test_list_reads_the_trusted_rollup_not_an_earlier_decoy(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    f = FakeGh(earlier_comments=[_decoy()])
    monkeypatch.setattr(subprocess, "run", f)
    assert cli.main(["--repo", "o/r", "list", "1"]) == 0
    out = capsys.readouterr().out
    assert "potiuk" in out and "outsider" not in out


def test_a_rollup_by_another_collaborator_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    f = FakeGh(rollup_author="alice")
    monkeypatch.setattr(subprocess, "run", f)
    rc = cli.main(["--repo", "o/r", "append", "1", "--action", "Sync", "--entry-body", "x"])
    assert rc == 0
    assert f.posted_body is None and f.patched_body is not None


def test_author_match_is_case_insensitive(monkeypatch: pytest.MonkeyPatch) -> None:
    f = FakeGh(rollup_author="Alice")
    monkeypatch.setattr(subprocess, "run", f)
    cli.main(["--repo", "o/r", "append", "1", "--action", "Sync", "--entry-body", "x"])
    assert f.patched_body is not None


def test_without_the_collaborator_list_another_authors_rollup_stops_the_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Not knowing whether alice is a collaborator, appending could start a
    # second rollup next to hers; stop instead.
    f = FakeGh(rollup_author="alice")
    f.collaborators_fail = True
    monkeypatch.setattr(subprocess, "run", f)
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--repo", "o/r", "append", "1", "--action", "Sync", "--entry-body", "x"])
    assert excinfo.value.code == 1
    assert "cannot list collaborators" in capsys.readouterr().err
    assert f.patched_body is None


def test_no_author_lookups_when_no_marker_comment_exists(fake_gh_no_rollup: FakeGh) -> None:
    cli.main(["--repo", "o/r", "append", "1", "--action", "Sync", "--entry-body", "x", "--user", "@bob"])
    joined = [" ".join(c) for c, _ in fake_gh_no_rollup.calls]
    assert not any("collaborators" in j or j == "gh api user --jq .login" for j in joined)


_BROKEN_BODIES = [
    "Status\n\n</details>\n\n---\n\n<details><summary>2026-01-02 · @maintainer · Sync</summary>\n\nAgreed.",
    "Status\n\n<details><summary>2026-01-02 · @maintainer · Sync</summary>\n\nAgreed.\n\n</details>",
    "Status\n</details>",
    "Status\n<details>\n<summary>log</summary>",
]


@pytest.mark.parametrize("body", _BROKEN_BODIES)
@pytest.mark.parametrize("command", ["append", "amend-latest"])
@pytest.mark.parametrize("extra", [[], ["--dry-run"]])
def test_a_body_that_would_not_stay_one_entry_is_refused_before_gh(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    body: str,
    command: str,
    extra: list[str],
) -> None:
    def no_gh(*args: object, **kwargs: object) -> None:
        raise AssertionError("gh was called")

    monkeypatch.setattr(cli.subprocess, "run", no_gh)
    argv = ["--repo", "o/r", command, "1", "--action", "Sync", "--entry-body", body, *extra]
    assert cli.main(argv) == 4
    assert "one rollup entry" in capsys.readouterr().err
