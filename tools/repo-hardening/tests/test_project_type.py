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
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from repo_hardening.project_type import (
    ACTIVE_AUTHORS,
    ACTIVE_COMMITS,
    TARGET_LEVEL,
    TYPES,
    Activity,
    infer,
    read_activity,
    run,
)
from repo_hardening.repo_files import Repo

NOW = datetime(2026, 12, 17, tzinfo=UTC)
QUIET = Activity(known=True, commits=3, authors=1, tags=0)
BUSY = Activity(known=True, commits=ACTIVE_COMMITS, authors=1, tags=0)


def _repo(tmp_path: Path, **workflows: str) -> Repo:
    folder = tmp_path / ".github" / "workflows"
    folder.mkdir(parents=True)
    for name, text in workflows.items():
        (folder / f"{name}.yml").write_text(text, encoding="utf-8")
    return Repo(tmp_path)


TEST_ONLY = """\
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pytest
"""

PYPI = """\
on: release
jobs:
  publish:
    runs-on: ubuntu-latest
    environment: pypi
    steps:
      - uses: actions/checkout@v4
      - run: python -m build
      - uses: pypa/gh-action-pypi-publish@release/v1
"""

MAVEN = """\
on: push
jobs:
  snapshot:
    runs-on: ubuntu-latest
    steps:
      - run: ./mvnw -B deploy -DskipTests
"""

AWS = """\
on: push
jobs:
  sync:
    runs-on: ubuntu-latest
    permissions:
      id-token: write
    steps:
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: arn:aws:iam::123456789012:role/ci
"""

SELF_HOSTED = """\
on: push
jobs:
  build:
    runs-on: [self-hosted, linux]
    steps:
      - run: make
"""


def test_every_type_suggests_a_level_from_essential_to_advanced():
    assert set(TARGET_LEVEL) == set(TYPES)
    assert sorted(TARGET_LEVEL.values()) == [2, 3, 4, 4]


def test_test_only_ci_with_little_activity_is_quiet(tmp_path):
    inference = infer(_repo(tmp_path, ci=TEST_ONLY), QUIET)
    assert inference.project_type == "quiet"
    assert inference.target_level == 2


@pytest.mark.parametrize(
    "activity",
    [
        BUSY,
        Activity(known=True, commits=1, authors=ACTIVE_AUTHORS, tags=0),
        Activity(known=True, commits=1, authors=1, tags=1),
    ],
)
def test_recent_commits_authors_or_tags_make_it_active(tmp_path, activity):
    assert infer(_repo(tmp_path, ci=TEST_ONLY), activity).project_type == "active"


def test_unknown_activity_is_assumed_active_and_says_why(tmp_path):
    inference = infer(_repo(tmp_path, ci=TEST_ONLY), Activity(known=False, reason="the checkout is shallow"))
    assert inference.project_type == "active"
    assert any("shallow" in note for note in inference.notes)


@pytest.mark.parametrize(
    "step",
    [
        "- uses: docker/login-action@v3\n        with:\n          username: ci",
        "- uses: stefanzweifel/git-auto-commit-action@v5",
    ],
)
def test_registry_login_or_committing_back_is_not_publishing(tmp_path, step):
    workflow = TEST_ONLY.replace("- run: pytest", step)
    assert infer(_repo(tmp_path, ci=workflow), QUIET).project_type == "quiet"


@pytest.mark.parametrize("text", ["[]", '"x"', '{"ok": true, "config": []}'])
def test_command_refuses_a_config_of_the_wrong_shape(tmp_path, text):
    _repo(tmp_path, ci=TEST_ONLY)
    config = tmp_path / "config.json"
    config.write_text(text, encoding="utf-8")
    result, code = run(["--repo", str(tmp_path), "--config", str(config)])
    assert code == 1
    assert result["ok"] is False
    assert "repo-health-config hardening" in result["errors"][0]


@pytest.mark.parametrize("workflow", [PYPI, MAVEN])
def test_publishing_from_ci_is_publishing_whatever_the_activity(tmp_path, workflow):
    inference = infer(_repo(tmp_path, release=workflow), QUIET)
    assert inference.project_type == "publishing"
    assert inference.signals["publishing"]
    assert inference.signals["publishing"][0].startswith(".github/workflows/release.yml:")


def test_docker_build_without_push_is_not_publishing(tmp_path):
    workflow = TEST_ONLY.replace(
        "- run: pytest", "- uses: docker/build-push-action@v6\n        with:\n          push: false"
    )
    assert infer(_repo(tmp_path, ci=workflow), QUIET).project_type == "quiet"


@pytest.mark.parametrize("workflow", [AWS, SELF_HOSTED])
def test_cloud_login_or_self_hosted_runners_is_infrastructure(tmp_path, workflow):
    inference = infer(_repo(tmp_path, ci=workflow, release=PYPI), QUIET)
    assert inference.project_type == "infrastructure"
    assert inference.target_level == 4


def test_a_configured_cloud_provider_is_infrastructure(tmp_path):
    config = {"config": {"cloud": {"aws": {"sso_profile": "x"}, "gcp": None, "azure": None}}}
    inference = infer(_repo(tmp_path, ci=TEST_ONLY), QUIET, config)
    assert inference.project_type == "infrastructure"
    assert any("aws" in line for line in inference.signals["cloud"])


def test_activity_outside_a_git_checkout_is_unknown(tmp_path):
    activity = read_activity(tmp_path, NOW)
    assert not activity.known
    assert activity.reason


def test_activity_counts_commits_authors_and_tags_of_the_last_year(tmp_path):
    def git(*args: str, when: str = "2026-12-01T12:00:00", email: str = "a@example.org") -> None:
        env = {"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when, "PATH": "/usr/bin:/bin:/usr/local/bin"}
        subprocess.run(
            [
                "git",
                "-c",
                f"user.email={email}",
                "-c",
                "user.name=t",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "tag.gpgsign=false",
                *args,
            ],
            cwd=tmp_path,
            check=True,
            capture_output=True,
            env=env,
        )

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "old", when="2024-01-01T12:00:00")
    git("commit", "-q", "--allow-empty", "-m", "one")
    git("commit", "-q", "--allow-empty", "-m", "two", email="b@example.org")
    git("tag", "-a", "v1", "-m", "v1")
    activity = read_activity(tmp_path, NOW)
    assert (activity.known, activity.commits, activity.authors, activity.tags) == (True, 2, 2, 1)


def test_command_prints_the_type_its_evidence_and_the_guidance(tmp_path, capsys):
    _repo(tmp_path, release=PYPI)
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"ok": True, "config": {"project_type": "quiet", "cloud": {}}}), encoding="utf-8"
    )
    out = tmp_path / "type.json"
    result, code = run(["--repo", str(tmp_path), "--config", str(config), "--out", str(out)])
    assert code == 0
    assert result["project_type"] == "publishing"
    assert result["target_level"] == "advanced"
    assert result["recorded"] == "quiet"
    assert result["differs_from_recorded"] is True
    assert [level["name"] for level in result["guidance"]["levels"]] == [
        "critical",
        "essential",
        "standard",
        "advanced",
        "exemplary",
    ]
    assert json.loads(out.read_text(encoding="utf-8")) == result
