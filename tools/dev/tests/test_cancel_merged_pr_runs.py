# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""Run the step of `cancel-merged-pr-runs.yml` against a fake `gh`."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest

_WORKFLOW = Path(__file__).resolve().parents[3] / ".github/workflows/cancel-merged-pr-runs.yml"
_SHARED = "a" * 40
_MERGED = "b" * 40
_PUSHED = "c" * 40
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
    wanted = args[args.index("--state") + 1]
    if wanted == state["fail"]:
        sys.exit("listing failed")
    project([{"number": n, "headRefOid": sha} for n, sha in state[wanted]])
elif args[1].endswith("/pulls"):
    project([{"number": n, "merged_at": "2027-01-01T00:00:00Z", "head": {"sha": sha}}
             for n, sha in state["merged"]])
elif "/actions/runs?head_sha=" in args[1]:
    sha = args[1].split("head_sha=")[1].split("&")[0]
    project({"workflow_runs": state["runs"].get(sha, [])})
else:
    with open(os.environ["FAKE_CANCELS"], "a") as out:
        out.write(args[-1].split("/")[-2] + "\\n")
"""
# GNU `date -d`, which the runner has and macOS does not.
_FAKE_DATE = "#!/bin/sh\necho 2027-01-01T00:00:00Z\n"

pytestmark = pytest.mark.skipif(
    not (shutil.which("jq") and shutil.which("bash")), reason="needs bash and jq, as on the runner"
)


def _run_of(run_id: int, **fields: str) -> dict[str, object]:
    return {"id": run_id, "name": "CI", "event": "pull_request", "status": "in_progress", **fields}


def _cancelled(
    tmp_path: Path,
    event: str,
    merged: list[tuple[int, str]],
    opened: list[tuple[int, str]],
    runs: dict[str, list[dict[str, object]]],
    fail: str = "",
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run the step; the ids of the runs it cancelled."""
    script = dedent(_WORKFLOW.read_text(encoding="utf-8").split("        run: |\n", 1)[1])
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, text in (("gh", _FAKE_GH.replace("{python}", sys.executable)), ("date", _FAKE_DATE)):
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)
    state, cancels = tmp_path / "state.json", tmp_path / "cancels"
    state.write_text(json.dumps({"merged": merged, "open": opened, "runs": runs, "fail": fail}))
    cancels.touch()
    done = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
        env={
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "REPO": "apache/magpie",
            "EVENT": event,
            "PUSHED_SHA": _PUSHED,
            "LOOKBACK_HOURS": "6",
            "FAKE_STATE": str(state),
            "FAKE_CANCELS": str(cancels),
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    return done, cancels.read_text().split()


@pytest.mark.parametrize("event", ["push", "schedule"])
def test_a_commit_an_open_pull_request_still_has_is_left_alone(tmp_path: Path, event: str) -> None:
    """A release branch fast-forwarded to a merged PR's head can itself be the
    head of an open promotion PR: same commit, and its checks still gate."""
    done, cancelled = _cancelled(
        tmp_path,
        event,
        merged=[(1, _SHARED), (2, _MERGED)],
        opened=[(3, _SHARED)],
        runs={_SHARED: [_run_of(10)], _MERGED: [_run_of(20)]},
    )
    assert done.returncode == 0, done.stderr
    assert cancelled == ["20"]
    assert "PR #1: an open pull request has the same head; skipped" in done.stdout


def test_only_active_pull_request_runs_are_cancelled(tmp_path: Path) -> None:
    runs = [
        _run_of(10),
        _run_of(11, status="completed"),
        _run_of(12, event="push"),
        _run_of(13, name="Labeler signal"),
        _run_of(14, status="queued"),
    ]
    done, cancelled = _cancelled(tmp_path, "schedule", [(2, _MERGED)], [], {_MERGED: runs})
    assert done.returncode == 0, done.stderr
    assert cancelled == ["10", "14"]


def test_nothing_is_cancelled_when_open_pull_requests_cannot_be_listed(tmp_path: Path) -> None:
    done, cancelled = _cancelled(
        tmp_path, "schedule", [(2, _MERGED)], [], {_MERGED: [_run_of(20)]}, fail="open"
    )
    assert done.returncode != 0
    assert cancelled == []
