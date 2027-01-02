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

"""The public-surface scrub corpus keeps its fixed layout, so any harness can read it.

`tools/agent-guard/tests/public-surface-corpus.md` describes the layout and the fields.
"""

import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
CORPUS = REPO_ROOT / "tools" / "agent-guard" / "tests" / "public-surface-corpus.json"
# A gh lookup's key is its argv joined with spaces; a git one adds ` @ ` and the absolute
# directory it ran in, or `(session directory)` when the command names none.
LOOKUP_KEY = re.compile(r"gh \S.*|git \S.* @ (/.*|\(session directory\))")


def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for key, _ in pairs:
        (duplicates if key in seen else seen).add(key)
    if duplicates:
        raise ValueError(f"duplicate JSON keys: {sorted(duplicates)}")
    return dict(pairs)


def _refuse_constant(name: str) -> object:
    raise ValueError(f"`{name}` is not strict JSON")


def parse_corpus(text: str) -> list:
    """The cases of a corpus file, or ValueError when the file is anything but the fixed layout:
    a strict JSON array, written with two-space indentation, non-ASCII as is, and a final newline."""
    cases = json.loads(text, object_pairs_hook=_unique_keys, parse_constant=_refuse_constant)
    if not isinstance(cases, list) or not cases:
        raise ValueError("the corpus must be a non-empty JSON array")
    if text != json.dumps(cases, indent=2, ensure_ascii=False) + "\n":
        raise ValueError(
            "the corpus must be written as `json.dumps(cases, indent=2, ensure_ascii=False)` and a newline"
        )
    return cases


def _is_str_map(value: object) -> bool:
    return isinstance(value, dict) and all(
        isinstance(k, str) and isinstance(v, str) for k, v in value.items()
    )


def _is_term_list(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(t, str) and t for t in value)


def test_the_corpus_is_strict_json_in_its_fixed_layout() -> None:
    parse_corpus(CORPUS.read_text(encoding="utf-8"))


def check_cases(cases: list) -> None:
    """Fails with AssertionError on any case whose fields are not the documented ones."""
    for case in cases:
        assert isinstance(case, dict), case
        name = case.get("name")
        assert isinstance(name, str) and name.strip(), case
        assert set(case) <= {"name", "command", "cwd", "env", "files", "lookups", "expect"}, name
        assert isinstance(case.get("command"), str) and case["command"], name
        assert isinstance(case.get("cwd", "/"), str) and case.get("cwd", "/").startswith("/"), name
        env = case.get("env", {})
        assert _is_str_map(env) and all(env), name
        files = case.get("files", {})
        # A null file exists but cannot be read (a FIFO, a device, a larger file).
        assert isinstance(files, dict) and all(
            isinstance(path, str) and (text is None or isinstance(text, str)) for path, text in files.items()
        ), name
        # `~` is not expanded for a file read, so such a path names nothing.
        assert not any(path.startswith("~") for path in files), name
        lookups = case.get("lookups", {})
        assert _is_str_map(lookups), name
        assert all(LOOKUP_KEY.fullmatch(key) for key in lookups), name
        expect = case.get("expect")
        assert isinstance(expect, dict) and set(expect) <= {"blocked", "terms", "exactTerms"}, name
        assert isinstance(expect.get("blocked"), bool), name
        assert not {"terms", "exactTerms"} <= set(expect), name
        assert _is_term_list(expect.get("terms", [])), name
        exact = expect.get("exactTerms", [])
        assert _is_term_list(exact) and len(exact) == len(set(exact)), name
    names = [case["name"] for case in cases]
    assert len(names) == len(set(names)), "case names must be unique"


def test_every_case_has_only_the_documented_fields() -> None:
    check_cases(parse_corpus(CORPUS.read_text(encoding="utf-8")))


VALID_CASE = {
    "name": "a",
    "command": "git commit -m x",
    "cwd": "/p",
    "env": {"HOME": "/home/x"},
    "files": {"/p/msg.txt": "x", "/p/fifo": None},
    "lookups": {
        "git show HEAD:.apache-magpie-overrides/project.md @ /p": "x",
        "git remote -v @ (session directory)": "x",
        "gh api repos/org/proj-s --jq .visibility": "private\n",
    },
    "expect": {"blocked": True, "exactTerms": ["CVE id"]},
}


def test_the_field_check_accepts_a_documented_case() -> None:
    check_cases([VALID_CASE])


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"name": " "}, id="blank-name"),
        pytest.param({"name": ["a"]}, id="non-string-name"),
        pytest.param({"cwd": ""}, id="empty-cwd"),
        pytest.param({"cwd": "p"}, id="relative-cwd"),
        pytest.param({"env": {"": "x"}}, id="empty-env-name"),
        pytest.param({"files": {"~/.config/apache-magpie/user.md": "x"}}, id="home-path"),
        pytest.param({"files": {"/p/msg.txt": 1}}, id="non-string-file"),
        pytest.param({"lookups": {"git remote -v @ p": "x"}}, id="relative-git-directory"),
        pytest.param({"lookups": {"git remote -v": "x"}}, id="git-key-without-directory"),
        pytest.param({"lookups": {"gh api x": 1}}, id="non-string-answer"),
        pytest.param(
            {"expect": {"blocked": True, "exactTerms": ["CVE id", "CVE id"]}}, id="repeated-exact-term"
        ),
        pytest.param(
            {"expect": {"blocked": True, "terms": ["CVE id"], "exactTerms": ["CVE id"]}},
            id="terms-and-exact-terms",
        ),
        pytest.param({"expect": {"blocked": "yes"}}, id="non-bool-blocked"),
        pytest.param({"other": 1}, id="unknown-field"),
    ],
)
def test_the_field_check_refuses_anything_else(change: dict) -> None:
    with pytest.raises(AssertionError):
        check_cases([{**VALID_CASE, **change}])


@pytest.mark.parametrize("case", [None, 1, "invalid", []])
def test_the_field_check_refuses_non_object_cases(case: object) -> None:
    with pytest.raises(AssertionError):
        check_cases([case])


def test_the_field_check_refuses_repeated_names() -> None:
    with pytest.raises(AssertionError, match="unique"):
        check_cases([VALID_CASE, VALID_CASE])


VALID = '[\n  {\n    "name": "a",\n    "command": "git status",\n    "expect": {\n      "blocked": false\n    }\n  }\n]\n'


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_the_layout_check_refuses_non_json_constants(constant: str) -> None:
    with pytest.raises(ValueError, match="not strict JSON"):
        parse_corpus(VALID.replace("false", constant))


@pytest.mark.parametrize(
    ("text", "name"),
    [
        pytest.param(VALID, "a", id="ascii"),
        pytest.param(VALID.replace('"a"', '"café"'), "café", id="unescaped-non-ascii"),
    ],
)
def test_the_layout_check_accepts_the_documented_layout(text: str, name: str) -> None:
    assert parse_corpus(text)[0]["name"] == name


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(VALID.replace("}\n]", "},\n]"), id="trailing-comma"),
        pytest.param(VALID.replace("[", "[ // a case", 1), id="comment"),
        pytest.param(VALID.replace('"a"', "'a'"), id="single-quotes"),
        pytest.param(VALID.replace("false", "NaN"), id="non-strict-constant"),
        pytest.param(VALID.rstrip("\n"), id="no-final-newline"),
        pytest.param(VALID.replace("  ", "    "), id="other-indentation"),
        pytest.param("export default " + VALID, id="code-around"),
        pytest.param("[]\n", id="empty-array"),
        pytest.param('{"name": "a"}\n', id="not-an-array"),
        pytest.param(
            VALID.replace('"command": "git status"', '"command": "git status",\n    "command": "git log"'),
            id="duplicate-key",
        ),
    ],
)
def test_the_layout_check_refuses_anything_else(text: str) -> None:
    with pytest.raises(ValueError):
        parse_corpus(text)
