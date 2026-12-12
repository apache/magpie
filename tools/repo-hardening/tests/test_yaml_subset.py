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

"""Tests for the YAML subset the file checks read workflows with."""

import pytest

from repo_hardening.yaml_subset import Map, Seq, YamlError, loads, strip_comment

WORKFLOW = """\
# A comment
name: CI
on:
  push:
    branches: [main, "release/*"]
  pull_request:
permissions: {}
env: &common
  A: "1"
jobs:
  build:
    runs-on: ubuntu-24.04
    if: >-
      github.repository == 'example/project' &&
      github.event_name == 'push'
    env: *common
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683  # v4.2.2
        with:
          persist-credentials: false
      - name: Script
        run: |
          echo "# not a comment"
          echo two

      - run: echo 'it''s' # trailing comment
      -
        name: Empty first line
      - - nested
        - list
"""


def test_parses_a_workflow():
    data = loads(WORKFLOW)
    assert isinstance(data, Map)
    assert data["on"] == {"push": {"branches": ["main", "release/*"]}, "pull_request": None}
    assert data["permissions"] == {}
    job = data["jobs"]["build"]
    assert job["if"] == "github.repository == 'example/project' && github.event_name == 'push'"
    assert job["env"] == {"A": "1"}
    steps = job["steps"]
    assert isinstance(steps, Seq)
    assert steps[0]["with"]["persist-credentials"] is False
    assert steps[1]["run"] == 'echo "# not a comment"\necho two\n'
    assert steps[2]["run"] == "echo 'it''s'"
    assert steps[3] == {"name": "Empty first line"}
    assert steps[4] == ["nested", "list"]


def test_lines_are_remembered():
    data = loads(WORKFLOW)
    assert data.line_of("permissions") == 7
    steps = data["jobs"]["build"]["steps"]
    assert steps.line_at(0) == 18
    assert steps[0].line_of("uses") == 18
    assert steps[1].line_of("run") == 22


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "a: true\nb: False\nc: ~\nd: 12\ne: 1.5\nf: 'yes'\n",
            {"a": True, "b": False, "c": None, "d": 12, "e": "1.5", "f": "yes"},
        ),
        ("on: push\n", {"on": "push"}),
        ('"quoted key": 1\n', {"quoted key": 1}),
        ("k: {a: 1, b: [x, 'y, z']}\n", {"k": {"a": 1, "b": ["x", "y, z"]}}),
        ("k: [\n  a,\n  b,\n]\n", {"k": ["a", "b"]}),
        ('k: "line\\none"\n', {"k": "line\none"}),
        ("k: 'it''s'\n", {"k": "it's"}),
        ("k: plain\n  continued\n", {"k": "plain continued"}),
        ("k: |+\n  a\n\n", {"k": "a\n\n"}),
        ("k: >\n  a\n  b\n\n  c\n", {"k": "a b\nc\n"}),
        ("k:\n- a\n- b\n", {"k": ["a", "b"]}),
        ("url: https://example.org/x#y\n", {"url": "https://example.org/x#y"}),
        ("---\nk: v\n...\n", {"k": "v"}),
        ("", None),
    ],
)
def test_scalars_and_collections(text, expected):
    assert loads(text) == expected


def test_duplicate_keys_are_listed():
    data = loads("a: 1\nb: 2\na: 3\n")
    assert data["a"] == 3
    assert data.duplicates == [("a", 3)]


@pytest.mark.parametrize(
    "text",
    [
        "a:\n\tb: 1\n",
        "a: 1\n  b: 2\n",
        "a: 'open\n",
        "a: [1, 2\n",
        "? complex\n: value\n",
        "  indented: start\n",
        "a: 1\njust text\n",
        "- 1\n- [\n",
    ],
)
def test_unreadable_lines_raise(text):
    with pytest.raises(YamlError) as info:
        loads(text)
    assert info.value.line >= 1


def test_yaml11_resolves_more_booleans():
    text = "a: Yes\nb: off\nc: [on, NO, 'yes']\nd: TRUE\ne: Null\n"
    assert loads(text) == {"a": "Yes", "b": "off", "c": ["on", "NO", "yes"], "d": True, "e": None}
    assert loads(text, yaml11=True) == {
        "a": True,
        "b": False,
        "c": [True, False, "yes"],
        "d": True,
        "e": None,
    }


def test_strict_reads_the_plain_subset():
    assert loads("---\na: [x, y]\nb:\n  - c: 1\n", strict=True) == {"a": ["x", "y"], "b": [{"c": 1}]}


@pytest.mark.parametrize(
    "text",
    [
        "a: &anchor 1\nb: *anchor\n",
        "a: !tag 1\n",
        "- &item x\n",
        "a: 1\n---\nb: 2\n",
        "a: 1\n...\n",
    ],
)
def test_strict_refuses_anchors_aliases_tags_and_documents(text):
    loads(text)
    with pytest.raises(YamlError):
        loads(text, strict=True)


def test_strip_comment_keeps_hashes_in_words_and_quotes():
    assert strip_comment("a: b # c") == "a: b"
    assert strip_comment("a: b#c") == "a: b#c"
    assert strip_comment("a: 'b # c'") == "a: 'b # c'"
    assert strip_comment("a: don't # c") == "a: don't"
