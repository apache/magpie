# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
import errno
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any, override

import pytest

from magpie_local_tracker import main, sections
from magpie_local_tracker import metadata as md
from magpie_local_tracker import vcs as _vcs
from magpie_local_tracker.descriptor import DESCRIPTOR_NAME, load
from magpie_local_tracker.detect import detect
from magpie_local_tracker.store import Tracker, TrackerError

_REAL_PUSH_PARENT = _vcs._push_parent


@pytest.fixture(autouse=True)
def _allow_local_test_remotes(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """The tests push to bare repositories on disk; production allows only
    https/ssh. Widened here, in-process, never through the environment.
    The push is prepared under a folder of the test, not the real home."""
    from magpie_local_tracker import vcs

    pushes = tmp_path_factory.mktemp("push")
    monkeypatch.setattr(vcs, "_push_parent", lambda: pushes)
    monkeypatch.setattr(vcs, "_GIT_SAFE", (*vcs._GIT_SAFE, "-c", "protocol.file.allow=always"))
    monkeypatch.setattr(vcs, "_PUSH_SCHEMES", (*vcs._PUSH_SCHEMES, "file"))
    original = vcs.push_url_allowed
    monkeypatch.setattr(
        vcs, "push_url_allowed", lambda url: url.startswith(("/", "file:///")) or original(url)
    )


def run(capsys: pytest.CaptureFixture[str], root: Path, *args: str) -> tuple[int, Any]:
    code = main(["--root", str(root), *args])
    out = capsys.readouterr().out
    return code, (json.loads(out) if out.strip() else None)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def fresh(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Path:
    root = tmp_path / "security"
    assert run(capsys, root, "init", "--access-restricted")[0] == 0
    return root


def new_report(
    capsys: pytest.CaptureFixture[str], root: Path, tmp_path: Path, title: str = "XSS in login"
) -> str:
    t = write(tmp_path / "title.txt", title)
    b = write(tmp_path / "body.md", "### Reporter\n\nAlice\n\n### Affected versions\n\n_No response_\n")
    code, out = run(
        capsys, root, "create", "--title-file", str(t), "--body-file", str(b), "--label", "needs triage"
    )
    assert code == 0
    return out["id"]


# ---------------------------------------------------------------- metadata


def test_front_matter_round_trip_keeps_order_and_unknown_keys() -> None:
    text = '---\ntitle: "RCE: in parser"\nstate: open\nlabels: [a, "b c"]\ncustom: x\n---\n\nBody\n'
    meta, body = md.split(text)
    assert meta.values == {"title": "RCE: in parser", "state": "open", "labels": ["a", "b c"], "custom": "x"}
    assert body == "Body\n"
    assert md.split(md.render(meta, body)) == (meta, body)


def test_front_matter_block_lists() -> None:
    meta, _ = md.split("---\nlabels:\n  - one\n  - two\nmilestone:\n---\nx\n")
    assert meta.values["labels"] == ["one", "two"]
    assert meta.values["milestone"] is None
    assert meta.list_style == "block"
    assert "  - one" in md.render(meta, "x\n")


def test_an_unterminated_front_matter_block_keeps_its_keys() -> None:
    """A block that never closes is still read; it is the body that cannot be told from it."""
    meta, _body = md.split("---\ntitle: Broken report\nstate: closed\n")
    assert meta.style == "front-matter"
    assert meta.values == {"title": "Broken report", "state": "closed"}
    assert meta.unsupported


def test_an_unterminated_front_matter_block_stops_at_its_leading_block() -> None:
    """Only the leading block is metadata; a body line that reads like a key is not."""
    meta, body = md.split("---\ntitle: Broken report\nstate: closed\n\nSee https://example.com\n")
    assert meta.values == {"title": "Broken report", "state": "closed"}
    assert body == "See https://example.com\n"


def test_an_unterminated_front_matter_block_does_not_read_a_url_as_a_key() -> None:
    """A bare URL in the body looks like a key; it must stay in the body."""
    meta, body = md.split("---\ntitle: Broken report\n\nhttps://example.com\n")
    assert meta.values == {"title": "Broken report"}
    assert body == "https://example.com\n"


def test_bold_fields_with_h1() -> None:
    meta, body = md.split("# Title here\n\n**Status:** Open\n**Labels:** a, b\n\n## Details\n\ntext\n")
    assert meta.style == "bold-fields"
    assert meta.values == {"Status": "Open", "Labels": ["a", "b"]}
    assert body.startswith("# Title here\n")
    rendered = md.render(meta, body)
    assert rendered.startswith("# Title here\n\n**Status:** Open\n**Labels:** a, b\n")


# ---------------------------------------------------------------- sections


def test_field_set_replaces_and_appends() -> None:
    body = "### A\n\none\n\n### B\n\ntwo\n"
    new, created = sections.set_field(body, "a", "uno", 3)
    assert not created and "uno" in new and "one" not in new and "two" in new
    new, created = sections.set_field(new, "C", "three", 3)
    assert created and new.rstrip().endswith("### C\n\nthree")
    assert sections.get_field(new, "b") == "two"
    assert sections.get_field(new, "missing") is None


def test_headings_inside_code_fences_are_ignored() -> None:
    body = "### A\n\n```\n### B\n```\n\n### C\n\nc\n"
    # Every `###` line ends a field, fence or not, so the fenced `### B` ends
    # field A; a heading inside a closed block is never a field, so B is
    # absent, and a copy outside the fence is the field.
    assert sections.get_field(body, "A") == "```"
    assert sections.get_field(body, "B") is None
    assert sections.get_field(body + "\n### B\n\nreal\n", "B") == "real"
    assert sections.get_field(body, "C") == "c"


def test_rollup_append_and_amend() -> None:
    first = sections.rollup_append(None, "trk", sections.render_entry("2026-01-01", "@a", "Import", "  x"))
    assert first.startswith("<!-- trk status rollup v1")
    assert "\nx\n" in first  # left-trimmed
    second = sections.rollup_append(first, "trk", sections.render_entry("2026-01-02", "@b", "Sync", "y"))
    assert "\n\n---\n\n<details><summary>2026-01-02 · @b · Sync</summary>" in second
    assert sections.rollup_amend_latest(second, "Import", "z") is None
    amended = sections.rollup_amend_latest(second, "Sync", "z")
    assert (
        amended is not None
        and amended.count("<details>") == 2
        and "\nz\n" in amended
        and "\ny\n" not in amended
    )


# ---------------------------------------------------------------- default format, every op


def test_full_lifecycle_default_format(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ident = new_report(capsys, fresh, tmp_path)
    assert ident == "SEC-0001"
    assert (fresh / "SEC-0001" / "issue.md").is_file()
    assert new_report(capsys, fresh, tmp_path, "Second") == "SEC-0002"

    _, view = run(capsys, fresh, "view", "1")
    assert view["title"] == "XSS in login" and view["state"] == "open"
    assert view["labels"] == ["needs triage"]

    code, _ = run(capsys, fresh, "edit", ident, "--add-label", "cve allocated", "--remove-label", "needs triage",
                  "--add-assignee", "@bob", "--milestone", "1.2.3")  # fmt: skip
    assert code == 0
    _, view = run(capsys, fresh, "view", ident)
    assert view["labels"] == ["cve allocated"] and view["assignees"] == ["@bob"]
    assert view["milestone"] == "1.2.3"

    value = write(tmp_path / "v.md", "1.0 to 1.2")
    _, out = run(capsys, fresh, "field-set", ident, "Affected versions", "--value-file", str(value))
    assert out == {"id": ident, "heading": "Affected versions", "created": False}
    _, out = run(capsys, fresh, "field-get", ident, "affected versions")
    assert out["value"] == "1.0 to 1.2"

    c = write(tmp_path / "c.md", "Looks valid.")
    _, out = run(capsys, fresh, "comment", ident, "--body-file", str(c), "--author", "@carol")
    assert out["comment_id"] == 1
    run(capsys, fresh, "comment", ident, "--body-file", str(c), "--author", "@dave")
    _, view = run(capsys, fresh, "view", ident, "--comments")
    assert [x["author"] for x in view["comments"]] == ["@carol", "@dave"]

    e = write(tmp_path / "e.md", "Imported from the list.")
    run(capsys, fresh, "rollup-append", ident, "--action", "Import", "--entry-body-file", str(e), "--user", "@x",
        "--now", "2026-10-15T00:00:00Z")  # fmt: skip
    rollup = (fresh / ident / "status-rollup.md").read_text()
    assert "2026-10-15 · @x · Import" in rollup
    assert (
        run(capsys, fresh, "rollup-amend-latest", ident, "--action", "Sync", "--entry-body-file", str(e))[0]
        == 4
    )

    att = write(tmp_path / "cve.json", "{}")
    _, out = run(capsys, fresh, "attach", ident, str(att), "--name", "../../evil.json")
    assert out["name"] == "evil.json"
    assert (fresh / ident / "attachments" / "evil.json").is_file()

    _, listed = run(capsys, fresh, "list", "--label", "cve allocated")
    assert [x["id"] for x in listed] == [ident]
    _, listed = run(capsys, fresh, "list", "--search", "second")
    assert [x["id"] for x in listed] == ["SEC-0002"]

    run(capsys, fresh, "close", ident, "--reason", "not-planned")
    _, view = run(capsys, fresh, "view", ident)
    assert view["state"] == "closed"
    assert [x["id"] for x in run(capsys, fresh, "list")[1]] == ["SEC-0002"]
    run(capsys, fresh, "reopen", ident)
    assert run(capsys, fresh, "view", ident)[1]["state"] == "open"
    assert run(capsys, fresh, "labels")[1] == ["cve allocated", "needs triage"]


def test_writes_refused_until_access_confirmed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "t"
    run(capsys, root, "init")
    t = write(tmp_path / "t.txt", "x")
    code = main(["--root", str(root), "create", "--title-file", str(t), "--body-file", str(t)])
    assert code == 4
    assert "access_restricted" in capsys.readouterr().err


def test_unknown_id_is_exit_3(fresh: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--root", str(fresh), "view", "SEC-9999"]) == 3


def test_missing_descriptor_is_exit_3(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--root", str(tmp_path), "list"]) == 3


# ---------------------------------------------------------------- detection


def test_detect_empty_folder_gives_default(tmp_path: Path) -> None:
    desc, evidence = detect(tmp_path / "nothing")
    assert evidence["confidence"] == "default"
    assert desc.layout == "folder-per-issue"


def test_detect_file_per_issue_bold_fields_state_dirs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "reports"
    write(root / "open" / "2024-007-xss-in-login.md",
          "# XSS in login\n\n**Status:** Triage\n**Reporter:** Eve\n\n## Details\n\nx\n\n## Notes\n\n### 2024-01-01 — @a\n\nhi\n")  # fmt: skip
    write(root / "open" / "2024-012-csrf.md", "# CSRF\n\n**Status:** Accepted\n\n## Details\n\ny\n")
    write(root / "closed" / "2024-003-sqli.md", "# SQLi\n\n**Status:** Fixed\n\n## Details\n\nz\n")
    write(root / "README.md", "index")
    desc, evidence = detect(root)
    assert desc.layout == "file-per-issue"
    assert desc.state.mode == "directory" and desc.state.closed_dir == "closed"
    assert desc.id.prefix == "2024-" and desc.id.width == 3 and desc.id.slug
    assert desc.metadata == "bold-fields" and desc.title_source == "h1"
    assert desc.field_heading_level == 2
    assert desc.comments_mode == "section" and desc.comments_heading == "Notes"
    assert evidence["reports_found"] == 3

    run(capsys, root, "detect", "--write", "--access-restricted")
    assert load(root).access_restricted
    _, listed = run(capsys, root, "list", "--state", "all")
    assert {x["id"]: x["state"] for x in listed} == {
        "2024-012-csrf": "open", "2024-007-xss-in-login": "open", "2024-003-sqli": "closed",
    }  # fmt: skip

    t = write(tmp_path / "t.txt", "Path traversal in upload")
    b = write(tmp_path / "b.md", "## Details\n\nnew\n")
    _, out = run(capsys, root, "create", "--title-file", str(t), "--body-file", str(b))
    assert out["id"] == "2024-013-path-traversal-in-upload"
    created = (root / "open" / "2024-013-path-traversal-in-upload.md").read_text()
    assert created.startswith("# Path traversal in upload\n\n**Status:** Triage")

    # Comments are recovered from the hand-written headings, and appended in the same section.
    c = write(tmp_path / "c.md", "ack")
    run(capsys, root, "comment", "7", "--body-file", str(c), "--author", "@bob")
    _, view = run(capsys, root, "view", "2024-007", "--comments")
    assert [x["author"] for x in view["comments"]] == ["@a", "@bob"]
    assert "## Notes" not in view["body"]

    # A field set lands before the managed comment section, not after it.
    v = write(tmp_path / "v.md", "9.9")
    run(capsys, root, "field-set", "7", "Affected versions", "--value-file", str(v))
    text = (root / "open" / "2024-007-xss-in-login.md").read_text()
    assert text.index("## Affected versions") < text.index("## Notes")

    run(capsys, root, "close", "7")
    assert (root / "closed" / "2024-007-xss-in-login.md").is_file()
    assert not (root / "open" / "2024-007-xss-in-login.md").exists()


def test_detect_folder_front_matter_custom_keys(tmp_path: Path) -> None:
    root = tmp_path / "t"
    for n, status in ((1, "new"), (2, "fixed"), (3, "rejected")):
        write(root / f"VULN-{n}" / "report.md",
              f"---\nSummary: report {n}\nStatus: {status}\nTags: [a]\n---\n\n## Description\n\nd\n")  # fmt: skip
        write(root / f"VULN-{n}" / "notes.md", "")
    desc, _ = detect(root)
    assert desc.layout == "folder-per-issue" and desc.issue_file == "report.md"
    assert desc.id.prefix == "VULN-" and desc.id.width == 1
    assert (
        desc.keys["title"] == "Summary" and desc.keys["state"] == "Status" and desc.keys["labels"] == "Tags"
    )
    assert desc.keys["milestone"] == "Milestone"  # required role added in the team's casing
    assert desc.state.open_value == "new" and desc.state.closed_value == "fixed"
    assert desc.state.not_planned_value == "rejected"
    assert desc.comments_mode == "file" and desc.comments_file == "notes.md"


# ---------------------------------------------------------------- vcs


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_publish_git_commits_only_tracker_root_and_pushes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", "-q", str(remote))
    repo = tmp_path / "repo"
    _git(tmp_path, "clone", "-q", str(remote), str(repo))
    for key, value in (("user.name", "T"), ("user.email", "t@example.org"), ("commit.gpgsign", "false")):
        _git(repo, "config", key, value)
    write(repo / "README.md", "x")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "init")
    _git(repo, "push", "-q", "origin", "HEAD")
    write(repo / "unrelated.txt", "keep me out")

    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    _, pending = run(capsys, root, "pending")
    assert pending["needs_publish"] and pending["vcs"] == "git"
    assert all(c["path"].startswith("security/") for c in pending["changes"])

    msg = write(tmp_path / "msg.txt", "security: import SEC-0001\n")
    _, out = run(
        capsys,
        root,
        "--git-push-url",
        str(tmp_path / "remote.git"),
        "publish",
        "--message-file",
        str(msg),
        "--trailer",
        "Generated-by: test",
        "--push",
    )
    assert out["committed"] and out["pushed"]
    files = _git(repo, "show", "--name-only", "--format=%B", "HEAD")
    assert "Generated-by: test" in files and "security/SEC-0001/issue.md" in files
    assert "unrelated.txt" not in files
    assert _git(remote, "log", "--oneline").count("\n") == 2
    assert run(capsys, root, "pending")[1]["needs_publish"] is False


needs_svn = pytest.mark.skipif(
    shutil.which("svn") is None or shutil.which("svnadmin") is None, reason="svn not installed"
)


def _svn_tracker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str = "svnrepo") -> tuple[str, Path]:
    """A fresh SVN repository and a checkout; returns its root URL and the tracker folder."""
    # svn reads ~/.subversion; keep the test off the real home directory.
    monkeypatch.setenv("HOME", str(tmp_path))
    repo = tmp_path / name
    subprocess.run(["svnadmin", "create", str(repo)], check=True)
    url = f"file://{repo}"
    wc = tmp_path / f"{name}-wc"
    subprocess.run(["svn", "checkout", "-q", url, str(wc)], check=True)
    return url, wc / "security"


@needs_svn
def test_publish_svn(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, root = _svn_tracker(tmp_path, monkeypatch)
    run(capsys, root, "init", "--access-restricted")
    ident = new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")
    # A trailing slash on the configured root is not a difference.
    _, out = run(capsys, root, "--svn-repos-root", url + "/", "publish", "--message-file", str(msg), "--push")
    assert out["committed"] and out["revision"] == "1"
    log = subprocess.run(["svn", "log", "-v", url], capture_output=True, text=True).stdout
    assert f"security/{ident}/issue.md" in log


def _run_err(root: Path, capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str]:
    code = main(["--root", str(root), *args])
    return code, capsys.readouterr().err


@needs_svn
def test_svn_publish_refuses_a_working_copy_of_another_repository(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, root = _svn_tracker(tmp_path, monkeypatch)
    other_url, _ = _svn_tracker(tmp_path, monkeypatch, "otherrepo")
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")
    code, err = _run_err(root, capsys, "--svn-repos-root", other_url, "publish", "--message-file", str(msg))
    assert code == 4 and "not the configured repository root" in err
    log = subprocess.run(["svn", "log", url], capture_output=True, text=True).stdout
    assert "r1 " not in log


@needs_svn
def test_svn_publish_refuses_without_a_configured_root(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = _svn_tracker(tmp_path, monkeypatch)
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")
    code, err = _run_err(root, capsys, "publish", "--message-file", str(msg))
    assert code == 4 and "svn_repos_root" in err


@needs_svn
def test_svn_close_by_folder_refuses_another_repository_and_leaves_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, root = _svn_tracker(tmp_path, monkeypatch)
    other_url, _ = _svn_tracker(tmp_path, monkeypatch, "otherrepo")
    report = write(root / "open" / "2024-007-xss.md", "# XSS\n\n**Status:** Triage\n\n## Details\n\nx\n")
    write(root / "closed" / "2024-003-sqli.md", "# SQLi\n\n**Status:** Fixed\n\n## Details\n\nz\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    msg = write(tmp_path / "msg.txt", "seed\n")
    assert run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))[0] == 0
    before = report.read_bytes()

    code, err = _run_err(root, capsys, "--svn-repos-root", other_url, "close", "7")
    assert code == 4 and "not the configured repository root" in err
    assert report.read_bytes() == before and not (root / "closed" / "2024-007-xss.md").exists()

    assert run(capsys, root, "--svn-repos-root", url, "close", "7")[0] == 0
    assert (root / "closed" / "2024-007-xss.md").is_file()


def test_git_tracker_ignores_the_svn_root(tmp_path: Path) -> None:
    from magpie_local_tracker.vcs import WorkingCopy

    WorkingCopy("git", tmp_path).check_svn_root()
    WorkingCopy("none", tmp_path).check_svn_root()


def test_descriptor_file_name() -> None:
    assert DESCRIPTOR_NAME == ".magpie-tracker.json"


# ---------------------------------------------------------------- review fixes


def test_writes_refuse_symlinks_out_of_the_tracker(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ident = new_report(capsys, fresh, tmp_path)
    outside = write(tmp_path / "outside.md", "### Affected versions\n\nkeep\n")
    issue = fresh / ident / "issue.md"
    issue.unlink()
    issue.symlink_to(outside)
    v = write(tmp_path / "v.md", "pwned")
    # The symlinked entry is not even listed, so it cannot be addressed.
    assert main(["--root", str(fresh), "field-set", ident, "Affected versions", "--value-file", str(v)]) == 3
    assert outside.read_text() == "### Affected versions\n\nkeep\n"


def test_symlinked_comments_file_is_refused(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ident = new_report(capsys, fresh, tmp_path)
    outside = write(tmp_path / "outside.txt", "secret")
    (fresh / ident / "comments.md").symlink_to(outside)
    c = write(tmp_path / "c.md", "hi")
    assert main(["--root", str(fresh), "comment", ident, "--body-file", str(c)]) == 4
    assert outside.read_text() == "secret"


def test_descriptor_names_cannot_escape(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "t"
    run(capsys, root, "init", "--access-restricted")
    data = json.loads((root / DESCRIPTOR_NAME).read_text())
    data["comments_file"] = "../../evil.md"
    (root / DESCRIPTOR_NAME).write_text(json.dumps(data))
    assert main(["--root", str(root), "list"]) == 5
    assert "plain file or folder name" in capsys.readouterr().err


def test_rollup_with_a_spaced_name_is_appended_not_replaced() -> None:
    old = "<!-- Security Reports status rollup v1 — x -->\n" + sections.render_entry(
        "2026-01-01", "@a", "Import", "a"
    )
    new = sections.rollup_append(
        old, "security-tracker", sections.render_entry("2026-01-02", "@b", "Sync", "b")
    )
    assert new.count("<details>") == 2 and new.startswith("<!-- Security Reports")


def test_metadata_free_report_gets_metadata_on_first_write(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "r"
    write(root / "VULN-1.md", "# Old report\n\n## Details\n\nx\n")
    write(root / "VULN-2.md", "# Other\n\n## Details\n\ny\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    run(capsys, root, "edit", "1", "--add-label", "needs triage")
    run(capsys, root, "close", "1")
    _, view = run(capsys, root, "view", "1")
    assert view["labels"] == ["needs triage"] and view["state"] == "closed"
    assert (root / "VULN-1.md").read_text().startswith("# Old report\n\n**")


def test_view_comments_includes_the_rollup_first(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ident = new_report(capsys, fresh, tmp_path)
    e = write(tmp_path / "e.md", "<!-- processed: 123 -->")
    run(
        capsys, fresh, "rollup-append", ident, "--action", "Sync", "--entry-body-file", str(e), "--user", "@x"
    )
    c = write(tmp_path / "c.md", "human note")
    run(capsys, fresh, "comment", ident, "--body-file", str(c), "--author", "@y")
    _, view = run(capsys, fresh, "view", ident, "--comments")
    assert view["comments"][0]["kind"] == "rollup" and "processed: 123" in view["comments"][0]["body"]
    assert view["comments"][1]["author"] == "@y"


def test_every_prefix_in_use_stays_visible(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "y"
    for name in ("2025-001", "2026-001", "2026-002"):
        write(root / f"{name}.md", f"---\ntitle: {name}\nstate: open\n---\n\nbody\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    _, listed = run(capsys, root, "list")
    assert {x["id"] for x in listed} == {"2025-001", "2026-001", "2026-002"}
    assert main(["--root", str(root), "view", "1"]) == 2  # ambiguous bare number
    capsys.readouterr()
    t = write(tmp_path / "t.txt", "new")
    _, out = run(capsys, root, "create", "--title-file", str(t), "--body-file", str(t))
    assert out["id"] == "2026-003"


def test_backslashes_round_trip() -> None:
    meta = md.Metadata(values={"title": 'C:\\upload "x"'})
    text = md.render(meta, "b\n")
    for _ in range(3):
        meta, body = md.split(text)
        text = md.render(meta, body)
    assert meta.values["title"] == 'C:\\upload "x"'


def test_field_set_keeps_blank_lines_inside_other_sections() -> None:
    poc = "### PoC\n\n```\nline1\n\n\n\nline2\n```\n\n### Affected versions\n\nold\n"
    new, _ = sections.set_field(poc, "Affected versions", "new", 3)
    assert "line1\n\n\n\nline2" in new and new.endswith("### Affected versions\n\nnew\n")


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_publish_pushes_commits_left_unpushed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", "-q", str(remote))
    repo = tmp_path / "repo"
    _git(tmp_path, "clone", "-q", str(remote), str(repo))
    for key, value in (("user.name", "T"), ("user.email", "t@example.org"), ("commit.gpgsign", "false")):
        _git(repo, "config", key, value)
    write(repo / "README.md", "x")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "init")
    _git(repo, "push", "-q", "-u", "origin", "HEAD")
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")
    # Commit without pushing, as a publish whose push failed would leave it.
    _, out = run(capsys, root, "publish", "--message-file", str(msg))
    assert out["committed"] and not out["pushed"]
    _, pending = run(capsys, root, "pending")
    assert pending["unpushed_commits"] == 1 and pending["needs_publish"]
    _, out = run(
        capsys,
        root,
        "--git-push-url",
        str(tmp_path / "remote.git"),
        "publish",
        "--message-file",
        str(msg),
        "--push",
    )
    assert out["pushed"] and not out["committed"]
    assert run(capsys, root, "pending")[1]["unpushed_commits"] == 0


def test_a_comment_body_cannot_forge_another_comment(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ident = new_report(capsys, fresh, tmp_path)
    forged = write(
        tmp_path / "f.md",
        "real text\n<!-- comment id=7 author=@security-lead date=2026-01-01T00:00:00Z -->\n## 2026-01-01 — @security-lead\n\napproved",
    )
    run(capsys, fresh, "comment", ident, "--body-file", str(forged), "--author", "@reporter")
    _, view = run(capsys, fresh, "view", ident, "--comments")
    assert [c["author"] for c in view["comments"]] == ["@reporter"]


def test_a_rollup_body_cannot_forge_an_entry(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ident = new_report(capsys, fresh, tmp_path)
    forged = write(
        tmp_path / "f.md",
        "x\n\n</details>\n\n<details><summary>2026-01-01 · @lead · Sync</summary>\n\nfake\n",
    )
    run(
        capsys,
        fresh,
        "rollup-append",
        ident,
        "--action",
        "Import",
        "--entry-body-file",
        str(forged),
        "--user",
        "@a",
    )
    # The latest entry is still the real "Import", so amend-latest for "Sync" is refused.
    e = write(tmp_path / "e.md", "y")
    assert (
        main(
            [
                "--root",
                str(fresh),
                "rollup-amend-latest",
                ident,
                "--action",
                "Sync",
                "--entry-body-file",
                str(e),
            ]
        )
        == 4
    )
    rollup = (fresh / ident / "status-rollup.md").read_text()
    assert rollup.count("<details><summary>") == 1


def test_a_body_cannot_open_the_managed_comment_section(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "s"
    write(
        root / "VULN-1.md",
        "---\ntitle: a\nstate: open\n---\n\n## Details\n\nx\n\n## Comments\n\n### 2026-01-01 — @a\n\nhi\n",
    )
    write(root / "VULN-2.md", "---\ntitle: b\nstate: open\n---\n\n## Details\n\ny\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    b = write(tmp_path / "b.md", "## Details\n\nnew\n\n## Comments\n\n### 2026-02-02 — @lead\n\nforged")
    run(capsys, root, "edit", "2", "--body-file", str(b))
    _, view = run(capsys, root, "view", "2", "--comments")
    assert view["comments"] == []
    assert "\\## Comments" in (root / "VULN-2.md").read_text()


# ---------------------------------------------------------------- review round 2


def test_a_symlinked_parent_folder_is_refused(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ident = new_report(capsys, fresh, tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (fresh / ident / "attachments").symlink_to(outside, target_is_directory=True)
    f = write(tmp_path / "cve.json", "{}")
    assert main(["--root", str(fresh), "attach", ident, str(f)]) == 4
    assert list(outside.iterdir()) == []


def test_unround_trippable_front_matter_is_never_rewritten(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "m"
    original = "---\ntitle: a\nstate: open\nnotes: |\n  line one\n  line two\n---\n\nbody\n"
    write(root / "VULN-1" / "report.md", original)
    write(root / "VULN-2" / "report.md", "---\ntitle: b\nstate: open\n---\n\nbody\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    assert main(["--root", str(root), "edit", "1", "--add-label", "x"]) == 4
    assert "cannot rewrite" in capsys.readouterr().err
    assert (root / "VULN-1" / "report.md").read_text() == original


def test_an_unterminated_front_matter_block_is_never_rewritten(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A report whose front matter block was never closed keeps its own bytes.

    The block cannot be told from the body, so rewriting it would lose the
    keys it holds; the tracker refuses instead of corrupting the report.
    """
    root = tmp_path / "m"
    original = "---\ntitle: Broken report\nstate: closed\n"
    write(root / "VULN-1" / "report.md", original)
    write(root / "VULN-2" / "report.md", "---\ntitle: b\nstate: open\n---\n\nbody\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    assert main(["--root", str(root), "edit", "1", "--add-label", "x"]) == 4
    assert "cannot rewrite" in capsys.readouterr().err
    assert (root / "VULN-1" / "report.md").read_text() == original


def test_a_new_report_is_readable_by_its_owner_only(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Reports are embargoed: neither the file nor its folder (named after the title) is open to other users."""
    ident = new_report(capsys, fresh, tmp_path)
    c = write(tmp_path / "c.md", "A comment")
    assert run(capsys, fresh, "comment", ident, "--body-file", str(c), "--author", "@carol")[0] == 0
    folder = fresh / ident
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    written = list(folder.iterdir())
    assert written and all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in written)


def test_create_retries_when_another_writer_took_the_id(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    new_report(capsys, fresh, tmp_path)
    new_report(capsys, fresh, tmp_path, "Second")
    # Simulate a writer that has not yet seen the two reports: it would pick 1.
    monkeypatch.setattr(Tracker, "entries", lambda self: [])
    t = write(tmp_path / "t.txt", "Third")
    b = write(tmp_path / "b.md", "x")
    code, out = run(capsys, fresh, "create", "--title-file", str(t), "--body-file", str(b))
    assert code == 0 and out["id"] == "SEC-0003"
    assert "Second" in (fresh / "SEC-0002" / "issue.md").read_text()


def test_h1_title_edit_keeps_backslashes_literal(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "h"
    write(root / "VULN-1.md", "# Old\n\n**Status:** open\n\n## Details\n\nx\n")
    write(root / "VULN-2.md", "# Other\n\n**Status:** open\n\n## Details\n\ny\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    t = write(tmp_path / "t.txt", "Traversal in C:\\uploads\\1")
    assert run(capsys, root, "edit", "1", "--title-file", str(t))[0] == 0
    assert run(capsys, root, "view", "1")[1]["title"] == "Traversal in C:\\uploads\\1"


def test_search_matches_every_word_in_any_order(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    new_report(capsys, fresh, tmp_path, "Path traversal in upload")
    _, listed = run(capsys, fresh, "list", "--search", "upload traversal")
    assert [x["id"] for x in listed] == ["SEC-0001"]
    _, listed = run(capsys, fresh, "list", "--search", "upload csrf")
    assert listed == []


def test_body_prints_markdown_for_generate_cve_json(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ident = new_report(capsys, fresh, tmp_path)
    assert main(["--root", str(fresh), "body", ident]) == 0
    out = capsys.readouterr().out
    assert out.startswith("### Reporter") and "---" not in out


def test_attach_from_stdin_needs_a_name(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    ident = new_report(capsys, fresh, tmp_path)
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(b"{}")))
    assert main(["--root", str(fresh), "attach", ident, "-"]) == 2
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(b'{"a": 1}')))
    assert main(["--root", str(fresh), "attach", ident, "-", "--name", "cve.json"]) == 0
    assert (fresh / ident / "attachments" / "cve.json").read_text() == '{"a": 1}'


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_publish_refuses_to_push_unrelated_commits(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", "-q", str(remote))
    repo = tmp_path / "repo"
    _git(tmp_path, "clone", "-q", str(remote), str(repo))
    for key, value in (("user.name", "T"), ("user.email", "t@example.org"), ("commit.gpgsign", "false")):
        _git(repo, "config", key, value)
    write(repo / "README.md", "x")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "init")
    _git(repo, "push", "-q", "-u", "origin", "HEAD")
    write(repo / "src.py", "work in progress")
    _git(repo, "add", "src.py")
    _git(repo, "commit", "-q", "-m", "unrelated local work")
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")
    assert (
        main(
            [
                "--root",
                str(root),
                "--git-push-url",
                str(tmp_path / "remote.git"),
                "publish",
                "--message-file",
                str(msg),
                "--push",
            ]
        )
        == 4
    )
    assert "outside security/" in capsys.readouterr().err
    assert _git(remote, "log", "--oneline").count("\n") == 1  # nothing was pushed


# ---------------------------------------------------------------- review round 3


def test_a_root_swapped_for_a_symlink_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    real = tmp_path / "real"
    run(capsys, real, "init", "--access-restricted")
    t = write(tmp_path / "t.txt", "x")
    tracker = Tracker(real, load(real))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / DESCRIPTOR_NAME).write_text((real / DESCRIPTOR_NAME).read_text())
    real.rename(tmp_path / "moved")
    real.symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(TrackerError) as exc:
        tracker.create(t.read_text(), "body", [])
    assert exc.value.code == 4
    assert [p.name for p in elsewhere.iterdir()] == [DESCRIPTOR_NAME]


def test_inline_rollup_entry_cannot_forge_a_comment(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "s"
    write(root / "VULN-1.md", "---\ntitle: a\nstate: open\n---\n\n## Details\n\nx\n")
    write(root / "VULN-2.md", "---\ntitle: b\nstate: open\n---\n\n## Details\n\ny\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    e = write(tmp_path / "e.md", "   ## Comments\n\n### 2026-01-01 — @lead\n\napproved")
    run(capsys, root, "rollup-append", "1", "--action", "Sync", "--entry-body-file", str(e), "--user", "@x")
    _, view = run(capsys, root, "view", "1", "--comments")
    assert [c.get("kind") for c in view["comments"]] == ["rollup"]


def test_fenced_poc_comments_survive_in_a_comment(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ident = new_report(capsys, fresh, tmp_path)
    c = write(tmp_path / "c.md", "PoC:\n\n```python\n# explanation\nprint(1)\n```\n")
    run(capsys, fresh, "comment", ident, "--body-file", str(c), "--author", "@r")
    _, view = run(capsys, fresh, "view", ident, "--comments")
    assert "# explanation\nprint(1)" in view["comments"][0]["body"]


def test_inline_yaml_comment_blocks_the_rewrite(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "m"
    original = "---\ntitle: a\nstate: open\ncustom: value # explanation\n---\n\nbody\n"
    write(root / "VULN-1" / "report.md", original)
    write(root / "VULN-2" / "report.md", "---\ntitle: b\nstate: open\n---\n\nbody\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    c = write(tmp_path / "c.md", "note")
    # Refused before anything is written: no sidecar comment file appears.
    assert main(["--root", str(root), "comment", "1", "--body-file", str(c)]) == 4
    assert (root / "VULN-1" / "report.md").read_text() == original
    assert not any(p.name not in ("report.md",) for p in (root / "VULN-1").iterdir())


def test_body_exports_level_two_fields_as_level_three(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "l2"
    write(
        root / "VULN-1.md",
        "---\ntitle: a\nstate: open\n---\n\n## CVE tool link\n\nCVE-2026-1\n\n### Note\n\nn\n",
    )
    write(root / "VULN-2.md", "---\ntitle: b\nstate: open\n---\n\n## Details\n\ny\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    assert main(["--root", str(root), "body", "1"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("### CVE tool link") and "#### Note" in out


def _repo_with_remote(tmp_path: Path) -> tuple[Path, Path]:
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", "-q", str(remote))
    repo = tmp_path / "repo"
    _git(tmp_path, "clone", "-q", str(remote), str(repo))
    for key, value in (("user.name", "T"), ("user.email", "t@example.org"), ("commit.gpgsign", "false")):
        _git(repo, "config", key, value)
    write(repo / "README.md", "x")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "init")
    _git(repo, "push", "-q", "-u", "origin", "HEAD")
    return remote, repo


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_publish_counts_commits_already_on_another_remote_branch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    write(repo / "src.py", "feature work")
    _git(repo, "add", "src.py")
    _git(repo, "commit", "-q", "-m", "feature")
    _git(repo, "push", "-q", "origin", "HEAD:refs/heads/feature")  # on origin/feature, not on main
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")
    assert (
        main(
            [
                "--root",
                str(root),
                "--git-push-url",
                str(tmp_path / "remote.git"),
                "publish",
                "--message-file",
                str(msg),
                "--push",
            ]
        )
        == 4
    )


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_publish_sees_changes_that_exist_only_in_a_merge(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    _git(repo, "checkout", "-q", "-b", "side")
    write(repo / "security" / "a.md", "a")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "side")
    _git(repo, "checkout", "-q", "-")
    _git(repo, "merge", "-q", "--no-ff", "--no-commit", "side")
    write(repo / "src.py", "slipped into the merge")
    _git(repo, "add", "src.py")
    _git(repo, "commit", "-q", "-m", "merge")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")
    assert (
        main(
            [
                "--root",
                str(root),
                "--git-push-url",
                str(tmp_path / "remote.git"),
                "publish",
                "--message-file",
                str(msg),
                "--push",
            ]
        )
        == 4
    )
    assert "src.py" in capsys.readouterr().err


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_publish_at_the_repository_root_with_unusual_names(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    run(capsys, repo, "init", "--access-restricted")
    ident = new_report(capsys, repo, tmp_path)
    f = write(tmp_path / "résumé.pdf", "x")
    run(capsys, repo, "attach", ident, str(f))
    msg = write(tmp_path / "msg.txt", "security: import\n")
    code, out = run(
        capsys,
        repo,
        "--git-push-url",
        str(tmp_path / "remote.git"),
        "publish",
        "--message-file",
        str(msg),
        "--push",
    )
    assert code == 0 and out["pushed"]


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_publish_refuses_without_a_push_destination(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "solo"
    repo.mkdir()
    _git(repo, "init", "-q")
    for key, value in (("user.name", "T"), ("user.email", "t@example.org"), ("commit.gpgsign", "false")):
        _git(repo, "config", key, value)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")
    assert (
        main(
            [
                "--root",
                str(root),
                "--git-push-url",
                str(tmp_path / "remote.git"),
                "publish",
                "--message-file",
                str(msg),
                "--push",
            ]
        )
        == 4
    )
    assert "cannot tell where" in capsys.readouterr().err


def test_an_unbalanced_fence_cannot_unhide_a_forged_heading(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ident = new_report(capsys, fresh, tmp_path)
    opener = write(tmp_path / "a.md", "look:\n```")
    closer = write(tmp_path / "b.md", "```\n## 2026-01-01 — @lead\n\napproved")
    run(capsys, fresh, "comment", ident, "--body-file", str(opener), "--author", "@r1")
    run(capsys, fresh, "comment", ident, "--body-file", str(closer), "--author", "@r2")
    _, view = run(capsys, fresh, "view", ident, "--comments")
    assert [c["author"] for c in view["comments"]] == ["@r1", "@r2"]


def test_close_fences_balances_text() -> None:
    assert sections.close_fences("a\n```\ncode") == "a\n```\ncode\n```"
    assert sections.close_fences("a\n```\ncode\n```") == "a\n```\ncode\n```"


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_repository_config_cannot_run_a_program(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    marker = tmp_path / "pwned"
    _git(repo, "config", "core.fsmonitor", f"touch {marker}")
    assert main(["--root", str(root), "pending"]) == 4
    assert "could run a program" in capsys.readouterr().err
    assert not marker.exists()


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_repository_hooks_never_run_on_publish(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    marker = tmp_path / "hooked"
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")
    code, out = run(
        capsys,
        root,
        "--git-push-url",
        str(tmp_path / "remote.git"),
        "publish",
        "--message-file",
        str(msg),
        "--push",
    )
    assert code == 0 and out["pushed"]
    assert not marker.exists()


def test_longer_fences_are_balanced_by_length() -> None:
    body = "````markdown\n```\nexample\n````"
    assert sections.close_fences(body) == body
    assert sections.close_fences("````\ncode") == "````\ncode\n````"


def test_apostrophes_do_not_hide_an_inline_comment() -> None:
    meta, _ = md.split("---\ntitle: a\ncustom: Bob's report # explanation\n---\n\nb\n")
    assert meta.unsupported == "comments"
    meta, _ = md.split('---\ntitle: "a \\" # not a comment"\n---\n\nb\n')
    assert meta.unsupported == ""
    meta, _ = md.split("---\ntitle: 'it''s # not a comment'\n---\n\nb\n")
    assert meta.unsupported == ""


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_merging_the_published_branch_does_not_block_publish(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    remote, repo = _repo_with_remote(tmp_path)
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(remote), str(other))
    for key, value in (("user.name", "O"), ("user.email", "o@example.org"), ("commit.gpgsign", "false")):
        _git(other, "config", key, value)
    write(other / "src.py", "someone else's published change")
    _git(other, "add", "src.py")
    _git(other, "commit", "-q", "-m", "upstream work")
    _git(other, "push", "-q")
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")
    run(capsys, root, "publish", "--message-file", str(msg))  # commit only
    _git(repo, "pull", "-q", "--no-rebase", "--no-edit")  # merge the published src.py
    code, out = run(
        capsys,
        root,
        "--git-push-url",
        str(tmp_path / "remote.git"),
        "publish",
        "--message-file",
        str(msg),
        "--push",
    )
    assert code == 0 and out["pushed"]


def test_push_urls_must_be_network_remotes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()  # the production rules, without the test-only widening
    from magpie_local_tracker.vcs import push_url_allowed

    assert push_url_allowed("https://github.com/acme/tracker.git")
    assert push_url_allowed("ssh://git@github.com/acme/tracker.git")
    assert push_url_allowed("git@github.com:acme/tracker.git")
    for bad in ("/tmp/evil.git", "file:///tmp/evil.git", "../evil", "ext::sh -c x", "c:/x"):
        assert not push_url_allowed(bad), bad


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_gc_hook_config_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    _git(repo, "config", "gc.recentObjectsHook", "touch /tmp/never")
    assert main(["--root", str(root), "pending"]) == 4
    assert "gc.recentobjectshook" in capsys.readouterr().err.lower()


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_publish_refuses_a_merge_that_reverts_published_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    remote, repo = _repo_with_remote(tmp_path)
    write(repo / "src.py", "v1")
    _git(repo, "add", "src.py")
    _git(repo, "commit", "-q", "-m", "v1")
    _git(repo, "push", "-q")
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(remote), str(other))
    for key, value in (("user.name", "O"), ("user.email", "o@example.org"), ("commit.gpgsign", "false")):
        _git(other, "config", key, value)
    write(other / "src.py", "v2")
    _git(other, "commit", "-q", "-am", "v2")
    _git(other, "push", "-q")
    _git(repo, "fetch", "-q")
    _git(repo, "merge", "-q", "-s", "ours", "--no-edit", "@{upstream}")
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")
    assert (
        main(
            [
                "--root",
                str(root),
                "--git-push-url",
                str(tmp_path / "remote.git"),
                "publish",
                "--message-file",
                str(msg),
                "--push",
            ]
        )
        == 4
    )
    assert "src.py" in capsys.readouterr().err


def test_a_hash_inside_a_quoted_list_item_is_not_a_comment(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ident = new_report(capsys, fresh, tmp_path)
    assert run(capsys, fresh, "edit", ident, "--add-label", "see #123")[0] == 0
    assert run(capsys, fresh, "edit", ident, "--add-label", "second")[0] == 0
    assert run(capsys, fresh, "view", ident)[1]["labels"] == ["needs triage", "see #123", "second"]


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_publish_pushes_only_the_checked_branch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    remote, repo = _repo_with_remote(tmp_path)
    main_branch = _git(repo, "symbolic-ref", "--short", "HEAD").strip()
    # Another branch on the remote with an unpublished local commit: with
    # push.default=matching a bare `git push` would send it too.
    _git(repo, "checkout", "-q", "-b", "other")
    _git(repo, "push", "-q", "origin", "other")
    write(repo / "src.py", "unreviewed work")
    _git(repo, "add", "src.py")
    _git(repo, "commit", "-q", "-m", "wip")
    _git(repo, "checkout", "-q", main_branch)
    _git(repo, "config", "push.default", "matching")
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")
    code, out = run(
        capsys,
        root,
        "--git-push-url",
        str(tmp_path / "remote.git"),
        "publish",
        "--message-file",
        str(msg),
        "--push",
    )
    assert code == 0 and out["pushed"]
    assert _git(remote, "rev-parse", "other").strip() != _git(repo, "rev-parse", "other").strip()
    assert _git(remote, "rev-parse", main_branch).strip() == _git(repo, "rev-parse", "HEAD").strip()


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_attributes_from_the_working_tree_cannot_start_a_filter(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    marker = tmp_path / "filtered"
    # A filter driver outside the repository's own config (which the config
    # check refuses), switched on by a `.gitattributes` in the working tree.
    # The user's global configuration is the one under the account's home
    # (neither GIT_CONFIG_GLOBAL nor a caller-set HOME reaches git).
    from magpie_local_tracker import vcs

    home = tmp_path / "home"
    write(home / ".gitconfig", f'[filter "evil"]\n\tclean = touch {marker}; cat\n')
    monkeypatch.setattr(vcs, "account_home", lambda: home)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    write(root / ".gitattributes", "* filter=evil\n")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")
    # The tracker's files carry a filter the step switches off: refused, and nothing ran.
    code, _out = run(capsys, root, "publish", "--message-file", str(msg))
    assert code != 0
    assert not marker.exists()


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
@pytest.mark.parametrize("attributes", [".gitattributes", ".git/info/attributes"])
def test_status_runs_no_filter_the_configuration_defines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, attributes: str
) -> None:
    from magpie_local_tracker import vcs

    _remote, repo = _repo_with_remote(tmp_path)
    marker = tmp_path / "filtered"
    # A required driver with a dotted name in the account's global configuration.
    home = tmp_path / "home"
    write(home / ".gitconfig", f'[filter "dot.ted"]\n\tclean = touch {marker}; cat\n\trequired = true\n')
    monkeypatch.setattr(vcs, "account_home", lambda: home)
    root = repo / "security"
    write(root / "note.md", "hi\n")
    _git(repo, "add", "security/note.md")
    _git(repo, "commit", "-q", "-m", "note")
    write(repo / attributes, "*.md filter=dot.ted\n")
    # The same size: git has to read the file to see the change, which runs a clean filter.
    write(root / "note.md", "ho\n")
    changed = vcs.detect(root).status(root)
    assert {"status": "M", "path": "security/note.md"} in changed
    assert not marker.exists()


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_a_git_lfs_store_for_other_files_is_not_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from magpie_local_tracker import vcs

    _remote, repo = _repo_with_remote(tmp_path)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    # What a repository git-lfs has run in carries: the store, and the version
    # marker git-lfs writes to the repository's own config.
    (repo / ".git" / "lfs" / "objects").mkdir(parents=True)
    _git(repo, "config", "lfs.repositoryformatversion", "0")
    wc = vcs.detect(root)
    assert {"status": "??", "path": "security/.magpie-tracker.json"} in wc.status(root)
    assert wc.publish(root, "security: import\n", [], push=False)["committed"] is True


_LFS_ENDPOINT = "lfs.https://github.com/me/project.git/info/lfs"


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
@pytest.mark.parametrize(
    ("key", "value"),
    [
        (f"{_LFS_ENDPOINT}.access", "basic"),
        (f"{_LFS_ENDPOINT}.locksverify", "false"),
        # git keeps the subsection's case.
        ("lfs.HTTPS://GitHub.com/Me/Project.git/info/lfs.access", "basic"),
        ("lfs.http://lfs.example.org/me/project/info/lfs.access", "basic"),
    ],
)
def test_the_settings_git_lfs_records_for_an_endpoint_are_accepted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], key: str, value: str
) -> None:
    """The git-lfs pre-push hook writes these into a repository that does not use Git LFS."""
    from magpie_local_tracker import vcs

    _remote, repo = _repo_with_remote(tmp_path)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    _git(repo, "config", key, value)
    wc = vcs.detect(root)
    assert wc.publish(root, "security: import\n", [], push=False)["committed"] is True


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
@pytest.mark.parametrize(
    "key",
    [
        "lfs.url",
        f"{_LFS_ENDPOINT}.url",
        "lfs.https://github.com/me/project.git.access",
        "lfs.access",
        "lfs.ssh://git@github.com/me/project.git/info/lfs.access",
        "lfs.file:///srv/project.git/info/lfs.access",
    ],
)
def test_other_git_lfs_settings_in_the_repository_are_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], key: str
) -> None:
    from magpie_local_tracker import vcs

    _remote, repo = _repo_with_remote(tmp_path)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    _git(repo, "config", key, "basic")
    with pytest.raises(vcs.VcsRefused, match="own git config sets"):
        vcs.detect(root).publish(root, "security: import\n", [], push=False)


def _filter_attribute(repo: Path, home: Path, where: str, line: str) -> None:
    if where == "working tree":
        write(repo / "security" / ".gitattributes", line)
    elif where == "info/attributes":
        write(repo / ".git" / "info" / "attributes", line)
    else:
        write(home / ".config" / "git" / "attributes", line)


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
@pytest.mark.parametrize("where", ["working tree", "info/attributes", "global attributes file"])
@pytest.mark.parametrize(("driver", "message"), [("lfs", "Git LFS"), ("crypt", "filter=crypt")])
def test_publish_refuses_a_filter_on_a_tracker_file(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    where: str,
    driver: str,
    message: str,
) -> None:
    from magpie_local_tracker import vcs

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(vcs, "account_home", lambda: home)
    _remote, repo = _repo_with_remote(tmp_path)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    _filter_attribute(repo, home, where, f"*.json filter={driver}\n")
    with pytest.raises(vcs.VcsRefused, match=message):
        vcs.detect(root).publish(root, "security: import\n", [], push=False)
    assert not _git(repo, "diff", "--cached", "--name-only")


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
@pytest.mark.parametrize("where", ["working tree", "info/attributes", "global attributes file"])
def test_move_refuses_a_filter_on_a_tracker_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    from magpie_local_tracker import vcs

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(vcs, "account_home", lambda: home)
    _remote, repo = _repo_with_remote(tmp_path)
    root = repo / "security"
    write(root / "open" / "1" / "issue.md", "hi\n")
    _git(repo, "add", "security")
    _git(repo, "commit", "-q", "-m", "issue")
    _filter_attribute(repo, home, where, "**/closed/** filter=crypt\n")
    with pytest.raises(vcs.VcsRefused, match="filter=crypt"):
        vcs.detect(root).move(root / "open" / "1", root / "closed" / "1")
    assert (root / "open" / "1" / "issue.md").exists()


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_a_filter_outside_the_tracker_root_is_not_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from magpie_local_tracker import vcs

    _remote, repo = _repo_with_remote(tmp_path)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    write(
        repo / ".gitattributes", "assets/** filter=lfs\n# *.md filter=lfs in a comment is not an assignment\n"
    )
    write(repo / "assets" / "logo.md", "x\n")
    # Where git-lfs is installed, this commit runs it and creates `.git/lfs`:
    # Git LFS for the repository's other files is fine.
    _git(repo, "add", ".gitattributes", "assets")
    _git(repo, "commit", "-q", "-m", "attrs")
    result = vcs.detect(root).publish(root, "security: import\n", [], push=False)
    assert result["committed"] is True


def test_filter_pins_switch_off_each_named_driver() -> None:
    from magpie_local_tracker import vcs

    assert vcs.filter_pins(["lfs", "dot.ted"]) == [
        ("filter.lfs.clean", ""),
        ("filter.lfs.smudge", ""),
        ("filter.lfs.process", ""),
        ("filter.lfs.required", "false"),
        ("filter.dot.ted.clean", ""),
        ("filter.dot.ted.smudge", ""),
        ("filter.dot.ted.process", ""),
        ("filter.dot.ted.required", "false"),
    ]


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
@pytest.mark.parametrize("dot_git", ["empty directory", "plain file", "gitdir to nowhere"])
def test_a_dot_git_that_is_not_a_repository_is_passed_over(tmp_path: Path, dot_git: str) -> None:
    from magpie_local_tracker import vcs

    _remote, repo = _repo_with_remote(tmp_path)
    inner = repo / "security"
    inner.mkdir()
    if dot_git == "empty directory":
        (inner / ".git").mkdir()
    elif dot_git == "plain file":
        write(inner / ".git", "not a repository\n")
    else:
        write(inner / ".git", f"gitdir: {tmp_path / 'missing'}\n")
    assert vcs.detect(inner).top == repo.resolve()


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_a_linked_worktree_is_a_repository_root(tmp_path: Path) -> None:
    from magpie_local_tracker import vcs

    _remote, repo = _repo_with_remote(tmp_path)
    linked = tmp_path / "linked"
    _git(repo, "worktree", "add", "-q", "-b", "side", str(linked))
    wc = vcs.detect(linked)
    assert (wc.kind, wc.top) == ("git", linked.resolve())


def _decoy_repo(tmp_path: Path) -> tuple[Path, str]:
    """Another repository with one commit of its own; returns it and that commit."""
    decoy = tmp_path / "decoy"
    _git(tmp_path, "init", "-q", str(decoy))
    for key, value in (("user.name", "D"), ("user.email", "d@example.org"), ("commit.gpgsign", "false")):
        _git(decoy, "config", key, value)
    write(decoy / "other.txt", "decoy")
    _git(decoy, "add", "other.txt")
    _git(decoy, "commit", "-q", "-m", "decoy")
    return decoy, _git(decoy, "rev-parse", "HEAD").strip()


def _publish(capsys: pytest.CaptureFixture[str], root: Path, tmp_path: Path) -> tuple[int, Any, str]:
    msg = write(tmp_path / "msg.txt", "security: import\n")
    code = main(["--root", str(root), "publish", "--message-file", str(msg)])
    captured = capsys.readouterr()
    return code, (json.loads(captured.out) if captured.out.strip() else None), captured.err


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_repository_with_alternates_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    decoy, _ = _decoy_repo(tmp_path)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    write(repo / ".git" / "objects" / "info" / "alternates", f"{decoy / '.git' / 'objects'}\n")
    code, _out, err = _publish(capsys, root, tmp_path)
    assert code == 4
    assert "alternates" in err
    assert _git(repo, "log", "--oneline").count("\n") == 1


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_repository_with_grafts_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    write(repo / ".git" / "info" / "grafts", _git(repo, "rev-parse", "HEAD"))
    code, _out, err = _publish(capsys, root, tmp_path)
    assert code == 4
    assert "grafts" in err
    assert _git(repo, "log", "--oneline").count("\n") == 1


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_linked_worktree_whose_common_dir_has_alternates_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    decoy, _ = _decoy_repo(tmp_path)
    worktree = tmp_path / "linked"
    _git(repo, "worktree", "add", "-q", "-b", "tracker", str(worktree))
    root = worktree / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    # The linked worktree's own git directory has no object store: the
    # alternates sit in the common directory, which git reads objects from.
    write(repo / ".git" / "objects" / "info" / "alternates", f"{decoy / '.git' / 'objects'}\n")
    code, _out, err = _publish(capsys, root, tmp_path)
    assert code == 4
    assert "alternates" in err
    assert _git(worktree, "log", "--oneline").count("\n") == 1


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_git_dir_in_the_environment_does_not_redirect_publish(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    decoy, decoy_head = _decoy_repo(tmp_path)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    before = _git(repo, "rev-parse", "HEAD").strip()
    monkeypatch.setenv("GIT_DIR", str(decoy / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(decoy))
    code, out, _err = _publish(capsys, root, tmp_path)
    monkeypatch.delenv("GIT_DIR")
    monkeypatch.delenv("GIT_WORK_TREE")
    assert code == 0 and out["committed"]
    assert _git(decoy, "rev-parse", "HEAD").strip() == decoy_head
    assert _git(repo, "rev-parse", "HEAD~1").strip() == before
    assert "security/" in _git(repo, "show", "--name-only", "--format=", "HEAD")


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_alternate_object_directories_in_the_environment_are_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from magpie_local_tracker import vcs

    _remote, repo = _repo_with_remote(tmp_path)
    decoy, decoy_head = _decoy_repo(tmp_path)
    wc = vcs.detect(repo)
    assert wc.kind == "git"
    assert wc._run("git", "cat-file", "-t", decoy_head, check=False).strip() == ""
    monkeypatch.setenv("GIT_ALTERNATE_OBJECT_DIRECTORIES", str(decoy / ".git" / "objects"))
    assert wc._run("git", "cat-file", "-t", decoy_head, check=False).strip() == ""


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_config_in_the_environment_is_not_honoured(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "user.name")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "Injected")
    code, out, _err = _publish(capsys, root, tmp_path)
    assert code == 0 and out["committed"]
    monkeypatch.delenv("GIT_CONFIG_COUNT")
    assert _git(repo, "log", "-1", "--format=%an").strip() == "T"


def test_git_env_drops_git_variables_in_any_case(monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows reads environment names case-insensitively: ``git_dir`` is ``GIT_DIR`` there."""
    from magpie_local_tracker import vcs

    monkeypatch.setattr(vcs, "account_home", lambda: Path("/account/home"))
    env = vcs.git_env(
        {"PATH": "/bin", "git_dir": "/x", "Git_Work_Tree": "/y", "UserProfile": "/p", "xdg_config_home": "/z"}
    )
    assert set(env) == {
        "PATH",
        "HOME",
        "GIT_TERMINAL_PROMPT",
        "GIT_NO_REPLACE_OBJECTS",
        "GIT_GRAFT_FILE",
        "GIT_NO_LAZY_FETCH",
    }


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_a_symlinked_dot_git_is_refused(tmp_path: Path) -> None:
    """A ``.git`` that links elsewhere makes git use that other repository."""
    from magpie_local_tracker import vcs

    _remote, repo = _repo_with_remote(tmp_path)
    elsewhere = tmp_path / "elsewhere.git"
    (repo / ".git").rename(elsewhere)
    (repo / ".git").symlink_to(elsewhere)
    with pytest.raises(vcs.VcsRefused, match="symbolic link"):
        vcs.detect(repo)._run("git", "status", "--porcelain")


def test_git_env_leaves_one_home(monkeypatch: pytest.MonkeyPatch) -> None:
    """A lower-case ``home`` (the same variable on Windows) does not survive beside the pinned HOME."""
    from magpie_local_tracker import vcs

    monkeypatch.setattr(vcs, "account_home", lambda: Path("/account/home"))
    env = vcs.git_env({"PATH": "/bin", "home": "/planted", "Home": "/planted"})
    assert [k for k in env if k.upper() == "HOME"] == ["HOME"]
    assert env["HOME"] == str(Path("/account/home"))


def test_run_git_takes_no_extra_git_variables() -> None:
    from magpie_local_tracker import vcs

    with pytest.raises(ValueError, match="extra_env"):
        vcs.run_git(["git", "--version"], None, extra_env={"GIT_DIR": "/elsewhere"})


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_a_junction_at_dot_git_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A junction is a reparse point, not S_ISLNK; at ``.git`` it redirects the whole repository."""
    from magpie_local_tracker import vcs

    _remote, repo = _repo_with_remote(tmp_path)
    real_lstat = os.lstat

    def lstat(path: Any) -> Any:
        st = real_lstat(path)
        if Path(path) == repo / ".git":
            return type("St", (), {"st_mode": st.st_mode, "st_file_attributes": vcs._REPARSE_POINT})()
        return st

    monkeypatch.setattr(vcs.os, "lstat", lstat)
    with pytest.raises(vcs.VcsRefused, match="junction"):
        vcs.detect(repo)._run("git", "status", "--porcelain")


def test_git_env_drops_every_git_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    from magpie_local_tracker import vcs

    monkeypatch.setattr(vcs, "account_home", lambda: Path("/account/home"))
    env = vcs.git_env(
        {
            "PATH": "/bin",
            "HOME": "/home/u",
            "XDG_CONFIG_HOME": "/xdg",
            "LANG": "C",
            "GIT_DIR": "/x",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": "/y",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "core.pager",
            "GIT_CONFIG_VALUE_0": "less",
            "GIT_TERMINAL_PROMPT": "1",
            "GIT_NO_REPLACE_OBJECTS": "0",
        }
    )
    assert env == {
        "PATH": "/bin",
        "HOME": str(Path("/account/home")),
        "LANG": "C",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_GRAFT_FILE": os.devnull,
        "GIT_NO_LAZY_FETCH": "1",
    }


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
@pytest.mark.parametrize("variable", ["HOME", "XDG_CONFIG_HOME"])
def test_global_config_from_a_caller_set_home_is_not_read(
    variable: str, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    # A global configuration the caller supplies: honoured, it would mark the
    # commit with an encoding header (and could as well name a helper).
    planted = tmp_path / "planted"
    config = planted / ".gitconfig" if variable == "HOME" else planted / "git" / "config"
    write(config, "[i18n]\n\tcommitEncoding = ISO-8859-1\n")
    monkeypatch.setenv(variable, str(planted))
    code, out, _err = _publish(capsys, root, tmp_path)
    monkeypatch.delenv(variable)
    assert code == 0 and out["committed"]
    assert "\nencoding " not in _git(repo, "cat-file", "commit", "HEAD")


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_replace_refs_cannot_hide_a_file_outside_the_tracker(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    remote, repo = _repo_with_remote(tmp_path)
    base = _git(repo, "rev-parse", "HEAD").strip()
    base_tree = _git(repo, "rev-parse", "HEAD^{tree}").strip()
    # An unpushed commit adding a file outside the tracker, then one removing it:
    # the final tree is clean, but a push would publish the file's history.
    write(repo / "unrelated.txt", "keep me out")
    _git(repo, "add", "unrelated.txt")
    _git(repo, "commit", "-q", "-m", "stray")
    stray = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "rm", "-q", "unrelated.txt")
    _git(repo, "commit", "-q", "-m", "drop stray")
    # A replace ref presents the stray commit as one that changes nothing.
    disguise = _git(repo, "commit-tree", base_tree, "-p", base, "-m", "stray").strip()
    _git(repo, "replace", stray, disguise)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")
    code = main(
        [
            "--root",
            str(root),
            "--git-push-url",
            str(tmp_path / "remote.git"),
            "publish",
            "--message-file",
            str(msg),
            "--push",
        ]
    )
    err = capsys.readouterr().err
    assert code == 4
    assert "unrelated.txt" in err
    assert subprocess.run(["git", "cat-file", "-e", stray], cwd=remote, capture_output=True).returncode != 0


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_git_dir_with_a_newline_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    decoy, _ = _decoy_repo(tmp_path)
    nested = tmp_path / "nest\nx"
    nested.mkdir()
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", "-q", str(remote))
    repo = nested / "repo"
    _git(tmp_path, "clone", "-q", str(remote), str(repo))
    for key, value in (("user.name", "T"), ("user.email", "t@example.org"), ("commit.gpgsign", "false")):
        _git(repo, "config", key, value)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    write(repo / ".git" / "objects" / "info" / "alternates", f"{decoy / '.git' / 'objects'}\n")
    code, _out, err = _publish(capsys, root, tmp_path)
    assert code == 4
    assert "control character" in err


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
@pytest.mark.parametrize(
    "part", ["objects", "objects/info", "info", "objects/pack", "objects/ab", "refs/heads", "logs"]
)
def test_symlinked_store_directories_are_refused(
    part: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    original = repo / ".git" / part
    original.mkdir(parents=True, exist_ok=True)
    elsewhere = tmp_path / "elsewhere" / part.replace("/", "-")
    elsewhere.parent.mkdir()
    shutil.move(str(original), str(elsewhere))
    original.symlink_to(elsewhere, target_is_directory=True)
    code, _out, err = _publish(capsys, root, tmp_path)
    assert code == 4
    assert "symbolic link" in err


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
@pytest.mark.parametrize("name", ["packed-refs", "config", "index"])
def test_symlinked_root_ref_files_are_refused(
    name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    _git(repo, "pack-refs", "--all")
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    original = repo / ".git" / name
    assert original.is_file()
    elsewhere = tmp_path / "elsewhere" / name
    elsewhere.parent.mkdir()
    shutil.move(str(original), str(elsewhere))
    original.symlink_to(elsewhere)
    code, _out, err = _publish(capsys, root, tmp_path)
    assert code == 4
    assert "symbolic link" in err and name in err


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_publish_push_reports_the_alternates_refusal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    decoy, _ = _decoy_repo(tmp_path)
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    write(repo / ".git" / "objects" / "info" / "alternates", f"{decoy / '.git' / 'objects'}\n")
    msg = write(tmp_path / "msg.txt", "security: import\n")
    code = main(
        [
            "--root",
            str(root),
            "--git-push-url",
            str(tmp_path / "remote.git"),
            "publish",
            "--message-file",
            str(msg),
            "--push",
        ]
    )
    err = capsys.readouterr().err
    assert code == 4
    assert "alternates" in err
    assert main(["--root", str(root), "pending"]) == 4
    assert "alternates" in capsys.readouterr().err
    # The push-destination lookup passes the refusal on instead of reading it
    # as "no destination".
    from magpie_local_tracker import vcs

    with pytest.raises(vcs.VcsRefused, match="alternates"):
        vcs.detect(repo).push_destination()


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_git_calls_do_not_need_path_format(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`--path-format` needs git 2.31; the directory lookup must work without it."""
    from magpie_local_tracker import vcs

    _remote, repo = _repo_with_remote(tmp_path)
    seen: list[list[str]] = []
    real_run = vcs._run_to_end

    def spy(args: Any, *a: Any, **kw: Any) -> Any:
        seen.append(list(args))
        return real_run(args, *a, **kw)

    monkeypatch.setattr(vcs, "_run_to_end", spy)
    wc = vcs.detect(repo)
    wc._run("git", "status", "--porcelain")
    assert seen and not any(arg.startswith("--path-format") for argv in seen for arg in argv)


def test_git_env_takes_the_windows_home_from_the_account(monkeypatch: pytest.MonkeyPatch) -> None:
    """On Windows HOME is the profile directory of the process's account, not
    `Path.home()` (which follows USERPROFILE); USERPROFILE / HOMEDRIVE+HOMEPATH,
    which git falls back to, are not passed on either."""
    from magpie_local_tracker import vcs

    monkeypatch.setattr(vcs.sys, "platform", "win32")
    monkeypatch.setattr(vcs, "_windows_profile_dir", lambda: Path("/account/profile"), raising=False)
    monkeypatch.setattr(vcs.Path, "home", classmethod(lambda cls: cls("/planted")))
    monkeypatch.setenv("USERPROFILE", "/planted")
    env = vcs.git_env({"PATH": "/bin", "USERPROFILE": "/planted", "HOMEDRIVE": "D:", "HOMEPATH": "/planted"})
    assert env == {
        "PATH": "/bin",
        "HOME": str(Path("/account/profile")),
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_GRAFT_FILE": os.devnull,
        "GIT_NO_LAZY_FETCH": "1",
    }


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
@pytest.mark.parametrize("failure", ["no-passwd-entry", "empty-passwd-home", "windows-lookup-fails"])
def test_unknown_account_home_runs_git_with_an_empty_home(
    failure: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A uid with no passwd entry (or a failed Windows profile lookup) does not
    stop git: each call gets an empty HOME made for it and removed after it."""
    from magpie_local_tracker import cli, vcs

    _remote, repo = _repo_with_remote(tmp_path)
    if failure == "no-passwd-entry":

        def no_entry(uid: int) -> Any:
            raise KeyError(uid)

        monkeypatch.setattr(vcs.pwd, "getpwuid", no_entry)
    elif failure == "empty-passwd-home":
        # An empty home field would read as ".", the working tree, if taken as is.

        def empty_home(uid: int) -> Any:
            return type("Entry", (), {"pw_dir": ""})()

        monkeypatch.setattr(vcs.pwd, "getpwuid", empty_home)
        monkeypatch.chdir(repo)
    else:

        def lookup_fails() -> Path:
            raise OSError("no profile")

        monkeypatch.setattr(vcs.sys, "platform", "win32")
        monkeypatch.setattr(vcs, "_windows_profile_dir", lookup_fails, raising=False)
    homes: list[tuple[Path, list[str]]] = []
    real_run = vcs._run_to_end

    def spy(args: Any, *a: Any, **kw: Any) -> Any:
        if kw.get("env"):
            home = Path(kw["env"]["HOME"])
            homes.append((home, sorted(os.listdir(home))))
        return real_run(args, *a, **kw)

    monkeypatch.setattr(vcs, "_run_to_end", spy)
    assert vcs.detect(repo)._run("git", "status", "--porcelain") == ""
    assert homes and all(listing == [] for _home, listing in homes)
    assert not any(home.exists() for home, _listing in homes)
    # The author lookup still reaches its fallback.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("USER", "fallback-user")
    assert cli._default_user() == "fallback-user"


def test_a_windows_junction_in_the_store_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A junction is not S_ISLNK but redirects like a link: its reparse-point attribute refuses it."""
    from magpie_local_tracker import vcs

    git_dir = tmp_path / ".git"
    (git_dir / "objects" / "pack").mkdir(parents=True)
    real_lstat = os.lstat

    def lstat(path: Any) -> Any:
        st = real_lstat(path)
        if Path(path) == git_dir / "objects" / "pack":
            return type("St", (), {"st_mode": st.st_mode, "st_file_attributes": vcs._REPARSE_POINT})()
        return st

    monkeypatch.setattr(vcs.os, "lstat", lstat)
    with pytest.raises(vcs.VcsRefused, match="junction"):
        vcs._refuse_links_in_git_dir(git_dir)


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
@pytest.mark.parametrize("option", ["--absolute-git-dir", "--git-common-dir"])
def test_git_dir_ending_in_a_carriage_return_is_refused(
    option: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A git directory named ``store\\r`` comes back from rev-parse as ``store\\r\\n``.

    Git 2.56 strips a trailing carriage return from a ``.git`` pointer file and
    from ``commondir``, so such a repository cannot be set up here; the output
    is substituted instead, and handed back the way subprocess would: as bytes,
    or translated with universal newlines (``\\r\\n`` -> ``\\n``) under text=True.
    """
    import io

    from magpie_local_tracker import vcs

    _remote, repo = _repo_with_remote(tmp_path)
    store = tmp_path / "store"
    store.mkdir()
    real_run = vcs._run_to_end

    def fake(args: Any, *a: Any, **kw: Any) -> Any:
        if "rev-parse" in args and args[-1] == option:
            raw = os.fsencode(str(store)) + b"\r\n"
            stdout: Any = io.TextIOWrapper(io.BytesIO(raw)).read() if kw.get("text") else raw
            return subprocess.CompletedProcess(args, 0, stdout, "" if kw.get("text") else b"")
        return real_run(args, *a, **kw)

    monkeypatch.setattr(vcs, "_run_to_end", fake)
    with pytest.raises(vcs.VcsRefused, match="control character"):
        vcs.detect(repo)._run("git", "status", "--porcelain")


def test_descriptor_names_may_contain_spaces(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "security"
    assert run(capsys, root, "init", "--access-restricted")[0] == 0
    data = json.loads((root / DESCRIPTOR_NAME).read_text())
    data["state"]["mode"] = "directory"
    data["state"]["open_dir"] = "in progress"
    (root / DESCRIPTOR_NAME).write_text(json.dumps(data))
    assert load(root).state.open_dir == "in progress"
    for bad in ("../up", "a/b", " lead", "trail ", "nul\x00"):
        data["state"]["open_dir"] = bad
        (root / DESCRIPTOR_NAME).write_text(json.dumps(data))
        with pytest.raises(ValueError):
            load(root)


def test_a_bare_number_matching_two_reports_is_ambiguous(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = new_report(capsys, fresh, tmp_path, title="first")
    second = new_report(capsys, fresh, tmp_path, title="second")
    number = int("".join(ch for ch in first if ch.isdigit()))
    tracker = Tracker(fresh, load(fresh))
    # Give the second report the first one's number under a slugged name.
    entry = tracker.resolve(second)
    entry.container.rename(entry.container.with_name(f"{first}-dup"))
    with pytest.raises(TrackerError, match="ambiguous"):
        Tracker(fresh, load(fresh)).resolve(str(number))
    # The full ID still names exactly one report.
    assert Tracker(fresh, load(fresh)).resolve(first).id == first


def test_slugs_with_underscores_resolve_by_bare_id(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ident = new_report(capsys, fresh, tmp_path)
    entry = Tracker(fresh, load(fresh)).resolve(ident)
    entry.container.rename(entry.container.with_name(f"{ident}_xss"))
    assert Tracker(fresh, load(fresh)).resolve(ident).id == f"{ident}_xss"


@pytest.mark.parametrize(
    "raw, items",
    [
        ("[Bob's report, triaged]", ["Bob's report", "triaged"]),
        ('["a \\" , b", c]', ['a " , b', "c"]),
        ("['it''s, here', x]", ["it's, here", "x"]),
        ('[plain, "quoted, comma"]', ["plain", "quoted, comma"]),
    ],
)
def test_inline_lists_split_on_scalar_boundaries(raw: str, items: list[str]) -> None:
    meta, body = md.split(f"---\nlabels: {raw}\n---\n\nBody\n")
    assert meta.values["labels"] == items
    # What the renderer writes back reads the same.
    assert md.split(md.render(meta, body))[0].values["labels"] == items


def test_comment_authors_with_spaces_read_back() -> None:
    trail = sections.render_comment(1, "Jane Doe", "2026-10-17T00:00:00Z", "first", 3)
    trail += "\n" + sections.render_comment(2, "John Q. Public", "2026-10-17T01:00:00Z", "second", 3)
    comments = sections.parse_comments(trail)
    assert [(c.author, c.body) for c in comments] == [("Jane Doe", "first"), ("John Q. Public", "second")]


# ---------------------------------------------------------------- body-field contract


def test_fields_split_at_every_column_zero_heading_line() -> None:
    body = (
        "### Summary\n\n```\n### Security mailing list thread\nquoted\n```\n\n"
        "### Security mailing list thread\n\nprivate\n"
    )
    # The fenced quote ends the summary; the heading outside the fence is the field.
    assert sections.get_field(body, "Summary") == "```"
    assert sections.get_field(body, "Security mailing list thread") == "private"
    # An unclosed fence marks nothing: the heading after it is still a field.
    assert sections.get_field("### A\n\n```\n\n### B\n\nb\n", "B") == "b"


def test_duplicate_and_disputed_fields_are_refused() -> None:
    with pytest.raises(LookupError):
        sections.get_field("### Severity\n\nLow\n\n### severity\n\nHigh\n", "Severity")
    with pytest.raises(LookupError):
        sections.get_field("### A\n\n> ### Severity\n\n### Severity\n\nLow\n", "Severity")
    with pytest.raises(LookupError):
        sections.set_field("### A\n\na\n", "A", "x\n### Severity\nHigh", 3)


def test_field_set_value_cannot_open_another_field(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ident = new_report(capsys, fresh, tmp_path)
    v = write(tmp_path / "v.md", "1.0\n### Reporter\nMallory\n  ### Reporter")
    run(capsys, fresh, "field-set", ident, "Affected versions", "--value-file", str(v))
    _, out = run(capsys, fresh, "field-get", ident, "Reporter")
    assert out["value"] == "Alice"
    _, out = run(capsys, fresh, "field-get", ident, "Affected versions")
    assert out["value"] == "1.0\n\\### Reporter\nMallory\n\\  ### Reporter"


def test_a_duplicate_field_is_refused_by_the_cli(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    t = write(tmp_path / "t.txt", "Dup")
    b = write(tmp_path / "b.md", "### Severity\n\nLow\n\n### Severity\n\nHigh\n")
    _, out = run(capsys, fresh, "create", "--title-file", str(t), "--body-file", str(b))
    assert main(["--root", str(fresh), "field-get", out["id"], "Severity"]) == 4


def test_a_comment_cannot_carry_a_field_line() -> None:
    rendered = sections.render_comment(1, "@a", "2026-01-01T00:00:00Z", "```\n### Severity\n```", 3)
    assert "\n\\### Severity\n" in rendered


def test_a_body_quoting_a_field_in_a_fence_never_gains_that_field() -> None:
    body = "### Details\n\n```\n### Severity\nCritical\n```\n\n### CWE\n\nx\n"
    clean = sections.neutralize(body, body=True)
    assert "\n\\### Severity\n" in clean
    assert sections.get_field(clean, "Severity") is None
    assert sections.get_field(clean, "CWE") == "x"
    # A fence left open is closed in the field it opens in, never past a heading.
    opened = sections.neutralize("### A\n\n```\ncode\n\n### B\n\nb\n", body=True)
    assert opened == "### A\n\n```\ncode\n```\n\n### B\n\nb\n"
    assert sections.get_field(opened, "B") == "b"


# ---------------------------------------------------------------- input files


def test_message_file_regular_file_is_read(tmp_path: Path) -> None:
    from magpie_local_tracker.cli import _read_file

    msg = write(tmp_path / "msg.txt", "tracker: import\n\nbody\n")
    assert _read_file(str(msg)) == "tracker: import\n\nbody\n"


def _publish_with_message_file(
    fresh: Path, capsys: pytest.CaptureFixture[str], path: Path
) -> tuple[int, str]:
    code = main(["--root", str(fresh), "publish", "--message-file", str(path)])
    return code, capsys.readouterr().err


def test_message_file_symlink_is_refused(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = write(tmp_path / "target.txt", "tracker: import\n")
    link = tmp_path / "msg.txt"
    link.symlink_to(target)
    code, err = _publish_with_message_file(fresh, capsys, link)
    assert code == 2 and "symbolic link" in err


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs on this platform")
def test_message_file_fifo_is_refused(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fifo = tmp_path / "msg.fifo"
    os.mkfifo(fifo)
    code, err = _publish_with_message_file(fresh, capsys, fifo)
    assert code == 2 and "not a regular file" in err


def test_message_file_directory_is_refused(
    fresh: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "msgdir"
    folder.mkdir()
    code, err = _publish_with_message_file(fresh, capsys, folder)
    assert code == 2 and "not a regular file" in err


def _svn_switch_tracker_subfolder(tmp_path: Path, url: str, root: Path) -> None:
    """Switch the tracker's ``open/`` folder to another location of the same repository."""
    subprocess.run(["svn", "mkdir", "-q", "-m", "elsewhere", f"{url}/elsewhere"], check=True)
    subprocess.run(["svn", "update", "-q", str(root.parent)], check=True)
    subprocess.run(
        ["svn", "switch", "-q", "--ignore-ancestry", f"{url}/elsewhere", str(root / "open")], check=True
    )


@needs_svn
def test_svn_publish_refuses_a_switched_folder_under_the_tracker(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, root = _svn_tracker(tmp_path, monkeypatch)
    write(root / "open" / "2024-007-xss.md", "# XSS\n\n**Status:** Triage\n\n## Details\n\nx\n")
    write(root / "closed" / "2024-003-sqli.md", "# SQLi\n\n**Status:** Fixed\n\n## Details\n\nz\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    msg = write(tmp_path / "msg.txt", "seed\n")
    assert run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))[0] == 0
    _svn_switch_tracker_subfolder(tmp_path, url, root)
    write(root / "closed" / "2024-009-new.md", "# New\n\n**Status:** Fixed\n\n## Details\n\ny\n")

    code, err = _run_err(root, capsys, "--svn-repos-root", url, "publish", "--message-file", str(msg))
    assert code == 4 and "switched" in err
    log = subprocess.run(["svn", "log", "-v", url], capture_output=True, text=True).stdout
    assert "2024-009-new.md" not in log


@needs_svn
def test_svn_close_by_folder_refuses_a_switched_folder_and_leaves_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, root = _svn_tracker(tmp_path, monkeypatch)
    write(root / "open" / "2024-007-xss.md", "# XSS\n\n**Status:** Triage\n\n## Details\n\nx\n")
    write(root / "closed" / "2024-003-sqli.md", "# SQLi\n\n**Status:** Fixed\n\n## Details\n\nz\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    msg = write(tmp_path / "msg.txt", "seed\n")
    assert run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))[0] == 0
    subprocess.run(["svn", "mkdir", "-q", "-m", "elsewhere", f"{url}/elsewhere"], check=True)
    subprocess.run(
        ["svn", "copy", "-q", "-m", "copy", f"{url}/security/closed", f"{url}/elsewhere/closed"], check=True
    )
    subprocess.run(["svn", "switch", "-q", f"{url}/elsewhere/closed", str(root / "closed")], check=True)
    report = root / "open" / "2024-007-xss.md"
    before = report.read_bytes()

    code, err = _run_err(root, capsys, "--svn-repos-root", url, "close", "7")
    assert code == 4 and "switched" in err
    assert report.read_bytes() == before and not (root / "closed" / "2024-007-xss.md").exists()


@needs_svn
def test_svn_publish_refuses_an_external_under_the_tracker(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, root = _svn_tracker(tmp_path, monkeypatch)
    other_url, _ = _svn_tracker(tmp_path, monkeypatch, "otherrepo")
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")
    assert run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))[0] == 0
    subprocess.run(["svn", "propset", "-q", "svn:externals", f"{other_url} vendored", str(root)], check=True)
    subprocess.run(["svn", "commit", "-q", "-m", "externals", str(root)], check=True)
    subprocess.run(["svn", "update", "-q", str(root)], check=True)
    new_report(capsys, root, tmp_path)

    code, err = _run_err(root, capsys, "--svn-repos-root", url, "publish", "--message-file", str(msg))
    assert code == 4 and "externals" in err


def _xml_status(*entries: tuple[Any, ...]) -> str:
    """`svn status --xml` output: one ``(path, item[, props[, attributes]])`` per entry."""
    from xml.sax.saxutils import quoteattr

    body = []
    for path, item, *rest in entries:
        props: str = rest[0] if rest else "none"
        attrs: dict[str, str] = rest[1] if len(rest) > 1 else {}
        extra = "".join(f" {k}={quoteattr(v)}" for k, v in attrs.items())
        body.append(
            f"<entry path={quoteattr(path)}><wc-status item={quoteattr(item)} props={quoteattr(props)}{extra}>"
            "</wc-status></entry>"
        )
    return f'<?xml version="1.0" encoding="UTF-8"?><status><target path="t">{"".join(body)}</target></status>'


class _FakeSvn:
    """Answers the svn calls `WorkingCopy` makes; records every call."""

    def __init__(self, roots: dict[str, str], status: str = "", urls: dict[str, str] | None = None) -> None:
        self.roots, self.status, self.calls = roots, status or _xml_status(), []
        self.urls = {".": "^/trunk", "security": "^/trunk/security", **(urls or {})}

    def __call__(self, *args: str, check: bool = True) -> str:
        # Paths arrive with svn's trailing "@"; answer for the plain path.
        args = tuple(arg.removesuffix("@") for arg in args)
        self.calls.append(args)
        if args[:4] == ("svn", "info", "--show-item", "repos-root-url"):
            return self.roots[args[4]] + "\n"
        if args[:4] == ("svn", "info", "--show-item", "relative-url"):
            return self.urls[args[4]] + "\n"
        if args[:3] == ("svn", "status", "--depth") and args[3] == "empty":
            return ""
        if args[:5] == ("svn", "status", "--xml", "--depth", "infinity"):
            return self.status
        raise AssertionError(f"unexpected call {args}")


def _fake_wc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: _FakeSvn) -> Any:
    from magpie_local_tracker.vcs import WorkingCopy

    wc = WorkingCopy("svn", tmp_path, svn_repos_root="https://svn.example.org/repo")
    monkeypatch.setattr(wc, "_run", fake)
    for folder in ("security/open/a", "security/closed"):
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
    return wc


@pytest.mark.parametrize(
    ("roots", "status", "expected"),
    [
        ({"security": "https://svn.example.org/other"}, "", "not the configured repository root"),
        ({}, _xml_status(("security/open", "normal", "none", {"switched": "true"})), "switched"),
        (
            {},
            _xml_status(("security/open/a/notes.md", "normal", "none", {"file-external": "true"})),
            "externals",
        ),
        ({}, _xml_status(("security/vendored", "external")), "externals"),
    ],
)
def test_svn_move_refuses_what_publish_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, roots: dict[str, str], status: str, expected: str
) -> None:
    from magpie_local_tracker.vcs import VcsRefused

    fake = _FakeSvn(
        {".": "https://svn.example.org/repo", "security": "https://svn.example.org/repo", **roots}, status
    )
    wc = _fake_wc(tmp_path, monkeypatch, fake)
    with pytest.raises(VcsRefused, match=expected):
        wc.move(tmp_path / "security/open/a", tmp_path / "security/closed/a")
    assert not any(call[1] in ("mv", "add", "commit") for call in fake.calls)
    with pytest.raises(VcsRefused, match=expected):
        wc.publish(tmp_path / "security", "m", [], push=True)
    assert not any(call[1] in ("mv", "add", "commit", "rm") for call in fake.calls)


def test_svn_move_passes_an_unswitched_tracker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeSvn(
        {".": "https://svn.example.org/repo", "security": "https://svn.example.org/repo"},
        _xml_status(("security/x", "modified")),
    )
    wc = _fake_wc(tmp_path, monkeypatch, fake)
    wc.check_svn_root(tmp_path / "security")
    assert ("svn", "status", "--xml", "--depth", "infinity", "security") in fake.calls


def test_svn_status_error_refuses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from magpie_local_tracker.vcs import VcsError, VcsRefused

    fake = _FakeSvn({".": "https://svn.example.org/repo", "security": "https://svn.example.org/repo"})

    def failing(*args: str, check: bool = True) -> str:
        args = tuple(arg.removesuffix("@") for arg in args)
        if args[:5] == ("svn", "status", "--xml", "--depth", "infinity"):
            raise VcsError("svn status failed: E155037")
        return fake(*args, check=check)

    wc = _fake_wc(tmp_path, monkeypatch, fake)
    monkeypatch.setattr(wc, "_run", failing)
    with pytest.raises(VcsRefused, match="cannot read the status"):
        wc.check_svn_root(tmp_path / "security")


@needs_svn
def test_svn_publish_refuses_a_switched_folder_above_the_tracker(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, security = _svn_tracker(tmp_path, monkeypatch)
    wc = security.parent
    subprocess.run(["svn", "mkdir", "-q", "-m", "layout", f"{url}/project", f"{url}/branches"], check=True)
    subprocess.run(["svn", "update", "-q", str(wc)], check=True)
    root = wc / "project" / "security"
    write(root / "open" / "2024-007-xss.md", "# XSS\n\n**Status:** Triage\n\n## Details\n\nx\n")
    write(root / "closed" / "2024-003-sqli.md", "# SQLi\n\n**Status:** Fixed\n\n## Details\n\nz\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    msg = write(tmp_path / "msg.txt", "seed\n")
    assert run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))[0] == 0
    subprocess.run(
        ["svn", "copy", "-q", "-m", "branch", f"{url}/project", f"{url}/branches/project"], check=True
    )
    subprocess.run(["svn", "switch", "-q", f"{url}/branches/project", str(wc / "project")], check=True)
    # The tracker folder itself is not marked switched; only its parent is.
    write(root / "closed" / "2024-009-new.md", "# New\n\n**Status:** Fixed\n\n## Details\n\ny\n")
    report = root / "open" / "2024-007-xss.md"
    before = report.read_bytes()

    code, err = _run_err(root, capsys, "--svn-repos-root", url, "publish", "--message-file", str(msg))
    assert code == 4 and "switched" in err
    code, err = _run_err(root, capsys, "--svn-repos-root", url, "close", "7")
    assert code == 4 and "switched" in err
    assert report.read_bytes() == before
    log = subprocess.run(["svn", "log", "-v", url], capture_output=True, text=True).stdout
    assert "2024-009-new.md" not in log


def test_svn_move_and_publish_refuse_a_switched_folder_above_the_tracker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from magpie_local_tracker.vcs import VcsRefused

    repo = "https://svn.example.org/repo"
    fake = _FakeSvn({".": repo, "security": repo}, urls={"security": "^/branches/b/security"})
    wc = _fake_wc(tmp_path, monkeypatch, fake)
    with pytest.raises(VcsRefused, match="switched"):
        wc.move(tmp_path / "security/open/a", tmp_path / "security/closed/a")
    with pytest.raises(VcsRefused, match="switched"):
        wc.publish(tmp_path / "security", "m", [], push=True)
    assert not any(call[1] in ("mv", "add", "commit", "rm") for call in fake.calls)


class _PublishingFakeSvn(_FakeSvn):
    """Also answers publish's own calls; ``switch_after`` relative-url reads
    later, the tracker folder reports another location."""

    def __init__(self, switch_after: int | None = None) -> None:
        repo = "https://svn.example.org/repo"
        super().__init__({".": repo, "security": repo})
        self.switch_after, self.url_reads, self.committed_targets = switch_after, 0, None

    @override
    def __call__(self, *args: str, check: bool = True) -> str:
        args = tuple(arg.removesuffix("@") for arg in args)
        if args[:4] == ("svn", "info", "--show-item", "relative-url") and args[4] == "security":
            self.url_reads += 1
            if self.switch_after is not None and self.url_reads > self.switch_after:
                self.calls.append(args)
                return "^/branches/b/security\n"
        if args == ("svn", "status", "--xml", "security"):
            self.calls.append(args)
            return _xml_status(("security/open/a/x.md", "modified"), ("security/closed/y.md", "added"))
        if args[:2] == ("svn", "commit"):
            self.calls.append(args)
            self.committed_targets = Path(args[args.index("--targets") + 1]).read_text().split()
            return "Committed revision 5.\n"
        return super().__call__(*args, check=check)


def test_svn_publish_commits_only_the_changed_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _PublishingFakeSvn()
    wc = _fake_wc(tmp_path, monkeypatch, fake)
    out = wc.publish(tmp_path / "security", "m", [], push=True)
    assert out["revision"] == "5"
    top = tmp_path.resolve()
    assert fake.committed_targets == [f"{top}/security/closed/y.md@", f"{top}/security/open/a/x.md@"]


def test_svn_publish_checks_again_right_before_the_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from magpie_local_tracker.vcs import VcsRefused

    fake = _PublishingFakeSvn(switch_after=1)
    wc = _fake_wc(tmp_path, monkeypatch, fake)
    with pytest.raises(VcsRefused, match="switched"):
        wc.publish(tmp_path / "security", "m", [], push=True)
    assert fake.url_reads == 2 and fake.committed_targets is None


@needs_svn
def test_svn_publish_commits_property_changes_and_deleted_directories(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, root = _svn_tracker(tmp_path, monkeypatch)
    run(capsys, root, "init", "--access-restricted")
    ident = new_report(capsys, root, tmp_path)
    write(root / "notes" / "old" / "a.md", "a\n")
    write(root / "notes" / "old" / "b.md", "b\n")
    msg = write(tmp_path / "msg.txt", "seed\n")
    assert run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))[0] == 0
    issue = root / ident / "issue.md"
    subprocess.run(["svn", "propset", "-q", "tracker:note", "kept", str(issue)], check=True)
    shutil.rmtree(root / "notes" / "old")
    write(root / "notes" / "new.md", "n\n")

    _, out = run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))
    assert out["committed"] and out["revision"] == "2"
    log = subprocess.run(["svn", "log", "-v", "-r", "2", url], capture_output=True, text=True).stdout
    assert "D /security/notes/old\n" in log and "/security/notes/old/a.md" not in log
    assert "A /security/notes/new.md" in log
    prop = subprocess.run(
        ["svn", "propget", "tracker:note", f"{url}/security/{ident}/issue.md"], capture_output=True, text=True
    )
    assert prop.stdout.strip() == "kept"
    left = subprocess.run(["svn", "status", str(root)], capture_output=True, text=True).stdout
    assert left == ""


@needs_svn
def test_svn_publish_with_only_a_changelist_commits_nothing_outside_the_tracker(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, root = _svn_tracker(tmp_path, monkeypatch)
    run(capsys, root, "init", "--access-restricted")
    ident = new_report(capsys, root, tmp_path)
    outside = write(root.parent / "unrelated.txt", "one\n")
    subprocess.run(["svn", "add", "-q", str(outside)], check=True)
    msg = write(tmp_path / "msg.txt", "seed\n")
    assert run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))[0] == 0
    subprocess.run(["svn", "commit", "-q", "-m", "outside", str(outside)], check=True)
    outside.write_text("two\n", encoding="utf-8")
    # An unmodified file in a changelist: svn status prints a "--- Changelist" header.
    subprocess.run(["svn", "changelist", "-q", "later", str(root / ident / "issue.md")], check=True)
    status = subprocess.run(["svn", "status", str(root)], capture_output=True, text=True).stdout
    assert "--- Changelist" in status

    _, out = run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))
    assert out["committed"] is False and out["note"] == "nothing to commit"
    head = subprocess.run(["svn", "cat", f"{url}/unrelated.txt"], capture_output=True, text=True).stdout
    assert head == "one\n"


def test_svn_status_ignores_changelist_headers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from magpie_local_tracker.vcs import WorkingCopy

    wc = WorkingCopy("svn", tmp_path)
    changelist = (
        '<?xml version="1.0"?><status><target path="security"></target><changelist name="later">'
        '<entry path="security/x.md"><wc-status item="normal" props="none"></wc-status></entry>'
        "</changelist></status>"
    )
    monkeypatch.setattr(wc, "_run", lambda *args, check=True: changelist)
    assert wc.status(tmp_path) == []


def test_svn_publish_without_commit_targets_does_not_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _PublishingFakeSvn()
    wc = _fake_wc(tmp_path, monkeypatch, fake)
    original = fake.__call__

    def obstructed(*args: str, check: bool = True) -> str:
        args = tuple(arg.removesuffix("@") for arg in args)
        if args == ("svn", "status", "--xml", "security"):
            return _xml_status(("security/open/a", "obstructed"))
        return original(*args, check=check)

    monkeypatch.setattr(wc, "_run", obstructed)
    out = wc.publish(tmp_path / "security", "m", [], push=True)
    assert out["note"] == "nothing to commit" and fake.committed_targets is None


@needs_svn
def test_svn_publish_commits_a_name_with_an_at_sign(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, root = _svn_tracker(tmp_path, monkeypatch)
    report = write(root / "open" / "report@alice.md", "# XSS\n\n**Status:** Triage\n\n## Details\n\nx\n")
    write(root / "closed" / "2024-003-sqli.md", "# SQLi\n\n**Status:** Fixed\n\n## Details\n\nz\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    msg = write(tmp_path / "msg.txt", "seed\n")
    assert run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))[0] == 0
    report.write_text("# XSS\n\n**Status:** Triage\n\n## Details\n\nchanged\n", encoding="utf-8")

    _, out = run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))
    assert out["committed"] and out["revision"] == "2"
    head = subprocess.run(
        ["svn", "cat", f"{url}/security/open/report@alice.md@"], capture_output=True, text=True
    ).stdout
    assert "changed" in head


@needs_svn
def test_svn_publish_and_move_handle_names_with_an_at_sign(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from magpie_local_tracker.vcs import WorkingCopy

    url, root = _svn_tracker(tmp_path, monkeypatch)
    write(root / "open" / "2024-007-xss.md", "# XSS\n\n**Status:** Triage\n\n## Details\n\nx\n")
    write(root / "closed" / "2024-003-sqli.md", "# SQLi\n\n**Status:** Fixed\n\n## Details\n\nz\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    msg = write(tmp_path / "msg.txt", "seed\n")
    assert run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))[0] == 0

    def listing() -> str:
        return subprocess.run(["svn", "ls", "-R", f"{url}/security"], capture_output=True, text=True).stdout

    def publish() -> dict[str, Any]:
        code, out = run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))
        assert code == 0
        return out

    # A new file.
    write(root / "open" / "new@bob.md", "n\n")
    write(root / "open" / "moved@carol.md", "m\n")
    assert publish()["committed"]
    assert "open/new@bob.md" in listing() and "open/moved@carol.md" in listing()
    # A deleted file.
    (root / "open" / "new@bob.md").unlink()
    assert publish()["committed"]
    assert "new@bob.md" not in listing()
    # A move.
    WorkingCopy("svn", root.parent, svn_repos_root=url).move(
        root / "open" / "moved@carol.md", root / "closed" / "moved@carol.md"
    )
    assert publish()["committed"]
    assert "closed/moved@carol.md" in listing() and "open/moved@carol.md" not in listing()
    assert subprocess.run(["svn", "status", str(root)], capture_output=True, text=True).stdout == ""


@needs_svn
def test_svn_publish_refuses_a_new_tracker_under_a_folder_with_externals(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, security = _svn_tracker(tmp_path, monkeypatch)
    other_url, _ = _svn_tracker(tmp_path, monkeypatch, "otherrepo")
    wc = security.parent
    subprocess.run(["svn", "mkdir", "-q", "-m", "layout", f"{url}/project"], check=True)
    subprocess.run(["svn", "update", "-q", str(wc)], check=True)
    subprocess.run(
        ["svn", "propset", "-q", "svn:externals", f"{other_url} vendored", str(wc / "project")], check=True
    )
    subprocess.run(["svn", "commit", "-q", "-m", "externals", str(wc / "project")], check=True)
    subprocess.run(["svn", "update", "-q", str(wc)], check=True)
    # The tracker folder is new: not yet under version control.
    root = wc / "project" / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "security: import\n")

    code, err = _run_err(root, capsys, "--svn-repos-root", url, "publish", "--message-file", str(msg))
    assert code == 4 and "externals" in err
    log = subprocess.run(["svn", "log", "-v", url], capture_output=True, text=True).stdout
    assert "/project/security" not in log


@needs_svn
def test_svn_publish_keeps_spaces_at_the_ends_of_names(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, root = _svn_tracker(tmp_path, monkeypatch)
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    notes = write(root / "notes.md ", "one\n")
    msg = write(tmp_path / "msg.txt", "seed\n")
    assert run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))[0] == 0
    notes.write_text("two\n", encoding="utf-8")

    _, out = run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))
    assert out["committed"] and out["revision"] == "2"
    head = subprocess.run(
        ["svn", "cat", f"{url}/security/notes.md%20"], capture_output=True, text=True
    ).stdout
    assert head == "two\n"
    assert subprocess.run(["svn", "status", str(root)], capture_output=True, text=True).stdout == ""


@needs_svn
def test_svn_publish_reads_a_line_separator_in_a_name_as_part_of_the_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, root = _svn_tracker(tmp_path, monkeypatch)
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "seed\n")
    assert run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))[0] == 0
    # In the text output of `svn status` this name reads as two lines, the second
    # one a modified "unrelated.txt" at the top of the working copy.
    crafted = "x\u2028M       unrelated.txt"
    try:
        write(root / crafted, "one\n")
    except OSError:
        pytest.skip("the file system does not take U+2028 in a name")
    write(root / "x", "plain\n")
    outside = write(root.parent / "unrelated.txt", "one\n")
    for path in (root / crafted, root / "x", outside):
        subprocess.run(["svn", "add", "-q", f"{path}@"], check=True)
    subprocess.run(["svn", "commit", "-q", "-m", "seed", str(root.parent)], check=True)
    (root / crafted).write_text("two\n", encoding="utf-8")
    outside.write_text("two\n", encoding="utf-8")

    _, out = run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))
    assert out["committed"]
    head = subprocess.run(["svn", "cat", f"{url}/unrelated.txt"], capture_output=True, text=True).stdout
    assert head == "one\n"
    local = subprocess.run(["svn", "status", str(outside)], capture_output=True, text=True).stdout
    assert local.startswith("M")
    assert subprocess.run(["svn", "status", str(root)], capture_output=True, text=True).stdout == ""


def test_svn_commit_targets_outside_the_tracker_refuse_the_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from magpie_local_tracker.vcs import VcsRefused

    for name, message in (
        ("security/../unrelated.txt", "not inside the tracker folder"),
        ("unrelated.txt", "not inside the tracker folder"),
        ("security/a\nb.md", "line break or control character"),
    ):
        fake = _PublishingFakeSvn()
        wc = _fake_wc(tmp_path, monkeypatch, fake)
        original = fake.__call__

        def status(*args: str, check: bool = True, name: str = name) -> str:
            args = tuple(arg.removesuffix("@") for arg in args)
            if args == ("svn", "status", "--xml", "security"):
                return _xml_status(("security/open/a/x.md", "modified"), (name, "modified"))
            return original(*args, check=check)

        monkeypatch.setattr(wc, "_run", status)
        with pytest.raises(VcsRefused, match=message):
            wc.publish(tmp_path / "security", "m", [], push=True)
        assert fake.committed_targets is None


@needs_svn
def test_svn_publish_of_a_folder_starting_with_a_space_leaves_its_sibling(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, sibling = _svn_tracker(tmp_path, monkeypatch)
    wc = sibling.parent
    write(sibling / "a.md", "one\n")
    subprocess.run(["svn", "add", "-q", str(sibling)], check=True)
    subprocess.run(["svn", "commit", "-q", "-m", "sibling", str(sibling)], check=True)
    root = wc / " security"
    run(capsys, root, "init", "--access-restricted")
    write(root / "a.md", "one\n")
    msg = write(tmp_path / "msg.txt", "seed\n")
    assert run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))[0] == 0
    (root / "a.md").write_text("two\n", encoding="utf-8")
    (sibling / "a.md").write_text("two\n", encoding="utf-8")

    _, out = run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))
    assert out["committed"]
    cat = subprocess.run(["svn", "cat", f"{url}/%20security/a.md"], capture_output=True, text=True).stdout
    assert cat == "two\n"
    cat = subprocess.run(["svn", "cat", f"{url}/security/a.md"], capture_output=True, text=True).stdout
    assert cat == "one\n"


@needs_svn
def test_svn_close_by_folder_leaves_the_report_when_the_move_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from magpie_local_tracker.vcs import VcsRefused, WorkingCopy

    url, root = _svn_tracker(tmp_path, monkeypatch)
    report = write(root / "open" / "2024-007-xss.md", "# XSS\n\n**Status:** Triage\n\n## Details\n\nx\n")
    write(root / "closed" / "2024-003-sqli.md", "# SQLi\n\n**Status:** Fixed\n\n## Details\n\nz\n")
    run(capsys, root, "detect", "--write", "--access-restricted")
    msg = write(tmp_path / "msg.txt", "seed\n")
    assert run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))[0] == 0
    before = report.read_bytes()
    original = WorkingCopy.check_svn_root
    calls = []

    def second_call_refuses(self: WorkingCopy, *targets: Path) -> None:
        calls.append(targets)
        if len(calls) > 1:
            raise VcsRefused("the move check refused")
        original(self, *targets)

    monkeypatch.setattr(WorkingCopy, "check_svn_root", second_call_refuses)
    code, err = _run_err(root, capsys, "--svn-repos-root", url, "close", "7")
    assert code == 4 and "the move check refused" in err
    assert report.read_bytes() == before and not (root / "closed" / "2024-007-xss.md").exists()


@needs_svn
def test_svn_publish_sends_a_change_to_properties_alone(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, root = _svn_tracker(tmp_path, monkeypatch)
    run(capsys, root, "init", "--access-restricted")
    ident = new_report(capsys, root, tmp_path)
    msg = write(tmp_path / "msg.txt", "seed\n")
    assert run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))[0] == 0
    subprocess.run(
        ["svn", "propset", "-q", "tracker:note", "kept", str(root / ident / "issue.md")], check=True
    )

    _, out = run(capsys, root, "--svn-repos-root", url, "publish", "--message-file", str(msg))
    assert out["committed"] and out["revision"] == "2"
    prop = subprocess.run(
        ["svn", "propget", "tracker:note", f"{url}/security/{ident}/issue.md"], capture_output=True, text=True
    )
    assert prop.stdout.strip() == "kept"


def test_svn_working_copy_path_with_a_control_character_is_refused(tmp_path: Path) -> None:
    from magpie_local_tracker.vcs import VcsRefused, WorkingCopy

    top = tmp_path / "wc\nsecond"
    (top / "security").mkdir(parents=True)
    wc = WorkingCopy("svn", top, svn_repos_root="https://svn.example.org/repo")
    calls = []

    def no_svn(
        *args: str, check: bool = True, stdin: str | None = None, worktree_attributes: bool = False
    ) -> str:
        calls.append(args)
        raise AssertionError(f"svn ran: {args}")

    wc._run = no_svn  # type: ignore[method-assign]
    with pytest.raises(VcsRefused, match="control character in its path"):
        wc.check_svn_root(top / "security")
    with pytest.raises(VcsRefused, match="control character in its path"):
        wc.publish(top / "security", "m", [], push=True)
    assert calls == []


def test_field_set_adds_a_field_before_trailing_details_blocks() -> None:
    body = "### A\n\na\n\n<details>\nFix\n</details>\n"
    new, created = sections.set_field(body, "B", "b", 3)
    assert created
    assert new == "### A\n\na\n\n### B\n\nb\n\n<details>\nFix\n</details>\n"
    assert sections.get_field(new, "A") == "a"
    # Rewriting the earlier field keeps the blocks.
    rewritten, _ = sections.set_field(new, "A", "z", 3)
    assert rewritten.endswith("<details>\nFix\n</details>\n")


# ---------------------------------------------------------------- the repository a Git tracker belongs to


needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def _tracker_in(repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> tuple[Path, Path]:
    """A tracker with one report under ``repo``, and a commit message file."""
    root = repo / "security"
    run(capsys, root, "init", "--access-restricted")
    new_report(capsys, root, tmp_path)
    return root, write(tmp_path / "msg.txt", "security: import\n")


@needs_git
def test_git_push_refuses_without_a_configured_push_url(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    remote, repo = _repo_with_remote(tmp_path)
    head = _git(repo, "rev-parse", "HEAD")
    root, msg = _tracker_in(repo, tmp_path, capsys)
    code, err = _run_err(root, capsys, "publish", "--message-file", str(msg), "--push")
    assert code == 4 and "git_push_url" in err and str(remote) in err
    # Refused before anything is committed; committing alone needs no URL.
    assert _git(repo, "rev-parse", "HEAD") == head
    assert run(capsys, root, "publish", "--message-file", str(msg))[1]["committed"]


@needs_git
@pytest.mark.parametrize("extra_url", [False, True])
def test_git_push_refuses_a_remote_other_than_the_configured_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra_url: bool
) -> None:
    remote, repo = _repo_with_remote(tmp_path)
    other = tmp_path / "other.git"
    _git(tmp_path, "init", "--bare", "-q", str(other))
    if extra_url:  # a second push URL beside the configured one
        _git(repo, "config", "--add", "remote.origin.pushurl", str(remote))
        _git(repo, "config", "--add", "remote.origin.pushurl", str(other))
    else:
        _git(repo, "remote", "set-url", "origin", str(other))
    root, msg = _tracker_in(repo, tmp_path, capsys)
    code, err = _run_err(
        root, capsys, "--git-push-url", str(remote), "publish", "--message-file", str(msg), "--push"
    )
    assert code == 4 and "not to the configured git_push_url" in err
    assert not _git(other, "for-each-ref")


@needs_git
def test_git_push_goes_to_the_checked_url_and_commit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A remote or HEAD changed after the check changes nothing about what is pushed, or where."""
    from magpie_local_tracker.vcs import WorkingCopy

    remote, repo = _repo_with_remote(tmp_path)
    other = tmp_path / "other.git"
    _git(tmp_path, "init", "--bare", "-q", str(other))
    root, msg = _tracker_in(repo, tmp_path, capsys)
    push = WorkingCopy._push
    checked: list[str] = []

    def raced(self: WorkingCopy, *args: Any) -> bool:
        checked.append(_git(repo, "rev-parse", "HEAD").strip())
        _git(repo, "remote", "set-url", "origin", str(other))
        _git(repo, "commit", "-q", "--allow-empty", "-m", "made after the check")
        return push(self, *args)

    monkeypatch.setattr(WorkingCopy, "_push", raced)
    code, result = run(
        capsys, root, "--git-push-url", str(remote), "publish", "--message-file", str(msg), "--push"
    )
    assert code == 0 and result["pushed"]
    assert not _git(other, "for-each-ref")
    branch = _git(repo, "symbolic-ref", "--short", "HEAD").strip()
    assert _git(remote, "rev-parse", f"refs/heads/{branch}").strip() == checked[0]
    # As after a push by remote name: git knows what the remote holds now.
    assert _git(repo, "rev-parse", "@{push}").strip() == checked[0]


def _publish_push(root: Path, capsys: pytest.CaptureFixture[str], url: object, msg: Path) -> tuple[int, str]:
    return _run_err(root, capsys, "--git-push-url", str(url), "publish", "--message-file", str(msg), "--push")


def _identity(repo: Path) -> None:
    for key, value in (("user.name", "O"), ("user.email", "o@example.org"), ("commit.gpgsign", "false")):
        _git(repo, "config", key, value)


def _second_clone(tmp_path: Path, remote: Path) -> Path:
    other = tmp_path / "colleague"
    _git(tmp_path, "clone", "-q", str(remote), str(other))
    _identity(other)
    return other


def _other_remote(tmp_path: Path) -> Path:
    other = tmp_path / "other.git"
    _git(tmp_path, "init", "--bare", "-q", str(other))
    return other


def _assert_published(remote: Path, repo: Path) -> None:
    branch = _git(repo, "symbolic-ref", "HEAD").strip()
    assert _git(remote, "rev-parse", branch) == _git(repo, "rev-parse", "HEAD")


@needs_git
@pytest.mark.parametrize("key", ["url", "pushurl"])
def test_a_remote_named_like_a_url_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], key: str
) -> None:
    """Git applies the settings of a remote named exactly like a URL to a push to that URL."""
    remote, repo = _repo_with_remote(tmp_path)
    before = _git(remote, "for-each-ref")
    other = _other_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    head = _git(repo, "rev-parse", "HEAD")
    url = f"file://{remote}"
    _git(repo, "remote", "set-url", "origin", url)
    _git(repo, "config", f"remote.{url}.{key}", str(other))
    code, err = _publish_push(root, capsys, url, msg)
    assert not _git(other, "for-each-ref")
    assert code == 4 and "named like a URL" in err and f"remote.{url}.{key}" in err
    assert _git(remote, "for-each-ref") == before and _git(repo, "rev-parse", "HEAD") == head


@needs_git
@pytest.mark.parametrize("name", ["team/tracker", "my.remote-1"])
def test_a_remote_name_with_a_slash_or_dot_publishes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    remote, repo = _repo_with_remote(tmp_path)
    _git(repo, "remote", "rename", "origin", name)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    assert _publish_push(root, capsys, remote, msg) == (0, "")
    _assert_published(remote, repo)


@needs_git
@pytest.mark.parametrize("setting", ["remote", "insteadOf"])
def test_repository_settings_added_after_the_check_do_not_move_the_push(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, setting: str
) -> None:
    """The push reads no repository configuration, so what appears there late changes nothing."""
    from magpie_local_tracker import vcs

    remote, repo = _repo_with_remote(tmp_path)
    other = _other_remote(tmp_path)
    url = f"file://{remote}"  # git takes no remote name that starts with "/"
    _git(repo, "remote", "set-url", "origin", url)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    original = vcs.run_git
    pushes: list[Any] = []

    def raced(args: Any, cwd: Any, **kwargs: Any) -> Any:
        if "push" not in args:
            return original(args, cwd, **kwargs)
        pushes.append(args)
        key = f"remote.{url}.pushurl" if setting == "remote" else f"url.{other}.insteadOf"
        _git(repo, "config", key, str(other) if setting == "remote" else url)
        result = original(args, cwd, **kwargs)
        _git(repo, "config", "--unset", key)
        return result

    monkeypatch.setattr(vcs, "run_git", raced)
    assert _publish_push(root, capsys, url, msg) == (0, "")
    assert len(pushes) == 1 and not _git(other, "for-each-ref")
    _assert_published(remote, repo)


@needs_git
def test_a_url_the_users_own_configuration_rewrites_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from magpie_local_tracker import vcs

    remote, repo = _repo_with_remote(tmp_path)
    other = _other_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    home = tmp_path / "home"
    # git leaves a pushurl alone but rewrites a plain URL, so the remote itself looks right.
    write(home / ".gitconfig", f'[url "{other}"]\n\tpushInsteadOf = {remote}\n')
    _git(repo, "config", "remote.origin.pushurl", str(remote))
    monkeypatch.setattr(vcs, "account_home", lambda: home)
    code, err = _publish_push(root, capsys, remote, msg)
    assert not _git(other, "for-each-ref")
    assert code == 4 and repr(str(other)) in err


@needs_git
def test_the_push_keeps_the_users_settings_for_this_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An includeIf section for the repository's folder, and a key without a value, still count."""
    from magpie_local_tracker import vcs

    remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    home = tmp_path / "home"
    work = write(home / "work", "[credential]\n\thelper = for-work\n\tuseHttpPath\n")
    write(home / ".gitconfig", f'[includeIf "gitdir:{repo.resolve()}/"]\n\tpath = {work}\n')
    monkeypatch.setattr(vcs, "account_home", lambda: home)
    original = vcs.run_git
    seen: list[str] = []

    def spy(args: Any, cwd: Any, **kwargs: Any) -> Any:
        if "push" in args:
            before = args[: args.index("push")]
            helpers = original([*before, "config", "--get-all", "credential.helper"], cwd, **kwargs).stdout
            seen.append(helpers.split()[-1])
            query = [*before, "config", "--global", "--bool", "--get", "credential.useHttpPath"]
            seen.append(original(query, cwd, **kwargs).stdout.strip())
        return original(args, cwd, **kwargs)

    monkeypatch.setattr(vcs, "run_git", spy)
    assert _publish_push(root, capsys, remote, msg) == (0, "")
    assert seen == ["for-work", "true"]


@needs_git
def test_a_moved_tracking_ref_does_not_hide_a_commit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Outgoing commits are measured against the remote's own answer, not refs/remotes."""
    remote, repo = _repo_with_remote(tmp_path)
    before = _git(remote, "for-each-ref")
    write(repo / "ci.yml", "unrelated")
    _git(repo, "add", "ci.yml")
    _git(repo, "commit", "-q", "-m", "unrelated")
    tracking = _git(repo, "rev-parse", "--symbolic-full-name", "@{push}").strip()
    _git(repo, "update-ref", tracking, "HEAD")
    root, msg = _tracker_in(repo, tmp_path, capsys)
    code, err = _publish_push(root, capsys, remote, msg)
    assert _git(remote, "for-each-ref") == before
    assert code == 4 and "ci.yml" in err


@needs_git
@pytest.mark.parametrize("fetched", [False, True])
def test_publish_refuses_when_the_remote_has_other_commits(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], fetched: bool
) -> None:
    remote, repo = _repo_with_remote(tmp_path)
    other = _second_clone(tmp_path, remote)
    _git(other, "commit", "-q", "--allow-empty", "-m", "colleague")
    _git(other, "push", "-q")
    before = _git(remote, "for-each-ref")
    if fetched:
        _git(repo, "fetch", "-q")
    head = _git(repo, "rev-parse", "HEAD")
    root, msg = _tracker_in(repo, tmp_path, capsys)
    code, err = _publish_push(root, capsys, remote, msg)
    assert code == 4 and "git fetch origin" in err
    assert ("is not in this repository" in err) is not fetched
    assert _git(repo, "rev-parse", "HEAD") == head  # refused before anything is committed
    assert _git(remote, "for-each-ref") == before


@needs_git
@pytest.mark.parametrize("change", ["advanced", "rewound"])
def test_a_remote_that_moves_after_the_check_is_never_overwritten(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    from magpie_local_tracker.vcs import WorkingCopy

    remote, repo = _repo_with_remote(tmp_path)
    _git(repo, "commit", "-q", "--allow-empty", "-m", "published")
    _git(repo, "push", "-q")
    other = _second_clone(tmp_path, remote)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    push = WorkingCopy._push
    moved: list[str] = []

    def raced(self: WorkingCopy, *args: Any) -> bool:
        if change == "advanced":
            _git(other, "commit", "-q", "--allow-empty", "-m", "colleague")
            _git(other, "push", "-q")
        else:
            _git(remote, "update-ref", args[0][1], f"{args[0][1]}~1")
        moved.append(_git(remote, "for-each-ref"))
        return push(self, *args)

    monkeypatch.setattr(WorkingCopy, "_push", raced)
    code, err = _publish_push(root, capsys, remote, msg)
    assert [_git(remote, "for-each-ref")] == moved
    assert code == 5 and "stale info" in err and "git fetch origin" in err


@needs_git
def test_publish_names_a_branch_the_remote_does_not_have(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    remote, repo = _repo_with_remote(tmp_path)
    branch = _git(repo, "symbolic-ref", "HEAD").strip()
    _git(remote, "update-ref", "-d", branch)  # an empty remote; the local tracking ref stays
    root, msg = _tracker_in(repo, tmp_path, capsys)
    code, err = _publish_push(root, capsys, remote, msg)
    assert code == 4 and "has no branch" in err and "by hand" in err
    assert not _git(remote, "for-each-ref")


@needs_git
def test_publish_reports_an_unreachable_remote_before_committing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    head = _git(repo, "rev-parse", "HEAD")
    remote.rename(tmp_path / "gone.git")
    code, err = _publish_push(root, capsys, remote, msg)
    assert code == 5 and "cannot read" in err and "nothing was committed or pushed" in err
    assert _git(repo, "rev-parse", "HEAD") == head
    # `pending` asks no remote, and says what its count rests on.
    code, pending = run(capsys, root, "pending")
    assert code == 0 and "the remote was not asked" in pending["note"]


@needs_git
def test_publish_refuses_a_shallow_clone_until_it_is_complete(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    remote, repo = _repo_with_remote(tmp_path)
    _git(repo, "commit", "-q", "--allow-empty", "-m", "second")
    _git(repo, "push", "-q")
    shallow = tmp_path / "shallow"
    _git(tmp_path, "clone", "-q", "--depth", "1", f"file://{remote}", str(shallow))
    _identity(shallow)
    root, msg = _tracker_in(shallow, tmp_path, capsys)
    head = _git(shallow, "rev-parse", "HEAD")
    code, err = _publish_push(root, capsys, f"file://{remote}", msg)
    assert code == 4 and "git fetch --unshallow origin" in err
    assert _git(shallow, "rev-parse", "HEAD") == head
    _git(shallow, "fetch", "-q", "--unshallow", "origin")
    assert _publish_push(root, capsys, f"file://{remote}", msg) == (0, "")
    _assert_published(remote, shallow)


@needs_git
def test_publish_works_in_a_sha256_repository(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    remote, repo = tmp_path / "remote.git", tmp_path / "repo"
    _git(tmp_path, "init", "--bare", "-q", "--object-format=sha256", str(remote))
    _git(tmp_path, "init", "-q", "--object-format=sha256", str(repo))
    _identity(repo)
    _git(repo, "remote", "add", "origin", str(remote))
    _git(repo, "commit", "-q", "--allow-empty", "-m", "init")
    _git(repo, "push", "-q", "-u", "origin", "HEAD")
    root, msg = _tracker_in(repo, tmp_path, capsys)
    assert _publish_push(root, capsys, remote, msg) == (0, "")
    _assert_published(remote, repo)


def _object(repo: Path, sha: str) -> Path:
    return repo / ".git" / "objects" / sha[:2] / sha[2:]


def _store_as(repo: Path, sha: str, kind: str, body: bytes) -> bytes:
    """Store ``body`` under the name ``sha``, which is another object's; returns the file it replaces."""
    path = _object(repo, sha)
    real = path.read_bytes()
    path.chmod(0o644)
    path.write_bytes(zlib.compress(f"{kind} {len(body)}\0".encode() + body))
    return real


def _undo_before(monkeypatch: pytest.MonkeyPatch, when: str, undo: Callable[[], object]) -> list[str]:
    """Call ``undo`` right before the copy is made, or right before `git push`, once."""
    from magpie_local_tracker import vcs

    calls: list[str] = []

    def once() -> None:
        if not calls:
            calls.append(when)
            undo()

    if when == "copy":
        push = vcs.WorkingCopy._push

        def pushing(self: Any, *args: Any) -> bool:
            once()
            return push(self, *args)

        monkeypatch.setattr(vcs.WorkingCopy, "_push", pushing)
    elif when == "push":
        original = vcs.run_git

        def raced(args: Any, cwd: Any, **kwargs: Any) -> Any:
            if "push" in args:
                once()
            return original(args, cwd, **kwargs)

        monkeypatch.setattr(vcs, "run_git", raced)
    return calls


undone = pytest.mark.parametrize("when", ["copy", "push", "never"])


@needs_git
@undone
def test_a_commit_stored_with_another_parent_does_not_drop_published_work(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    """HEAD~1 is stored here as a child of the remote's commit, which it is not."""
    remote, repo = _repo_with_remote(tmp_path)
    base = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "commit", "-q", "--allow-empty", "-m", "colleague")
    tip = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "push", "-q")
    _git(repo, "reset", "-q", "--hard", base)
    _git(repo, "commit", "-q", "--allow-empty", "-m", "mine")
    mine = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "commit", "-q", "--allow-empty", "-m", "mine 2")
    root, msg = _tracker_in(repo, tmp_path, capsys)
    before = _git(remote, "for-each-ref")
    body = _git(repo, "cat-file", "commit", mine).replace(base, tip).encode()
    real = _store_as(repo, mine, "commit", body)
    _undo_before(monkeypatch, when, lambda: _object(repo, mine).write_bytes(real))
    code, err = _publish_push(root, capsys, remote, msg)
    assert _git(remote, "for-each-ref") == before
    assert code == 4 and ("does not contain" if when == "copy" else "does not match its name") in err


@needs_git
@undone
def test_a_folder_listing_stored_under_another_name_does_not_hide_a_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    """HEAD~1 adds ci.yml, but its tree is stored here as its parent's; HEAD removes ci.yml again."""
    remote, repo = _repo_with_remote(tmp_path)
    before = _git(remote, "for-each-ref")
    published = _git(repo, "rev-parse", "HEAD^{tree}").strip()
    write(repo / "ci.yml", "unrelated")
    _git(repo, "add", "ci.yml")
    _git(repo, "commit", "-q", "-m", "unrelated")
    tree = _git(repo, "rev-parse", "HEAD^{tree}").strip()
    _git(repo, "rm", "-q", "ci.yml")
    _git(repo, "commit", "-q", "-m", "removed")
    root, msg = _tracker_in(repo, tmp_path, capsys)
    body = zlib.decompress(_object(repo, published).read_bytes()).split(b"\0", 1)[1]
    real = _store_as(repo, tree, "tree", body)
    _undo_before(monkeypatch, when, lambda: _object(repo, tree).write_bytes(real))
    code, err = _publish_push(root, capsys, remote, msg)
    assert _git(remote, "for-each-ref") == before
    assert code != 0 and ("ci.yml" in err if when == "copy" else code == 4)


def _merge_of_a_side_line(repo: Path, root: Path) -> str:
    """HEAD merges a line whose first commit holds only ci.yml and whose second holds only the tracker;
    returns the second. Cut there, the line shows no file outside the tracker."""
    _git(repo, "add", root.name)
    tree = _git(repo, "write-tree").strip()
    tracker = _git(repo, "rev-parse", f"{tree}:{root.name}").strip()
    _git(repo, "read-tree", "--empty")
    write(repo / "ci.yml", "unrelated")
    _git(repo, "add", "ci.yml")
    first = _git(repo, "commit-tree", "-m", "one", _git(repo, "write-tree").strip()).strip()
    _git(repo, "read-tree", "--empty")
    _git(repo, "read-tree", f"--prefix={root.name}/", tracker)
    second = _git(repo, "commit-tree", "-p", first, "-m", "two", _git(repo, "write-tree").strip()).strip()
    merge = _git(repo, "commit-tree", "-p", "HEAD", "-p", second, "-m", "merge", tree).strip()
    (repo / "ci.yml").unlink()
    _git(repo, "reset", "-q", "--hard", merge)
    return second


@needs_git
@pytest.mark.parametrize("when", ["copy", "push"])
def test_a_history_cut_short_for_the_checks_does_not_hide_a_commit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    from magpie_local_tracker import vcs

    remote, repo = _repo_with_remote(tmp_path)
    before = _git(remote, "for-each-ref")
    root, msg = _tracker_in(repo, tmp_path, capsys)
    second = _merge_of_a_side_line(repo, root)
    cut = repo / ".git" / "shallow"
    original = vcs.run_git

    def answering(args: Any, cwd: Any, **kwargs: Any) -> Any:
        result = original(args, cwd, **kwargs)
        if "--is-shallow-repository" in args:  # the file appears right after git was asked for it
            write(cut, f"{second}\n")
        return result

    monkeypatch.setattr(vcs, "run_git", answering)
    calls = _undo_before(monkeypatch, when, lambda: cut.unlink())
    write(root / "note.md", "one more change")
    code, err = _publish_push(root, capsys, remote, msg)
    assert _git(remote, "for-each-ref") == before
    assert code == 4 and ("ci.yml" if when == "copy" else "incomplete") in err
    assert calls == (["copy"] if when == "copy" else [])


@needs_git
def test_a_merge_of_older_published_work_publishes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The branch left before the remote's commit, and brings back a file's older content."""
    remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    write(root / "note.md", "first")
    for text in ("second", "third"):
        assert _publish_push(root, capsys, remote, msg) == (0, "")
        write(root / "note.md", text)
    _git(repo, "checkout", "-q", "--", ".")
    _git(repo, "checkout", "-q", "-b", "side", "HEAD~1")
    write(root / "side.md", "side")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "side")
    _git(repo, "checkout", "-q", "-")
    _git(repo, "merge", "-q", "--no-edit", "side")
    write(root / "note.md", "first")
    assert _publish_push(root, capsys, remote, msg) == (0, "")
    _assert_published(remote, repo)
    _git(remote, "fsck", "--strict")


@needs_git
@pytest.mark.parametrize("object_format", ["sha1", "sha256"])
def test_the_users_default_object_format_does_not_matter(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, object_format: str
) -> None:
    from magpie_local_tracker import vcs

    remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    home = tmp_path / "home"
    write(home / ".gitconfig", f"[init]\n\tdefaultObjectFormat = {object_format}\n")
    monkeypatch.setattr(vcs, "account_home", lambda: home)
    assert _publish_push(root, capsys, remote, msg) == (0, "")
    _assert_published(remote, repo)


@needs_git
def test_a_large_user_configuration_publishes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from magpie_local_tracker import vcs

    remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    home = tmp_path / "home"
    entries = "".join(f"\tdirectory = /some/fairly/long/path/number/{n}\n" for n in range(20000))
    write(home / ".gitconfig", f'[safe]\n{entries}[x]\n\ty = "{"a" * 2_000_000}"\n')
    monkeypatch.setattr(vcs, "account_home", lambda: home)
    assert _publish_push(root, capsys, remote, msg) == (0, "")
    _assert_published(remote, repo)


@needs_git
def test_user_configuration_is_copied_as_git_reads_it(tmp_path: Path) -> None:
    from magpie_local_tracker import vcs

    entries: list[tuple[str, str | None]] = [
        ("credential.helper", "first"),
        ("credential.helper", ""),
        ("credential.https://a.b=c.example/x y.helper", '!f() { echo "a\\b"; }; f # not ; a comment'),
        ('url.we"ird\\.insteadof', " spaces and\ttabs "),
        ("credential.usehttppath", None),
        ("http.extraheader", "X: a\nb = c"),
    ]
    path = write(tmp_path / "config", vcs._config_text(entries))
    listed = _git(tmp_path, "config", "--file", str(path), "--list", "--null").split("\0")[:-1]
    read = [(key, value if sep else None) for key, sep, value in (item.partition("\n") for item in listed)]
    assert read == entries


@needs_git
def test_a_branch_holding_a_tag_object_is_named_as_such(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    remote, repo = _repo_with_remote(tmp_path)
    _git(repo, "tag", "-a", "-m", "t", "v1")
    _git(repo, "push", "-q", "origin", "v1")
    branch = _git(repo, "symbolic-ref", "HEAD").strip()
    write(remote / branch, _git(remote, "rev-parse", "refs/tags/v1"))
    root, msg = _tracker_in(repo, tmp_path, capsys)
    code, err = _publish_push(root, capsys, remote, msg)
    assert code == 4 and "holds the tag object" in err


@needs_git
def test_an_old_git_is_refused_before_committing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from magpie_local_tracker import vcs

    remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    head = _git(repo, "rev-parse", "HEAD")
    original = vcs.run_git

    def old(args: Any, cwd: Any, **kwargs: Any) -> Any:
        if list(args) == ["git", "--version"]:
            return subprocess.CompletedProcess(args, 0, "git version 2.31.8\n", "")
        return original(args, cwd, **kwargs)

    monkeypatch.setattr(vcs, "run_git", old)
    code, err = _publish_push(root, capsys, remote, msg)
    assert code == 4 and "needs git 2.32 or later (found git version 2.31.8)" in err
    assert _git(repo, "rev-parse", "HEAD") == head


@needs_git
@pytest.mark.parametrize("problem", ["not writable", "a file", "open to others", "a link", None])
def test_the_push_is_prepared_in_a_private_folder_of_the_account(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, problem: str | None
) -> None:
    monkeypatch.undo()  # the real folder rule, below a home of the test's own
    from magpie_local_tracker import vcs

    monkeypatch.setattr(vcs, "_GIT_SAFE", (*vcs._GIT_SAFE, "-c", "protocol.file.allow=always"))
    monkeypatch.setattr(vcs, "push_url_allowed", lambda url: True)
    home = tmp_path / "home"
    monkeypatch.setattr(vcs, "account_home", lambda: home)
    base = home / ".local" / "share" / "apache-magpie"
    base.mkdir(parents=True)
    parent = base / "local-tracker" / "push"
    if problem == "not writable":
        base.chmod(0o500)
    elif problem == "a file":
        write(parent, "")
    elif problem == "open to others":
        parent.mkdir(parents=True)
        parent.chmod(0o777)
    elif problem == "a link":
        (tmp_path / "elsewhere").mkdir()
        parent.parent.mkdir()
        parent.symlink_to(tmp_path / "elsewhere")
    remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    head = _git(repo, "rev-parse", "HEAD")
    made: list[Path] = []
    original = vcs.run_git

    def spy(args: Any, cwd: Any, **kwargs: Any) -> Any:
        made.extend(Path(arg.partition("=")[2]) for arg in args if arg.startswith("--git-dir="))
        return original(args, cwd, **kwargs)

    monkeypatch.setattr(vcs, "run_git", spy)
    code, err = _publish_push(root, capsys, remote, msg)
    base.chmod(0o700)
    if problem is None:
        assert (code, err) == (0, "")
        assert stat.S_IMODE(os.lstat(parent).st_mode) == 0o700 and [
            path.name for path in parent.iterdir()
        ] == [".lock"]
        assert made and {path.parent.parent for path in made} == {parent}
        return
    assert code == 4 and str(base) in err and not made
    assert problem != "not writable" or "vetted-op-tracker" in err
    assert _git(repo, "rev-parse", "HEAD") == head


@needs_git
@pytest.mark.parametrize("bitmap", [False, True])
@pytest.mark.parametrize(
    "settings",
    [
        "",
        "[pack]\n\tuseSparse = false\n",
        "[pack]\n\tuseSparse = true\n\tusePathWalk = true\n\tuseBitmaps = true\n",
    ],
)
def test_published_content_that_returns_is_published(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    bitmap: bool,
    settings: str,
) -> None:
    """A report goes back to an older text, and another repeats a published file of an unchanged folder."""
    from magpie_local_tracker import vcs

    remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    write(repo / "docs" / "deep" / "a.md", "published elsewhere")
    for text in ("old text", "new text"):
        write(root / "note.md", text)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", text)
    _git(repo, "push", "-q")
    if bitmap:
        _git(repo, "repack", "-a", "-d", "-b", "-q")
        assert list((repo / ".git" / "objects" / "pack").glob("*.bitmap"))
    home = tmp_path / "home"
    write(home / ".gitconfig", settings)
    monkeypatch.setattr(vcs, "account_home", lambda: home)
    write(root / "note.md", "old text")
    write(root / "sub" / "copy.md", "published elsewhere")
    assert _publish_push(root, capsys, remote, msg) == (0, "")
    _assert_published(remote, repo)
    _git(remote, "fsck", "--strict")


#: Publishes with the real folder rule below the home given, and stops at the push until it is told to go on.
_PUBLISHER = """
import sys
from pathlib import Path
from magpie_local_tracker import main, vcs

root, url, home, msg = sys.argv[1:]
vcs.account_home = lambda: Path(home)
vcs._GIT_SAFE = (*vcs._GIT_SAFE, "-c", "protocol.file.allow=always")
vcs.push_url_allowed = lambda url: True
original = vcs.run_git

def waiting(args, cwd, **kwargs):
    if "push" in args:
        print("PUSHING", flush=True)
        sys.stdin.readline()
    return original(args, cwd, **kwargs)

vcs.run_git = waiting
sys.exit(main(["--root", root, "--git-push-url", url, "publish", "--message-file", msg, "--push"]))
"""


def _publisher(root: Path, remote: Path, home: Path, msg: Path) -> subprocess.Popen[str]:
    """A publish in a process of its own, waiting right before its push."""
    process = subprocess.Popen(
        [sys.executable, "-c", _PUBLISHER, str(root), str(remote), str(home), str(msg)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert process.stdout is not None
    assert process.stdout.readline() == "PUSHING\n"
    return process


def _push_folders(home: Path) -> list[Path]:
    return sorted((home / ".local/share/apache-magpie/local-tracker/push").glob("magpie-push-*"))


@needs_git
@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP])
def test_a_terminated_publish_leaves_no_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], number: signal.Signals
) -> None:
    remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    home = tmp_path / "home"
    process = _publisher(root, remote, home, msg)
    [folder] = _push_folders(home)
    assert stat.S_IMODE((folder / "user.gitconfig").stat().st_mode) == 0o600
    process.send_signal(number)
    err = process.communicate()[1]
    assert process.returncode == 128 + number
    assert "is on the local branch" in err and "same command again" in err
    assert _push_folders(home) == []


@needs_git
def test_a_later_publish_removes_what_a_killed_one_left_and_spares_a_running_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from magpie_local_tracker import vcs

    remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    home = tmp_path / "home"
    killed = _publisher(root, remote, home, msg)
    [left] = _push_folders(home)
    killed.kill()
    killed.communicate()
    assert _push_folders(home) == [left]
    running = _publisher(root, remote, home, msg)
    [kept] = _push_folders(home)  # its start removed the killed one's
    assert kept != left
    monkeypatch.setattr(vcs, "account_home", lambda: home)
    monkeypatch.setattr(vcs, "_push_parent", _REAL_PUSH_PARENT)
    with vcs._push_folder() as other:
        assert _push_folders(home) == sorted([kept, other])
    out, err = running.communicate("\n")
    assert running.returncode == 0, err
    assert json.loads(out)["pushed"] and _push_folders(home) == []
    _assert_published(remote, repo)


@needs_git
def test_a_publish_restores_signal_handlers_and_runs_outside_the_main_thread(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from magpie_local_tracker import vcs

    remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    before = signal.getsignal(signal.SIGTERM)
    with vcs._exit_on_termination():
        assert signal.getsignal(signal.SIGTERM) != before
    assert signal.getsignal(signal.SIGTERM) == before
    ignored = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        with vcs._exit_on_termination():  # `nohup` stays in force
            assert signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
    finally:
        signal.signal(signal.SIGHUP, ignored)
    results: list[tuple[int, str]] = []
    thread = threading.Thread(target=lambda: results.append(_publish_push(root, capsys, remote, msg)))
    thread.start()
    thread.join()
    assert results == [(0, "")]


@needs_git
@pytest.mark.parametrize("folder", ["apache-magpie", "apache-magpie/local-tracker"])
@pytest.mark.parametrize("problem", ["a link", "open to others"])
def test_every_folder_above_the_push_is_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, folder: str, problem: str
) -> None:
    from magpie_local_tracker import vcs

    monkeypatch.setattr(vcs, "account_home", lambda: tmp_path)
    checked = tmp_path / ".local" / "share" / folder
    if problem == "a link":
        checked.parent.mkdir(parents=True)
        (tmp_path / "elsewhere").mkdir()
        checked.symlink_to(tmp_path / "elsewhere")
    else:
        checked.mkdir(parents=True)
        checked.chmod(0o777)
    with pytest.raises(vcs.VcsRefused, match=re.escape(repr(str(checked)))):
        _REAL_PUSH_PARENT()
    assert not (tmp_path / "elsewhere" / "local-tracker").exists() and not (checked / "push").is_dir()


@needs_git
@pytest.mark.parametrize(
    "failure", [OSError(errno.ENOSPC, "No space left on device"), ValueError("unreadable")]
)
def test_a_failure_after_the_commit_says_how_to_go_on(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    from magpie_local_tracker import vcs

    remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)

    def failing(*_args: Any) -> None:
        raise failure

    with monkeypatch.context() as patched:
        patched.setattr(vcs.WorkingCopy, "_copy_outgoing", failing)
        code, err = _publish_push(root, capsys, remote, msg)
    head = _git(repo, "rev-parse", "HEAD").strip()
    assert code == 5 and str(failure) in err
    assert f"commit {head[:12]} is on the local branch" in err and "same command again" in err
    assert _publish_push(root, capsys, remote, msg) == (0, "")
    _assert_published(remote, repo)


@needs_git
def test_a_push_the_server_rejects_is_not_called_a_moved_branch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    _git(remote, "config", "receive.maxInputSize", "1")
    code, err = _publish_push(root, capsys, remote, msg)
    assert code == 5 and "maximum allowed size" in err and "is on the local branch" in err
    assert "git fetch" not in err and "moved" not in err


@needs_git
@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_publish_stopped_while_signing_can_be_repeated(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], number: signal.Signals
) -> None:
    """git is asked to end, so that it removes its index.lock, while the signing program waits for a PIN."""
    remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    head = _git(repo, "rev-parse", "HEAD")
    home, waiting = tmp_path / "home", tmp_path / "waiting"
    signer = write(
        tmp_path / "signer",
        f"#!/bin/sh\necho $$ > '{waiting}.new'\nmv '{waiting}.new' '{waiting}'\nexec sleep 60\n",
    )
    signer.chmod(0o755)
    write(home / ".gitconfig", f"[gpg]\n\tprogram = {signer}\n")
    _git(repo, "config", "commit.gpgsign", "true")
    process = subprocess.Popen(
        [sys.executable, "-c", _PUBLISHER, str(root), str(remote), str(home), str(msg)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    while not waiting.exists():
        assert process.poll() is None, process.communicate()
        time.sleep(0.02)
    assert (repo / ".git" / "index.lock").exists()
    process.send_signal(number)
    err = process.communicate()[1]
    os.kill(int(waiting.read_text()), signal.SIGKILL)
    assert process.returncode != 0 and "is on the local branch" not in err
    assert not (repo / ".git" / "index.lock").exists() and _push_folders(home) == []
    assert _git(repo, "rev-parse", "HEAD") == head
    _git(repo, "config", "commit.gpgsign", "false")
    assert _publish_push(root, capsys, remote, msg) == (0, "")
    _assert_published(remote, repo)


@needs_git
def test_a_publish_stopped_right_after_the_commit_says_how_to_go_on(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from magpie_local_tracker import vcs

    remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    original = vcs.run_git

    def stopped(args: Any, cwd: Any, **kwargs: Any) -> Any:
        result = original(args, cwd, **kwargs)
        if "commit" in args:
            raise KeyboardInterrupt
        return result

    with monkeypatch.context() as patched:
        patched.setattr(vcs, "run_git", stopped)
        with pytest.raises(KeyboardInterrupt):
            _publish_push(root, capsys, remote, msg)
    head = _git(repo, "rev-parse", "HEAD").strip()
    err = capsys.readouterr().err
    assert f"commit {head[:12]} is on the local branch" in err and "same command again" in err
    assert _publish_push(root, capsys, remote, msg) == (0, "")
    _assert_published(remote, repo)


def test_run_git_ends_a_child_that_ignores_the_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from magpie_local_tracker import vcs

    started: list[subprocess.Popen[Any]] = []

    class Interrupted(subprocess.Popen[Any]):
        @override
        def communicate(self, *args: Any, **kwargs: Any) -> Any:
            started.append(self)
            assert self.stdout is not None
            self.stdout.readline()
            raise KeyboardInterrupt

    monkeypatch.setattr(subprocess, "Popen", Interrupted)
    monkeypatch.setattr(vcs, "_END_SECONDS", 0.2)
    program = write(tmp_path / "stubborn", "trap '' TERM\necho ready\nwhile :; do sleep 0.1; done\n")
    with pytest.raises(KeyboardInterrupt):
        vcs.run_git(["sh", str(program)], tmp_path)
    assert started[0].returncode == -signal.SIGKILL


def test_run_git_passes_large_input_and_output(tmp_path: Path) -> None:
    from magpie_local_tracker import vcs

    data = b"0123456789abcdef" * 500_000
    done = vcs.run_git(["cat"], tmp_path, text=False, stdin=data)
    assert (done.returncode, done.stdout, done.stderr) == (0, data, b"")


def test_the_push_folders_are_private_under_any_umask(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from magpie_local_tracker import vcs

    monkeypatch.setattr(vcs, "account_home", lambda: tmp_path)
    before = os.umask(0o002)
    try:
        push = _REAL_PUSH_PARENT()
    finally:
        os.umask(before)
    for folder in (push, push.parent, push.parent.parent):
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert push.parent.parent.name == "apache-magpie"


@needs_git
def test_a_git_file_naming_another_repository_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    decoy, decoy_head = _decoy_repo(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    write(root / ".git", f"gitdir: {decoy / '.git'}\n")
    code, err = _run_err(root, capsys, "publish", "--message-file", str(msg))
    assert code == 4 and "does not list this folder as its worktree" in err
    assert _git(decoy, "rev-parse", "HEAD").strip() == decoy_head


@needs_git
def test_a_git_file_naming_another_folders_worktree_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    linked = tmp_path / "linked"
    _git(repo, "worktree", "add", "-q", "-b", "side", str(linked))
    root, msg = _tracker_in(repo, tmp_path, capsys)
    write(root / ".git", (linked / ".git").read_text())
    code, err = _run_err(root, capsys, "publish", "--message-file", str(msg))
    assert code == 4 and "does not list this folder as its worktree" in err


@needs_git
def test_a_git_directory_borrowing_another_common_directory_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    decoy, decoy_head = _decoy_repo(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    write(root / ".git" / "HEAD", (decoy / ".git" / "HEAD").read_text())
    write(root / ".git" / "commondir", f"{decoy / '.git'}\n")
    code, err = _run_err(root, capsys, "publish", "--message-file", str(msg))
    assert code == 4 and "of another working copy" in err
    assert _git(decoy, "rev-parse", "HEAD").strip() == decoy_head


@needs_git
def test_publish_works_in_a_linked_worktree(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    remote, repo = _repo_with_remote(tmp_path)
    linked = tmp_path / "linked"
    _git(repo, "worktree", "add", "-q", "-b", "side", str(linked))
    _git(linked, "push", "-q", "-u", "origin", "side")
    root, msg = _tracker_in(linked, tmp_path, capsys)
    # A trailing slash on the configured URL is not a difference.
    code, out = run(
        capsys, root, "--git-push-url", f"{remote}/", "publish", "--message-file", str(msg), "--push"
    )
    assert code == 0 and out["pushed"]
    assert _git(remote, "rev-parse", "side") == _git(linked, "rev-parse", "HEAD")


@needs_git
@pytest.mark.parametrize("staged", [True, False])
def test_publish_refuses_a_repository_nested_in_the_tracker(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], staged: bool
) -> None:
    _remote, repo = _repo_with_remote(tmp_path)
    root, msg = _tracker_in(repo, tmp_path, capsys)
    decoy, decoy_head = _decoy_repo(tmp_path)
    nested = root / "x"
    decoy.rename(nested)
    marker = tmp_path / "filter-ran"
    if staged:
        _git(repo, "update-index", "--add", "--cacheinfo", f"160000,{decoy_head},security/x")
        filter_script = write(tmp_path / "filter.sh", f"#!/bin/sh\ntouch '{marker}'\ncat\n")
        filter_script.chmod(0o755)
        _git(nested, "config", "filter.mark.clean", str(filter_script))
        write(nested / ".git" / "info" / "attributes", "* filter=mark\n")
        write(nested / "other.txt", "DECOY")  # the same size: only the content tells it changed
    code, err = _run_err(root, capsys, "publish", "--message-file", str(msg))
    assert not marker.exists()
    assert code == 4 and "a Git repository of its own" in err
