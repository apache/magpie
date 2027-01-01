# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""Run the status step of `fast-forward-only.yml` against a fake `gh`."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest

_WORKFLOWS = Path(__file__).resolve().parents[3] / ".github/workflows"
_WORKFLOW = _WORKFLOWS / "fast-forward-only.yml"
_SHA = "a" * 40
_OTHER = "b" * 40
_FAKE_GH = """\
#!{python} -I
import json, os, subprocess, sys
args = sys.argv[1:]
state = json.load(open(os.environ["FAKE_STATE"]))
def project(value):
    jq = args[args.index("--jq") + 1]
    sys.stdout.write(subprocess.run(["jq", "-r", jq], input=json.dumps(value), text=True,
                                    stdout=subprocess.PIPE, check=True).stdout)
if args[:2] == ["pr", "list"]:
    project(state["prs"])
elif args[1].endswith("/statuses?per_page=100"):
    project(state["statuses"])
else:
    with open(os.environ["FAKE_POSTS"], "a") as out:
        out.write(json.dumps(args) + "\\n")
"""

pytestmark = pytest.mark.skipif(
    not (shutil.which("jq") and shutil.which("bash")), reason="needs bash and jq, as on the runner"
)


def _pr(base: str, head: str, sha: str = _SHA) -> dict[str, str]:
    return {"baseRefName": base, "headRefName": head, "headRefOid": sha}


def _post(
    tmp_path: Path, prs: list[dict[str, str]], event_sha: str = _SHA, current: str | None = None
) -> tuple[subprocess.CompletedProcess[str], list[dict[str, str]]]:
    """Run the step; the statuses it posted, each as its path and fields."""
    text = _WORKFLOW.read_text(encoding="utf-8")
    script = dedent(text.split("        run: |\n", 1)[1])
    fake = tmp_path / "bin" / "gh"
    fake.parent.mkdir()
    fake.write_text(_FAKE_GH.replace("{python}", sys.executable))
    fake.chmod(0o755)
    state, posts = tmp_path / "state.json", tmp_path / "posts"
    statuses = [{"context": "fast-forward-only", "state": current}] if current else []
    state.write_text(
        json.dumps({"prs": prs, "statuses": [{"context": "rat", "state": "success"}, *statuses]})
    )
    posts.touch()
    done = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
        env={
            "PATH": f"{fake.parent}:{os.environ['PATH']}",
            "REPO": "apache/magpie",
            "HEAD_SHA": event_sha,
            "DOCS_URL": "https://example.invalid/docs",
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
            "FAKE_STATE": str(state),
            "FAKE_POSTS": str(posts),
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    found = []
    for line in posts.read_text().splitlines():
        args = json.loads(line)
        fields = dict(arg.split("=", 1) for arg in args if re.match(r"[a-z_]+=", arg))
        found.append({"path": args[1], **fields})
    return done, found


@pytest.mark.parametrize(
    ("base", "head"),
    [("v0-9-test", "backport-sync-0.9.0"), ("v0-9-stable", "v0-9-test"), ("v10-12-stable", "anything")],
)
def test_a_fast_forward_pull_request_stays_pending_and_says_why(tmp_path: Path, base: str, head: str) -> None:
    done, posts = _post(tmp_path, [_pr(base, head)])
    assert done.returncode == 0, done.stderr
    assert [(p["path"], p["context"], p["state"]) for p in posts] == [
        (f"repos/apache/magpie/statuses/{_SHA}", "fast-forward-only", "pending")
    ]
    assert "fast-forward" in posts[0]["description"]
    assert "squash" in posts[0]["description"]


@pytest.mark.parametrize(
    "head", ["backport-0123456789-v0-9-test", "release-prepare-0.9.0", "my-backport-sync-fix"]
)
def test_any_other_pull_request_to_a_test_branch_passes(tmp_path: Path, head: str) -> None:
    done, posts = _post(tmp_path, [_pr("v0-9-test", head)])
    assert done.returncode == 0, done.stderr
    assert [p["state"] for p in posts] == ["success"]


def test_a_pull_request_to_another_branch_gets_no_status(tmp_path: Path) -> None:
    done, posts = _post(tmp_path, [_pr("main", "backport-sync-skill"), _pr("v0-9-test-old", "x")])
    assert done.returncode == 0, done.stderr
    assert posts == []


def test_one_commit_in_two_pull_requests_is_pending_when_either_is_fast_forward_only(tmp_path: Path) -> None:
    done, posts = _post(tmp_path, [_pr("v0-9-test", "fix"), _pr("v0-9-stable", "v0-9-test")])
    assert done.returncode == 0, done.stderr
    assert [p["state"] for p in posts] == ["pending"]


@pytest.mark.parametrize("current", ["pending", "success"])
def test_a_status_already_right_is_not_posted_again(tmp_path: Path, current: str) -> None:
    head = "backport-sync-0.9.0" if current == "pending" else "fix"
    done, posts = _post(tmp_path, [_pr("v0-9-test", head)], current=current)
    assert done.returncode == 0, done.stderr
    assert posts == []


def test_a_closed_pull_request_clears_its_pending_status(tmp_path: Path) -> None:
    """The commit is the branch's tip by then, and would show as unfinished for good."""
    done, posts = _post(tmp_path, [], current="pending")
    assert done.returncode == 0, done.stderr
    assert [p["state"] for p in posts] == ["success"]


def test_an_event_handles_its_own_commit_and_a_scheduled_pass_every_one(tmp_path: Path) -> None:
    prs = [_pr("v0-9-test", "fix"), _pr("v0-9-stable", "v0-9-test", _OTHER)]
    (tmp_path / "one").mkdir()
    (tmp_path / "all").mkdir()
    assert [p["path"][-40:] for p in _post(tmp_path / "one", prs)[1]] == [_SHA]
    assert sorted(p["path"][-40:] for p in _post(tmp_path / "all", prs, event_sha="")[1]) == [_SHA, _OTHER]


def test_a_head_that_is_no_commit_id_fails(tmp_path: Path) -> None:
    done, posts = _post(tmp_path, [], event_sha="$(id)")
    assert done.returncode != 0
    assert posts == []


def test_descriptions_fit_githubs_limit() -> None:
    found = re.findall(r'description="([^"]+)"', _WORKFLOW.read_text(encoding="utf-8"))
    assert found
    assert all(len(text) <= 140 for text in found)


def test_a_workflow_opened_pull_request_gets_the_status_too() -> None:
    """`GITHUB_TOKEN` pull requests start no signal, so `dispatch-pr-ci.yml` posts it for them."""
    text = (_WORKFLOWS / "dispatch-pr-ci.yml").read_text(encoding="utf-8")
    assert "context=fast-forward-only" in text
