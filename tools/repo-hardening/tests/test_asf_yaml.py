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

"""Tests for the small YAML reader used for the declared ``.asf.yaml`` state."""

import pytest

from repo_hardening.asf_yaml import YamlError, declared_github, loads, scalar


def test_scalars_follow_yaml_1_1() -> None:
    assert scalar("true") is True
    assert scalar("Yes") is True
    assert scalar("off") is False
    assert scalar("~") is None
    assert scalar("15") == 15
    assert scalar("'it''s'") == "it's"
    assert scalar('"a # b"') == "a # b"
    assert scalar("[a, 'b c', 3]") == ["a", "b c", 3]
    assert scalar("{type: User, id: alice}") == {"type": "User", "id": "alice"}


def test_nested_mappings_sequences_and_comments() -> None:
    text = """\
---
# top comment
github:
  features:
    issues: true   # trailing comment
  rulesets:
    - name: main
      target: branch
      conditions:
        ref_name:
          include: ["~DEFAULT_BRANCH"]
          exclude: []
      rules:
      - type: deletion
      - type: pull_request
        parameters:
          required_approving_review_count: 1
    - plain item
  description: |
    Several lines
    of text
  homepage: https://example.org/a#b
"""
    doc = loads(text)
    github = doc["github"]
    assert github["features"] == {"issues": True}
    assert github["rulesets"][0]["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH"]
    assert github["rulesets"][0]["rules"][1]["parameters"]["required_approving_review_count"] == 1
    assert github["rulesets"][1] == "plain item"
    assert github["description"] == "Several lines\nof text"
    assert github["homepage"] == "https://example.org/a#b"


def test_flow_value_spanning_lines() -> None:
    assert loads("contexts: [\n  ci,\n  lint\n]\n") == {"contexts": ["ci", "lint"]}


def test_declared_github_keeps_only_compared_keys() -> None:
    text = "github:\n  description: x\n  dependabot_alerts: true\n  environments:\n    pypi:\n      wait_timer: 0\nnotifications:\n  commits: c@example.org\n"
    assert declared_github(text) == {"dependabot_alerts": True, "environments": {"pypi": {"wait_timer": 0}}}
    assert declared_github("") == {}
    assert declared_github("notifications:\n  commits: x\n") == {}


@pytest.mark.parametrize(
    "text",
    [
        "a: &anchor 1\nb: *anchor\n",
        "a: !tag 1\n",
        "a: 1\n---\nb: 2\n",
        "a:\n\tb: 1\n",
        "a: [1, 2\n",
        "a: 1\n    b: 2\n",
        "- 1\n- [\n",
    ],
)
def test_unsupported_or_broken_yaml_is_refused(text: str) -> None:
    with pytest.raises(YamlError):
        loads(text)


def test_non_mapping_github_is_refused() -> None:
    with pytest.raises(YamlError):
        declared_github("github: [1]\n")
