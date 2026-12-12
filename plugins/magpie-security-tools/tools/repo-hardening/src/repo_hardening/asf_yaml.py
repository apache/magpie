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

"""A small YAML reader for ``.asf.yaml``, enough for the keys the API checks compare.

The package stays on the standard library, which has no YAML parser.  This
reads the block style ``.asf.yaml`` files use: nested mappings and sequences
by indentation, ``- key: value`` items, flow sequences and mappings
(``[a, b]``, ``{a: 1}``), quoted and plain scalars, comments and block scalars
(``|`` and ``>``).  Anchors, aliases, tags and several documents in one file
are not supported; such a file raises :class:`YamlError`.

Scalars follow YAML 1.1 as ``.asf.yaml`` is read: ``true``/``false``,
``yes``/``no`` and ``on``/``off`` are booleans, ``null`` and ``~`` are
``None``, whole numbers are ints, anything else is a string.

Only :func:`declared_github` is used by the checks: it returns the
``github`` keys they compare and drops the rest.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

#: The ``github`` keys the declared-versus-live comparison reads.
COMPARED_KEYS = (
    "protected_branches",
    "rulesets",
    "environments",
    "pull_requests",
    "enabled_merge_buttons",
    "dependabot_alerts",
)

_TRUE = frozenset({"true", "yes", "on"})
_FALSE = frozenset({"false", "no", "off"})
_NULL = frozenset({"null", "~", ""})
_INT = re.compile(r"^[-+]?\d+$")
_KEY = re.compile(
    r"""^(?P<key>"(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^\s"'#{}\[\],:][^:#]*?)\s*:(?:\s+(?P<rest>.*))?$"""
)
# An anchor, alias or tag where a value starts: `&name`, `*name`, `!tag`.
_NODE_PROPERTY = re.compile(r"(?:^|:\s+|^-\s+)[&*!][^\s,\]}]")
_BLOCK_SCALAR = re.compile(r"^[|>][+-]?\d*$")


class YamlError(ValueError):
    """The text is outside the YAML subset this module reads."""


@dataclass
class _Line:
    number: int
    indent: int
    text: str


def _strip_comment(line: str) -> str:
    """The line without a trailing comment; ``#`` inside quotes is kept."""
    quote: str | None = None
    for index, char in enumerate(line):
        if quote is not None:
            if char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char == "#" and (index == 0 or line[index - 1] in " \t"):
            return line[:index].rstrip()
    return line.rstrip()


def _lines(text: str) -> list[_Line]:
    lines: list[_Line] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise YamlError(f"line {number}: tab in indentation")
        stripped = _strip_comment(raw)
        if not stripped.strip():
            continue
        if stripped.strip() in ("---", "..."):
            if lines:
                raise YamlError(f"line {number}: more than one document")
            continue
        content = stripped.lstrip(" ")
        if _NODE_PROPERTY.search(content):
            raise YamlError(f"line {number}: anchors, aliases and tags are not supported")
        lines.append(_Line(number, len(stripped) - len(content), content))
    return lines


def _unquote(text: str) -> str:
    if text.startswith('"'):
        return text[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    if text.startswith("'"):
        return text[1:-1].replace("''", "'")
    return text


def scalar(text: str) -> Any:
    """One plain, quoted or flow scalar."""
    text = text.strip()
    if text[:1] in ("[", "{"):
        value, end = _flow(text, 0)
        if text[end:].strip():
            raise YamlError(f"trailing text after flow value: {text!r}")
        return value
    if text[:1] in ("'", '"'):
        if len(text) < 2 or text[-1] != text[0]:
            raise YamlError(f"unterminated quoted string: {text!r}")
        return _unquote(text)
    lowered = text.lower()
    if lowered in _TRUE:
        return True
    if lowered in _FALSE:
        return False
    if lowered in _NULL:
        return None
    if _INT.match(text):
        return int(text)
    return text


def _flow(text: str, pos: int) -> tuple[Any, int]:
    """Parse a flow sequence or mapping starting at *pos*; return it and the end position."""
    opening = text[pos]
    closing = "]" if opening == "[" else "}"
    items: list[Any] = []
    mapping: dict[str, Any] = {}
    pos += 1
    while True:
        while pos < len(text) and text[pos] in " ,":
            pos += 1
        if pos >= len(text):
            raise YamlError(f"unterminated flow value: {text!r}")
        if text[pos] == closing:
            return (items if opening == "[" else mapping), pos + 1
        token, pos = _flow_token(text, pos)
        if opening == "{":
            while pos < len(text) and text[pos] == " ":
                pos += 1
            if pos >= len(text) or text[pos] != ":":
                raise YamlError(f"flow mapping entry without a value: {text!r}")
            value, pos = _flow_token(text, pos + 1)
            mapping[str(token)] = value
        else:
            items.append(token)


def _flow_token(text: str, pos: int) -> tuple[Any, int]:
    while pos < len(text) and text[pos] == " ":
        pos += 1
    if pos < len(text) and text[pos] in "[{":
        return _flow(text, pos)
    if pos < len(text) and text[pos] in "\"'":
        quote = text[pos]
        end = pos + 1
        while end < len(text):
            if text[end] == quote:
                if quote == "'" and text[end + 1 : end + 2] == "'":
                    end += 2
                    continue
                break
            if quote == '"' and text[end] == "\\":
                end += 1
            end += 1
        return _unquote(text[pos : end + 1]), end + 1
    end = pos
    while (
        end < len(text)
        and text[end] not in ",]}"
        and not (text[end] == ":" and text[end + 1 : end + 2] in (" ", ""))
    ):
        end += 1
    return scalar(text[pos:end]), end


class _Parser:
    def __init__(self, lines: list[_Line]) -> None:
        self.lines = lines
        self.pos = 0

    def _peek(self) -> _Line | None:
        return self.lines[self.pos] if self.pos < len(self.lines) else None

    def block(self, indent: int) -> Any:
        line = self._peek()
        if line is None:
            return None
        if line.text == "-" or line.text.startswith("- "):
            return self._sequence(indent)
        return self._mapping(indent)

    def _sequence(self, indent: int) -> list[Any]:
        items: list[Any] = []
        while (
            (line := self._peek()) is not None
            and line.indent == indent
            and (line.text == "-" or line.text.startswith("- "))
        ):
            content = line.text[1:].lstrip(" ")
            if not content:
                self.pos += 1
                following = self._peek()
                items.append(
                    self.block(following.indent) if following and following.indent > indent else None
                )
                continue
            if _KEY.match(content) and content[:1] not in ("[", "{", "'", '"'):
                # `- key: value` opens a mapping whose keys sit at the content column.
                column = indent + len(line.text) - len(content)
                self.lines[self.pos] = _Line(line.number, column, content)
                items.append(self._mapping(column))
                continue
            self.pos += 1
            items.append(self._value(content, indent))
        return items

    def _mapping(self, indent: int) -> dict[str, Any]:
        mapping: dict[str, Any] = {}
        while (line := self._peek()) is not None and line.indent == indent:
            if line.text == "-" or line.text.startswith("- "):
                break
            match = _KEY.match(line.text)
            if match is None:
                raise YamlError(f"line {line.number}: expected `key: value`")
            key = _unquote(match.group("key").strip())
            rest = (match.group("rest") or "").strip()
            self.pos += 1
            following = self._peek()
            if rest:
                mapping[key] = self._value(rest, indent)
            elif following is not None and following.indent > indent:
                mapping[key] = self.block(following.indent)
            elif (
                following is not None
                and following.indent == indent
                and (following.text == "-" or following.text.startswith("- "))
            ):
                mapping[key] = self._sequence(indent)
            else:
                mapping[key] = None
        line = self._peek()
        if line is not None and line.indent > indent:
            raise YamlError(f"line {line.number}: unexpected indentation")
        return mapping

    def _value(self, text: str, indent: int) -> Any:
        """A value written after `key:` or `- `, joining a flow value that spans lines."""
        if _BLOCK_SCALAR.match(text):
            parts: list[str] = []
            while (line := self._peek()) is not None and line.indent > indent:
                parts.append(line.text)
                self.pos += 1
            return "\n".join(parts)
        if text[:1] in ("[", "{"):
            while text.count("[") + text.count("{") > text.count("]") + text.count("}"):
                line = self._peek()
                if line is None:
                    raise YamlError("unterminated flow value at end of file")
                text += " " + line.text
                self.pos += 1
        return scalar(text)


def loads(text: str) -> Any:
    """Parse *text*; raise :class:`YamlError` for what this subset does not read."""
    lines = _lines(text)
    if not lines:
        return None
    parser = _Parser(lines)
    value = parser.block(lines[0].indent)
    if parser.pos != len(lines):
        raise YamlError(f"line {lines[parser.pos].number}: unexpected content")
    return value


def declared_github(text: str) -> dict[str, Any]:
    """The compared ``github`` keys of an ``.asf.yaml`` document; other keys are dropped."""
    document = loads(text)
    if document is None:
        return {}
    if not isinstance(document, dict):
        raise YamlError("the document is not a mapping")
    github = document.get("github")
    if github is None:
        return {}
    if not isinstance(github, dict):
        raise YamlError("`github` is not a mapping")
    return {key: github[key] for key in COMPARED_KEYS if key in github}
