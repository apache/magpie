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
"""The YAML subset the `hardening` block is written in, and how it is found in markdown.

Stdlib only, so the package needs no PyYAML.
Supported: block mappings, block sequences of scalars or nested blocks,
flow lists `[a, b]` and flow mappings `{a: b}` (nested), single- and
double-quoted strings, `#` comments, `null` / `~`, `true` / `false` and
integers.  Everything else is a plain string: dates stay `"2027-06-30"`,
and the caller parses them.  Anchors, tags, block scalars (`|`, `>`),
multi-document streams and mappings inside a `- ` item are refused with
an error naming the line, never guessed at.
"""

import re
from dataclasses import dataclass
from typing import Any

_INT = re.compile(r"^[-+]?\d+$")
_FENCE_OPEN = re.compile(r"^(```|~~~)\s*(yaml|yml)\s*$", re.IGNORECASE)


class YamlError(ValueError):
    """A line the subset cannot read; `line` counts from 1 in the text given."""

    def __init__(self, line: int, message: str) -> None:
        super().__init__(f"line {line}: {message}")
        self.line = line
        self.message = message


@dataclass(frozen=True)
class _Line:
    number: int
    indent: int
    text: str


# --------------------------------------------------------------------------- lexing


def _strip_comment(raw: str) -> str:
    """`raw` without a trailing `# comment`; a `#` inside quotes or a word is kept."""
    quote = ""
    index = 0
    while index < len(raw):
        char = raw[index]
        if quote:
            if char == "\\" and quote == '"':
                index += 2
                continue
            if char == quote:
                if quote == "'" and raw[index + 1 : index + 2] == "'":
                    index += 2
                    continue
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "#" and (index == 0 or raw[index - 1] in " \t"):
            return raw[:index].rstrip()
        index += 1
    return raw.rstrip()


def _lines(text: str, first_line: int = 1) -> list[_Line]:
    found: list[_Line] = []
    for offset, raw in enumerate(text.splitlines()):
        number = first_line + offset
        body = _strip_comment(raw)
        if not body.strip():
            continue
        lead = body[: len(body) - len(body.lstrip())]
        if "\t" in lead:
            raise YamlError(number, "indent with spaces, not tabs")
        stripped = body.strip()
        if stripped in {"---", "..."}:
            raise YamlError(number, "one YAML document only; remove the document marker")
        if stripped[0] in "&*!|>" or re.search(r":\s+[&*!|>]", stripped):
            raise YamlError(number, "anchors, aliases, tags and block scalars are not supported")
        found.append(_Line(number, len(lead), stripped))
    return found


# --------------------------------------------------------------------------- scalars and flow


def _unquote(token: str, line: int) -> str:
    quote = token[0]
    if len(token) < 2 or token[-1] != quote:
        raise YamlError(line, f"unterminated quoted string: {token}")
    body = token[1:-1]
    if quote == "'":
        return body.replace("''", "'")
    out: list[str] = []
    index = 0
    escapes = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "/": "/"}
    while index < len(body):
        char = body[index]
        if char == "\\":
            nxt = body[index + 1 : index + 2]
            if nxt not in escapes:
                raise YamlError(line, f"unsupported escape \\{nxt} in {token}")
            out.append(escapes[nxt])
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def scalar(token: str, line: int = 0) -> Any:
    """One plain or quoted scalar: `null`, a bool, an int, or a string."""
    value = token.strip()
    if value and value[0] in "\"'":
        return _unquote(value, line)
    if value in {"", "~", "null", "Null", "NULL"}:
        return None
    if value in {"true", "True", "TRUE"}:
        return True
    if value in {"false", "False", "FALSE"}:
        return False
    if _INT.match(value):
        return int(value)
    return value


class _Flow:
    """A recursive-descent reader for one flow value (`[…]`, `{…}` or a scalar)."""

    def __init__(self, text: str, line: int) -> None:
        self.text = text
        self.pos = 0
        self.line = line

    def _skip(self) -> None:
        while self.pos < len(self.text) and self.text[self.pos] in " \t":
            self.pos += 1

    def _peek(self) -> str:
        self._skip()
        return self.text[self.pos : self.pos + 1]

    def _expect(self, char: str) -> None:
        if self._peek() != char:
            raise YamlError(self.line, f"expected '{char}' in {self.text}")
        self.pos += 1

    def _token(self, stops: str) -> str:
        self._skip()
        start = self.pos
        if self.pos < len(self.text) and self.text[self.pos] in "\"'":
            quote = self.text[self.pos]
            self.pos += 1
            while self.pos < len(self.text):
                char = self.text[self.pos]
                if char == "\\" and quote == '"':
                    self.pos += 2
                    continue
                if char == quote:
                    if quote == "'" and self.text[self.pos + 1 : self.pos + 2] == "'":
                        self.pos += 2
                        continue
                    self.pos += 1
                    return self.text[start : self.pos]
                self.pos += 1
            raise YamlError(self.line, f"unterminated quoted string in {self.text}")
        while self.pos < len(self.text) and self.text[self.pos] not in stops:
            if self.text[self.pos] == ":" and ":" in stops and self.text[self.pos + 1 : self.pos + 2] in {" ", ""}:
                break
            self.pos += 1
        return self.text[start : self.pos].strip()

    def value(self, stops: str = "") -> Any:
        head = self._peek()
        if head == "[":
            return self._list()
        if head == "{":
            return self._mapping()
        return scalar(self._token(stops), self.line)

    def _list(self) -> list[Any]:
        self._expect("[")
        items: list[Any] = []
        if self._peek() == "]":
            self.pos += 1
            return items
        while True:
            items.append(self.value(",]"))
            head = self._peek()
            self.pos += 1
            if head == "]":
                return items
            if head != ",":
                raise YamlError(self.line, f"expected ',' or ']' in {self.text}")

    def _mapping(self) -> dict[str, Any]:
        self._expect("{")
        found: dict[str, Any] = {}
        if self._peek() == "}":
            self.pos += 1
            return found
        while True:
            key = scalar(self._token(":,}"), self.line)
            if not isinstance(key, str) or not key:
                raise YamlError(self.line, f"a mapping key must be a non-empty string in {self.text}")
            self._expect(":")
            if key in found:
                raise YamlError(self.line, f"duplicate key '{key}'")
            found[key] = self.value(",}")
            head = self._peek()
            self.pos += 1
            if head == "}":
                return found
            if head != ",":
                raise YamlError(self.line, f"expected ',' or '}}' in {self.text}")

    def whole(self) -> Any:
        result = self.value()
        if self._peek():
            raise YamlError(self.line, f"unexpected text after the value: {self.text[self.pos :]}")
        return result


def _inline(text: str, line: int) -> Any:
    return _Flow(text, line).whole()


# --------------------------------------------------------------------------- blocks


def _split_key(text: str, line: int) -> tuple[str, str] | None:
    """`key: rest` → (`key`, `rest`); `None` when `text` is not a mapping entry."""
    quote = ""
    for index, char in enumerate(text):
        if quote:
            if char == quote:
                quote = ""
            continue
        if char in "\"'" and index == 0:
            quote = char
            continue
        if char in "[{" and index == 0:
            return None
        if char == ":" and text[index + 1 : index + 2] in {" ", ""}:
            key = scalar(text[:index], line)
            if not isinstance(key, str | int) or key == "":
                raise YamlError(line, f"a mapping key must be a non-empty string: {text}")
            return str(key), text[index + 1 :].strip()
    return None


def _is_item(text: str) -> bool:
    return text == "-" or text.startswith("- ")


def _block(lines: list[_Line], index: int, indent: int) -> tuple[Any, int]:
    if _is_item(lines[index].text):
        return _sequence(lines, index, indent)
    return _mapping(lines, index, indent)


def _child(lines: list[_Line], index: int, parent: _Line, allow_same_indent_list: bool) -> tuple[Any, int]:
    """The nested block after `parent`, or `None` when nothing is nested under it."""
    if index < len(lines):
        nxt = lines[index]
        if nxt.indent > parent.indent:
            return _block(lines, index, nxt.indent)
        if allow_same_indent_list and nxt.indent == parent.indent and _is_item(nxt.text):
            return _sequence(lines, index, nxt.indent)
    return None, index


def _mapping(lines: list[_Line], index: int, indent: int) -> tuple[dict[str, Any], int]:
    found: dict[str, Any] = {}
    while index < len(lines):
        line = lines[index]
        if line.indent < indent:
            break
        if line.indent > indent:
            raise YamlError(line.number, "unexpected indentation")
        if _is_item(line.text):
            break
        split = _split_key(line.text, line.number)
        if split is None:
            raise YamlError(line.number, f"expected 'key: value', got: {line.text}")
        key, rest = split
        if key in found:
            raise YamlError(line.number, f"duplicate key '{key}'")
        index += 1
        if rest:
            found[key] = _inline(rest, line.number)
        else:
            found[key], index = _child(lines, index, line, allow_same_indent_list=True)
    return found, index


def _sequence(lines: list[_Line], index: int, indent: int) -> tuple[list[Any], int]:
    items: list[Any] = []
    while index < len(lines):
        line = lines[index]
        if line.indent < indent or (line.indent == indent and not _is_item(line.text)):
            break
        if line.indent > indent:
            raise YamlError(line.number, "unexpected indentation")
        rest = line.text[1:].strip()
        index += 1
        if not rest:
            value, index = _child(lines, index, line, allow_same_indent_list=False)
            items.append(value)
            continue
        if _split_key(rest, line.number) is not None:
            raise YamlError(line.number, "a mapping inside a '- ' item is not supported; use a flow mapping {key: value}")
        items.append(_inline(rest, line.number))
    return items, index


def loads(text: str, first_line: int = 1) -> Any:
    """Parse `text`; line numbers in errors start at `first_line`."""
    lines = _lines(text, first_line)
    if not lines:
        return None
    if len(lines) == 1 and _split_key(lines[0].text, lines[0].number) is None and not _is_item(lines[0].text):
        return _inline(lines[0].text, lines[0].number)
    value, index = _block(lines, 0, lines[0].indent)
    if index < len(lines):
        raise YamlError(lines[index].number, "unexpected indentation")
    return value


# --------------------------------------------------------------------------- markdown


@dataclass(frozen=True)
class Fence:
    """One fenced YAML block: its body and the file line its first body line sits on."""

    body: str
    first_line: int


def yaml_fences(markdown: str) -> list[Fence]:
    """Every top-level ```yaml fence; blockquoted and HTML-commented examples are skipped."""
    fences: list[Fence] = []
    lines = markdown.splitlines()
    in_comment = False
    index = 0
    while index < len(lines):
        line = lines[index]
        if in_comment:
            in_comment = "-->" not in line
            index += 1
            continue
        if "<!--" in line and "-->" not in line.split("<!--", 1)[1]:
            in_comment = True
            index += 1
            continue
        match = _FENCE_OPEN.match(line)
        if not match:
            index += 1
            continue
        marker = match.group(1)
        body: list[str] = []
        start = index + 2
        index += 1
        while index < len(lines) and lines[index].strip() != marker:
            body.append(lines[index])
            index += 1
        fences.append(Fence("\n".join(body), start))
        index += 1
    return fences


def subtree(fence: Fence, path: tuple[str, ...]) -> Fence | None:
    """The lines of `path` (for example `("repo_health", "hardening")`) inside `fence`, header line included.

    Each key in `path` is looked up among the direct children of the
    previous one, by indentation, so the rest of the fence (other
    families' settings) is never parsed.  `None` when the path is absent.
    """
    raw = fence.body.splitlines()
    start, end, parent_indent = 0, len(raw), -1
    found_at = -1
    for key in path:
        found_at = -1
        child_indent: int | None = None
        pattern = re.compile(rf"^(\s*)(?:{re.escape(key)}|\"{re.escape(key)}\"|'{re.escape(key)}'):(\s.*)?$")
        for offset in range(start, end):
            body = _strip_comment(raw[offset])
            if not body.strip():
                continue
            indent = len(body) - len(body.lstrip())
            if indent <= parent_indent:
                break
            if child_indent is None:
                child_indent = indent
            if indent != child_indent:
                continue
            if pattern.match(body):
                found_at = offset
                break
        if found_at < 0 or child_indent is None:
            return None
        parent_indent = child_indent
        start = found_at + 1
        end = len(raw)
        for offset in range(start, len(raw)):
            body = _strip_comment(raw[offset])
            if body.strip() and len(body) - len(body.lstrip()) <= parent_indent:
                end = offset
                break
    return Fence("\n".join(raw[found_at:end]), fence.first_line + found_at)
