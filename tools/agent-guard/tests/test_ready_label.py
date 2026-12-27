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

"""The ready-label guard over every command that labels a pull request."""

import json
import os
from pathlib import Path

import pytest

import agent_guard

GUARDS = Path(__file__).resolve().parents[3] / "plugins/magpie-pr-management/skills/pr-triage/guards"
READY = "ready for maintainer review"
# In both repositories: pull request 5 has runs awaiting approval, 6 has none, 7 is an issue.
PENDING = {"o/r": {"5": "2", "6": "0"}, "other/r": {"5": "0", "6": "2"}}


@pytest.fixture(autouse=True)
def _github(monkeypatch):
    for name in [name for name in os.environ if name.startswith("MAGPIE_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("MAGPIE_GUARD_DIRS", str(GUARDS))

    def run(args, cwd=None):
        if args[:3] == ["gh", "repo", "view"]:
            return "o/r"
        if args[:3] == ["gh", "pr", "view"] and "headRefOid" in args:
            number, repo = args[3], args[args.index("--repo") + 1].lower()
            return f"{repo}#{number}" if number in PENDING.get(repo, {}) else None
        if args[:2] == ["gh", "api"] and "/actions/runs" in args[2]:
            repo, _, number = args[2].partition("head_sha=")[2].partition("&")[0].partition("#")
            return PENDING[repo][number]
        if args[:2] == ["gh", "api"] and "/issues/" in args[2]:
            return "false" if args[2].endswith("/7") else "true"
        return None

    monkeypatch.setattr(agent_guard, "_run", run)


def reason_for(command, cwd=None):
    reason = agent_guard.dispatch(command, cwd=cwd)
    assert reason is None or "agent-guard[mark-ready]" in reason, reason
    return reason


@pytest.mark.parametrize(
    "command",
    [
        f"gh pr edit 5 -R o/r --add-label '{READY}'",
        f"gh pr edit 5 -R o/r --add-label 2>/dev/null '{READY}'",
        # the URL names the repository `gh` writes to, not the checkout
        f"gh pr edit https://github.com/other/r/pull/6 --add-label '{READY}'",
        f"gh pr edit https://github.com/o/r/pull/5/files --repo o/r --add-label '{READY}'",
        f"gh issue edit 5 -R o/r --add-label '{READY}'",
        f"gh issue edit 5 --add-label '{READY}'",
        f"gh issue edit '#5' -R o/r --add-label '{READY}'",
        f"gh issue edit 7 6 5 -R o/r --add-label '{READY}'",
        f"gh issue edit https://github.com/other/r/pull/6 --add-label '{READY}'",
        f"gh api repos/o/r/issues/5/labels -f 'labels[]={READY}'",
        f"gh api -X PUT /repos/o/r/issues/5/labels -f 'labels[]=bug' -f 'labels[]={READY.upper()}'",
        f"gh api repos/{{owner}}/{{repo}}/issues/5/labels -f 'labels[]={READY}'",
        f"gh api https://api.github.com/repos/o/r/issues/5/labels -f 'labels[]={READY}'",
        f"gh api repos/o/r/issues/5/label%73 -f 'labels[]={READY}'",
        f"gh api -X PATCH repos/o/r/issues/5 -f 'labels[]={READY}'",
    ],
)
def test_a_label_on_a_head_with_pending_runs_is_refused(command):
    reason = reason_for(command)
    assert reason and "awaiting approval" in reason


@pytest.mark.parametrize("payload", [[READY], {"labels": ["bug", READY]}])
def test_labels_in_an_input_file_are_read(tmp_path, payload):
    (tmp_path / "labels.json").write_text(json.dumps(payload), encoding="utf-8")
    reason = reason_for("gh api repos/o/r/issues/5/labels --input labels.json", str(tmp_path))
    assert reason and "awaiting approval" in reason
    assert reason_for("gh api repos/o/r/issues/6/labels --input labels.json", str(tmp_path)) is None


@pytest.mark.parametrize(
    ("command", "why"),
    [
        (f"gh pr edit https://github.com/other/r/pull/5 --repo o/r --add-label '{READY}'", "in `--repo`"),
        (f"gh issue edit https://github.com/o/r/pull/6 -R other/r --add-label '{READY}'", "in `--repo`"),
        (f"gh pr edit https://git.example.org/o/r/pull/6 --add-label '{READY}'", "resolve the repository"),
        (f'gh issue edit "$n" -R o/r --add-label "{READY}"', "which pull request"),
        (f'gh api "repos/o/r/issues/$n/labels" -f "labels[]={READY}"', "which pull request"),
        (f'gh api "repos/$repo/issues/6/labels" -f "labels[]={READY}"', "resolve the repository"),
        (f'gh api "$endpoint" -f "labels[]={READY}"', "resolve the repository"),
        (f"gh api repositories/12/issues/6/labels -f 'labels[]={READY}'", "resolve the repository"),
    ],
)
def test_a_target_that_is_not_certain_is_refused(command, why):
    reason = reason_for(command)
    assert reason and why in reason


@pytest.mark.parametrize(
    "command",
    [
        f"gh pr edit 6 -R o/r --add-label '{READY}'",
        f"gh pr edit https://github.com/o/r/pull/6 --add-label '{READY}'",
        f"gh pr edit https://github.com/other/r/pull/5 --add-label '{READY}'",
        f"gh pr edit https://github.com/O/R/pull/6 --repo o/r --add-label '{READY}'",
        f"gh pr edit https://github.com/o/r/pull/6 --repo github.com/o/r --add-label '{READY}'",
        f"gh issue edit 7 6 -R o/r --add-label '{READY}'",
        f"gh issue edit 7 -R o/r --type Bug --add-label '{READY}'",
        "gh issue edit 5 -R o/r --add-label bug",
        f"gh issue edit 5 -R o/r --remove-label '{READY}'",
        f"gh api repos/o/r/issues/6/labels -f 'labels[]={READY}'",
        f"gh api repos/o/r/issues/7/labels -f 'labels[]={READY}'",
        "gh api repos/o/r/issues/5/labels -f 'labels[]=bug'",
        "gh api repos/o/r/issues/5/labels",
        "gh api -X DELETE repos/o/r/issues/5/labels/ready%20for%20maintainer%20review",
        f"gh api repos/o/r/labels -f name='{READY}'",
        f"gh api repos/o/r/issues/5/comments -f body='{READY}'",
        f"gh api -X PATCH repos/o/r/issues/5 -f body='This is {READY}.'",
        f"MAGPIE_ALLOW_MARK_READY=1 gh issue edit 5 -R o/r --add-label '{READY}'",
        f"MAGPIE_ALLOW_MARK_READY=1 gh api repos/o/r/issues/5/labels -f 'labels[]={READY}'",
    ],
)
def test_plain_forms_pass(command):
    assert reason_for(command) is None
