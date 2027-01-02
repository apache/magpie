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

`plugins/magpie-security/hooks/public-surface-corpus.md` describes the layout and the fields.
"""

import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
CORPUS = REPO_ROOT / "plugins" / "magpie-security" / "hooks" / "public-surface-corpus.ts"
PREFIX = "export default "
HEADER = "// SPDX-License-Identifier: Apache-2.0"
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
    """The cases of a corpus file, or ValueError when the file is anything but the fixed layout."""
    header, blank, rest = text.partition("\n\n")
    lines = header.split("\n")
    if not blank or lines[0] != HEADER or not all(line.startswith("//") for line in lines):
        raise ValueError("the file must start with the license comment block and one empty line")
    if not rest.startswith(PREFIX) or not rest.endswith("\n"):
        raise ValueError(f"the license block must be followed by `{PREFIX.strip()}` and the array")
    cases = json.loads(
        rest[len(PREFIX) : -1].removesuffix(";"),
        object_pairs_hook=_unique_keys,
        parse_constant=_refuse_constant,
    )
    if not isinstance(cases, list) or not cases:
        raise ValueError("the corpus must be a non-empty JSON array")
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
        assert _is_str_map(files), name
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


VALID_BODY = 'export default [\n  {"name": "a", "command": "git status", "expect": {"blocked": false}}\n];\n'
SINGLE_QUOTED = VALID_BODY.replace('"a"', "'a'")
TRAILING_COMMA = VALID_BODY.replace("}}", "}},")
COMMENTED = VALID_BODY.replace("[", "[ // a case", 1)
DUPLICATE_KEY = VALID_BODY.replace('"command": "git status"', '"command": "git status", "command": "git log"')


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_the_layout_check_refuses_non_json_constants(constant: str) -> None:
    with pytest.raises(ValueError, match="not strict JSON"):
        parse_corpus(f"{HEADER}\n\n{VALID_BODY.replace('false', constant)}")


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(f"{HEADER}\n\n{VALID_BODY}", id="with-semicolon"),
        pytest.param(f"{HEADER}\n//\n// More.\n\n{VALID_BODY.replace('];', ']')}", id="without-semicolon"),
    ],
)
def test_the_layout_check_accepts_the_documented_layout(text: str) -> None:
    assert parse_corpus(text)[0]["name"] == "a"


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(VALID_BODY, id="no-license-block"),
        pytest.param(f"{HEADER}\n{VALID_BODY}", id="no-empty-line"),
        pytest.param(f"{HEADER}\n\n\n{VALID_BODY}", id="two-empty-lines"),
        pytest.param(f"{HEADER}\n\nconst x = 1;\n{VALID_BODY}", id="other-code"),
        pytest.param(f"{HEADER}\n\n{TRAILING_COMMA}", id="trailing-comma"),
        pytest.param(f"{HEADER}\n\n{COMMENTED}", id="comment"),
        pytest.param(f"{HEADER}\n\n{SINGLE_QUOTED}", id="single-quotes"),
        pytest.param(f"{HEADER}\n\n{VALID_BODY}export const y = 1;\n", id="code-after"),
        pytest.param(f"{HEADER}\n\nexport default [];\n", id="empty-array"),
        pytest.param(f"{HEADER}\n\n{DUPLICATE_KEY}", id="duplicate-key"),
    ],
)
def test_the_layout_check_refuses_anything_else(text: str) -> None:
    with pytest.raises(ValueError):
        parse_corpus(text)
