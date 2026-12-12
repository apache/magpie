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
"""The YAML subset and how the block is found in markdown."""

import pytest

from repo_health_config.yamlish import Fence, YamlError, loads, subtree, yaml_fences


def test_nested_mappings_scalars_and_comments() -> None:
    text = """\
a:
  b: 1          # a number
  c: "x # y"    # the hash inside quotes stays
  d: 'it''s'
  e: true
  f: ~
  g: 2027-06-30
  h: plain words
"""
    assert loads(text) == {"a": {"b": 1, "c": "x # y", "d": "it's", "e": True, "f": None, "g": "2027-06-30", "h": "plain words"}}


def test_flow_lists_and_mappings_nest() -> None:
    assert loads('x: {plan: "cloud-plan", apply: cloud-apply, n: [1, "two", []]}') == {"x": {"plan": "cloud-plan", "apply": "cloud-apply", "n": [1, "two", []]}}
    assert loads("x: []\ny: {}") == {"x": [], "y": {}}


def test_urls_keep_their_colons() -> None:
    assert loads("s: [s3://bucket/a, https://x.blob.core.windows.net/c]\nu: https://example.org/p") == {
        "s": ["s3://bucket/a", "https://x.blob.core.windows.net/c"],
        "u": "https://example.org/p",
    }


def test_block_sequences_at_deeper_and_same_indent() -> None:
    assert loads("a:\n  - one\n  - 2\nb:\n- three\n") == {"a": ["one", 2], "b": ["three"]}


def test_key_with_nothing_nested_is_null() -> None:
    assert loads("a:\nb: 1") == {"a": None, "b": 1}


def test_double_quoted_escapes() -> None:
    assert loads(r'a: "q\"uote\\ \n"') == {"a": 'q"uote\\ \n'}


@pytest.mark.parametrize(
    ("text", "line", "words"),
    [
        ("a: 1\na: 2", 2, "duplicate key 'a'"),
        ("a:\n\tb: 1", 2, "tabs"),
        ("a: &anchor 1", 1, "anchors"),
        ("a: |\n  text", 1, "block scalars"),
        ("---\na: 1", 1, "one YAML document"),
        ("a: 1\n   b: 2", 2, "unexpected indentation"),
        ("a:\n  - k: v", 2, "mapping inside a '- ' item"),
        ("a: [1, 2", 1, "expected ',' or ']'"),
        ("a: {b 1}", 1, "expected ':'"),
        ('a: "open', 1, "unterminated"),
        ("a: [1] x", 1, "unexpected text"),
        ("just words\nmore", 1, "expected 'key: value'"),
        (r'a: "\q"', 1, "unsupported escape"),
    ],
)
def test_unsupported_or_broken_yaml_names_the_line(text: str, line: int, words: str) -> None:
    with pytest.raises(YamlError) as caught:
        loads(text)
    assert caught.value.line == line
    assert words in caught.value.message


def test_line_numbers_are_offset_by_first_line() -> None:
    with pytest.raises(YamlError) as caught:
        loads("a: 1\na: 2", first_line=40)
    assert caught.value.line == 41


def test_fences_skip_html_comments_and_other_languages() -> None:
    markdown = "<!--\n```yaml\nhidden: 1\n```\n-->\n```json\n{}\n```\ntext\n```yaml\nshown: 1\n```\n"
    fences = yaml_fences(markdown)
    assert fences == [Fence("shown: 1", 11)]


def test_subtree_reads_only_the_named_branch() -> None:
    body = """\
repo_health:
  other:
    hardening: not-this-one
    broken: [unclosed
  hardening:   # here
    share_state: true
    opt_out:
      H-BR-08: {reason: x}
  after: 1
top: 2
"""
    part = subtree(Fence(body, 10), ("repo_health", "hardening"))
    assert part is not None
    assert part.first_line == 14
    assert loads(part.body, part.first_line) == {"hardening": {"share_state": True, "opt_out": {"H-BR-08": {"reason": "x"}}}}


def test_subtree_absent_and_inline_forms() -> None:
    assert subtree(Fence("repo_health:\n  ci: {}\n", 1), ("repo_health", "hardening")) is None
    assert subtree(Fence("other:\n  hardening: {}\n", 1), ("repo_health", "hardening")) is None
    part = subtree(Fence("repo_health:\n  hardening: {share_state: true}\n", 1), ("repo_health", "hardening"))
    assert part is not None
    assert loads(part.body) == {"hardening": {"share_state": True}}
