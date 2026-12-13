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

"""The YAML that workflow, Dependabot and hook configuration files are written in.

Standard library only, so the package needs no PyYAML.  It reads one
document of block mappings and sequences (including mappings that start on
a ``- `` line), flow collections (``[a, b]``, ``{a: b}``, also over several
lines), single- and double-quoted strings, literal and folded block scalars
(``|``, ``>``, with chomping indicators), plain multi-line scalars and
``#`` comments.

Keys stay strings, so ``on:`` is the key ``"on"``.  Values resolve
``true`` / ``false``, ``null`` / ``~`` and integers; everything else is a
string.  An alias reads as the value of its anchor (``None`` when the anchor
is unknown); tags are dropped.  A line
the subset cannot read raises :class:`YamlError` naming it, never a guess.

Two keywords of :func:`loads` read ``.asf.yaml`` the way it is written:
``yaml11=True`` also resolves ``yes`` / ``no`` / ``on`` / ``off`` (any case)
as booleans, and ``strict=True`` refuses anchors, aliases, tags and a second
document instead of reading them.

Mappings are :class:`Map` and sequences :class:`Seq`; both remember the line
each key or item started on, so a check can point at it.  A key given twice
keeps its last value, and :attr:`Map.duplicates` lists the repeats.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_INT = re.compile(r"^[-+]?\d+$")
_BLOCK_HEADER = re.compile(r"^([|>])([+-]?)(\d?)([+-]?)$")
_PROPERTY = re.compile(r"^(?:[&!][^\s]*\s*)+")
_ANCHOR = re.compile(r"&([^\s]+)")
# An anchor, alias or tag where a value or key starts: `&name`, `*name`, `!tag`.
_NODE_PROPERTY = re.compile(r"(?:^|:\s+|^-\s+)[&*!][^\s,\]}]")
_TRUE_11 = frozenset({"true", "yes", "on"})
_FALSE_11 = frozenset({"false", "no", "off"})


class YamlError(ValueError):
    """A line the subset cannot read; ``line`` counts from 1."""

    def __init__(self, line: int, message: str) -> None:
        super().__init__(f"line {line}: {message}")
        self.line = line
        self.message = message


class Map(dict[str, Any]):
    """A mapping that remembers the line of each key, and the keys given more than once."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: dict[str, int] = {}
        self.duplicates: list[tuple[str, int]] = []

    def line_of(self, key: str, default: int = 0) -> int:
        return self.lines.get(key, default)


class Seq(list[Any]):
    """A sequence that remembers the line of each item."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[int] = []

    def line_at(self, index: int, default: int = 0) -> int:
        return self.lines[index] if 0 <= index < len(self.lines) else default


@dataclass(frozen=True)
class _Line:
    number: int  # 1-based
    indent: int
    content: str  # without indentation and trailing comment


def strip_comment(raw: str) -> str:
    """*raw* without a trailing ``# comment``; a ``#`` inside quotes or a word is kept."""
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
        elif char in "\"'" and (index == 0 or raw[index - 1] in " \t[{,:-"):
            quote = char
        elif char == "#" and (index == 0 or raw[index - 1] in " \t"):
            return raw[:index].rstrip()
        index += 1
    return raw.rstrip()


def _properties(text: str) -> tuple[str | None, str]:
    """The anchor name in the leading ``&anchor`` / ``!tag`` properties of *text*, and the rest."""
    match = _PROPERTY.match(text)
    if not match:
        return None, text
    anchor = _ANCHOR.search(match.group(0))
    return (anchor.group(1) if anchor else None), text[match.end() :]


def _is_seq_item(content: str) -> bool:
    return content == "-" or content.startswith("- ")


def _split_key(content: str) -> tuple[str, str] | None:
    """``(key, rest)`` when *content* starts a mapping entry, else ``None``."""
    if content.startswith(("[", "{", "- ", "|", ">", "*")) or content == "-":
        return None
    if content.startswith(("'", '"')):
        quote = content[0]
        end = 1
        while end < len(content):
            if content[end] == "\\" and quote == '"':
                end += 2
                continue
            if content[end] == quote:
                if quote == "'" and content[end + 1 : end + 2] == "'":
                    end += 2
                    continue
                break
            end += 1
        else:
            return None
        after = content[end + 1 :].lstrip(" ")
        if not after.startswith(":") or (len(after) > 1 and after[1] not in " \t"):
            return None
        return _quoted(content[: end + 1], 0), after[1:].strip()
    index = 0
    while True:
        index = content.find(":", index)
        if index < 0:
            return None
        if index + 1 == len(content) or content[index + 1] in " \t":
            key = content[:index].rstrip()
            if not key:
                return None
            return key, content[index + 1 :].strip()
        index += 1


def _quoted(text: str, line: int) -> str:
    quote = text[0]
    if len(text) < 2 or text[-1] != quote:
        raise YamlError(line, "unterminated quoted string")
    body = text[1:-1]
    if quote == "'":
        return body.replace("''", "'")
    out: list[str] = []
    index = 0
    escapes = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", '"': '"', "\\": "\\", "/": "/", " ": " "}
    while index < len(body):
        char = body[index]
        if char == "\\" and index + 1 < len(body):
            nxt = body[index + 1]
            if nxt in escapes:
                out.append(escapes[nxt])
                index += 2
                continue
            if nxt in "xuU":
                width = {"x": 2, "u": 4, "U": 8}[nxt]
                digits = body[index + 2 : index + 2 + width]
                try:
                    out.append(chr(int(digits, 16)))
                except ValueError as exc:
                    raise YamlError(line, "bad escape in double-quoted string") from exc
                index += 2 + width
                continue
        out.append(char)
        index += 1
    return "".join(out)


def resolve(text: str, yaml11: bool = False) -> Any:
    """A plain scalar as a value: bool, ``None``, int or the string itself.

    With *yaml11*, booleans and nulls match in any case and ``yes`` / ``no`` /
    ``on`` / ``off`` are booleans too.
    """
    if yaml11:
        lowered = text.lower()
        if lowered in _TRUE_11:
            return True
        if lowered in _FALSE_11:
            return False
        if lowered in ("", "~", "null"):
            return None
    if text in ("true", "True", "TRUE"):
        return True
    if text in ("false", "False", "FALSE"):
        return False
    if text in ("", "~", "null", "Null", "NULL"):
        return None
    if _INT.match(text):
        return int(text)
    return text


class _Flow:
    """A flow collection or scalar on one logical line."""

    def __init__(self, text: str, line: int, yaml11: bool = False) -> None:
        self.text = text
        self.pos = 0
        self.line = line
        self.yaml11 = yaml11

    def _ws(self) -> None:
        while self.pos < len(self.text) and self.text[self.pos] in " \t\n":
            self.pos += 1

    def _peek(self) -> str:
        return self.text[self.pos] if self.pos < len(self.text) else ""

    def parse(self) -> Any:
        value = self._value()
        self._ws()
        if self.pos != len(self.text):
            raise YamlError(self.line, f"unexpected text after flow value: {self.text[self.pos :][:20]!r}")
        return value

    def _value(self) -> Any:
        self._ws()
        char = self._peek()
        if char == "[":
            return self._seq()
        if char == "{":
            return self._map()
        if char in "'\"":
            return self._string()
        return resolve(self._plain(), self.yaml11)

    def _string(self) -> str:
        quote = self.text[self.pos]
        end = self.pos + 1
        while end < len(self.text):
            if self.text[end] == "\\" and quote == '"':
                end += 2
                continue
            if self.text[end] == quote:
                if quote == "'" and self.text[end + 1 : end + 2] == "'":
                    end += 2
                    continue
                break
            end += 1
        if end >= len(self.text):
            raise YamlError(self.line, "unterminated quoted string")
        value = _quoted(self.text[self.pos : end + 1], self.line)
        self.pos = end + 1
        return value

    def _plain(self) -> str:
        start = self.pos
        while self.pos < len(self.text):
            char = self.text[self.pos]
            if char in ",[]{}":
                break
            if char == ":" and self.text[self.pos + 1 : self.pos + 2] in ("", " ", ",", "]", "}"):
                break
            self.pos += 1
        return self.text[start : self.pos].strip()

    def _seq(self) -> Seq:
        seq = Seq()
        self.pos += 1
        while True:
            self._ws()
            if self._peek() == "]":
                self.pos += 1
                return seq
            if not self._peek():
                raise YamlError(self.line, "unterminated flow sequence")
            seq.append(self._value())
            seq.lines.append(self.line)
            self._ws()
            if self._peek() == ",":
                self.pos += 1
            elif self._peek() != "]":
                raise YamlError(self.line, "expected ',' or ']' in flow sequence")

    def _map(self) -> Map:
        mapping = Map()
        self.pos += 1
        while True:
            self._ws()
            if self._peek() == "}":
                self.pos += 1
                return mapping
            if not self._peek():
                raise YamlError(self.line, "unterminated flow mapping")
            key = self._value()
            self._ws()
            value: Any = None
            if self._peek() == ":":
                self.pos += 1
                self._ws()
                if self._peek() not in (",", "}"):
                    value = self._value()
            mapping[str(key)] = value
            mapping.lines[str(key)] = self.line
            self._ws()
            if self._peek() == ",":
                self.pos += 1
            elif self._peek() != "}":
                raise YamlError(self.line, "expected ',' or '}' in flow mapping")


class _Parser:
    def __init__(self, text: str, yaml11: bool = False, strict: bool = False) -> None:
        self.raw = text.splitlines()
        self.pos = 0
        self.override: _Line | None = None
        self.started = False
        self.anchors: dict[str, Any] = {}
        self.yaml11 = yaml11
        self.strict = strict

    # -- line access ---------------------------------------------------------

    def peek(self) -> _Line | None:
        if self.override is not None:
            return self.override
        while self.pos < len(self.raw):
            raw = self.raw[self.pos]
            stripped = raw.strip()
            if not stripped or stripped.startswith("#"):
                self.pos += 1
                continue
            if raw.startswith(("---", "...")) and (len(raw) == 3 or raw[3] in " \t"):
                if self.started and self.strict:
                    raise YamlError(self.pos + 1, "more than one document")
                if self.started or raw.startswith("..."):
                    self.pos = len(self.raw)
                    return None
                rest = strip_comment(raw[3:]).strip()
                if rest:
                    raise YamlError(self.pos + 1, "content on the document start line")
                self.pos += 1
                continue
            indent = len(raw) - len(raw.lstrip(" "))
            if raw[indent : indent + 1] == "\t":
                raise YamlError(self.pos + 1, "tab in indentation")
            self.started = True
            content = strip_comment(raw[indent:])
            if self.strict and _NODE_PROPERTY.search(content):
                raise YamlError(self.pos + 1, "anchors, aliases and tags are not supported")
            return _Line(self.pos + 1, indent, content)
        return None

    def advance(self) -> None:
        self.override = None
        self.pos += 1

    # -- blocks --------------------------------------------------------------

    def block(self, indent: int) -> Any:
        line = self.peek()
        assert line is not None
        if _is_seq_item(line.content):
            return self.seq(indent)
        return self.mapping(indent)

    def seq(self, indent: int) -> Seq:
        seq = Seq()
        while (line := self.peek()) is not None and line.indent == indent and _is_seq_item(line.content):
            rest = line.content[1:]
            anchor, stripped = _properties(rest.lstrip(" "))
            seq.lines.append(line.number)
            if not stripped:
                self.advance()
                nxt = self.peek()
                item = self.block(nxt.indent) if nxt is not None and nxt.indent > indent else None
            else:
                item_indent = indent + 1 + (len(rest) - len(rest.lstrip(" ")))
                if _is_seq_item(stripped) or _split_key(stripped) is not None:
                    self.override = _Line(line.number, item_indent, stripped)
                    item = self.block(item_indent)
                else:
                    item = self.value(stripped, line, indent)
            seq.append(self._anchor(anchor, item))
        line = self.peek()
        if line is not None and line.indent > indent:
            raise YamlError(line.number, "unexpected indentation")
        return seq

    def mapping(self, indent: int) -> Map:
        mapping = Map()
        while (line := self.peek()) is not None and line.indent == indent:
            if _is_seq_item(line.content):
                break
            if line.content.startswith("? "):
                raise YamlError(line.number, "complex mapping keys are not supported")
            split = _split_key(line.content)
            if split is None:
                raise YamlError(line.number, "expected a 'key: value' line")
            key, rest = split
            anchor, rest = _properties(rest)
            if key in mapping.lines:
                mapping.duplicates.append((key, line.number))
            mapping.lines[key] = line.number
            if rest:
                mapping[key] = self._anchor(anchor, self.value(rest, line, indent))
                continue
            self.advance()
            nxt = self.peek()
            if nxt is not None and nxt.indent > indent:
                value = self.block(nxt.indent)
            elif nxt is not None and nxt.indent == indent and _is_seq_item(nxt.content):
                value = self.seq(indent)
            else:
                value = None
            mapping[key] = self._anchor(anchor, value)
        line = self.peek()
        if line is not None and line.indent > indent:
            raise YamlError(line.number, "unexpected indentation")
        return mapping

    def _anchor(self, name: str | None, value: Any) -> Any:
        if name:
            self.anchors[name] = value
        return value

    # -- inline values -------------------------------------------------------

    def value(self, rest: str, line: _Line, parent_indent: int) -> Any:
        """The value that starts as *rest* on *line*; consumes the lines it spans."""
        if rest.startswith("*"):
            self.advance()
            return self.anchors.get(rest[1:].strip())
        header = _BLOCK_HEADER.match(rest)
        if header:
            self.advance()
            return self._block_scalar(header, parent_indent)
        if rest[0] in "[{":
            return self._flow(rest, line)
        if rest[0] in "'\"":
            return self._quoted_value(rest, line)
        self.advance()
        parts = [rest]
        while (nxt := self.peek()) is not None and nxt.indent > parent_indent:
            if _split_key(nxt.content) is not None or _is_seq_item(nxt.content):
                raise YamlError(nxt.number, "a mapping or sequence cannot continue a plain scalar")
            parts.append(nxt.content)
            self.advance()
        return resolve(" ".join(parts), self.yaml11)

    def _block_scalar(self, header: re.Match[str], parent_indent: int) -> str:
        style = header.group(1)
        chomp = header.group(2) or header.group(4)
        explicit = header.group(3)
        lines: list[str] = []
        block_indent = parent_indent + int(explicit) if explicit else None
        while self.pos < len(self.raw):
            raw = self.raw[self.pos]
            if not raw.strip():
                lines.append("")
                self.pos += 1
                continue
            indent = len(raw) - len(raw.lstrip(" "))
            if block_indent is None:
                if indent <= parent_indent:
                    break
                block_indent = indent
            if indent < block_indent:
                break
            lines.append(raw[block_indent:])
            self.pos += 1
        trailing = 0
        while lines and lines[-1] == "":
            lines.pop()
            trailing += 1
        if not lines:
            return ""
        body = "\n".join(lines) if style == "|" else _fold(lines)
        if chomp == "-":
            return body
        if chomp == "+":
            return body + "\n" * (trailing + 1)
        return body + "\n"

    def _flow(self, rest: str, line: _Line) -> Any:
        text = rest
        self.advance()
        while _depth(text) > 0:
            if self.pos >= len(self.raw):
                raise YamlError(line.number, "unterminated flow collection")
            text += " " + strip_comment(self.raw[self.pos]).strip()
            self.pos += 1
        return _Flow(text, line.number, self.yaml11).parse()

    def _quoted_value(self, rest: str, line: _Line) -> str:
        quote = rest[0]
        text = rest
        self.advance()
        while not _closed(text, quote):
            if self.pos >= len(self.raw):
                raise YamlError(line.number, "unterminated quoted string")
            text += " " + self.raw[self.pos].strip()
            self.pos += 1
        end = _closing_index(text, quote)
        tail = text[end + 1 :].strip()
        if tail:
            raise YamlError(line.number, "unexpected text after quoted string")
        return _quoted(text[: end + 1], line.number)


def _fold(lines: list[str]) -> str:
    """The lines of a folded (``>``) block scalar: text lines joined by spaces."""
    out = ""
    previous = "start"
    for item in lines:
        if not item:
            out += "\n"
            previous = "blank"
        elif item.startswith((" ", "\t")):
            out += ("\n" if previous in ("text", "more") else "") + item
            previous = "more"
        else:
            out += {"text": " ", "more": "\n"}.get(previous, "") + item
            previous = "text"
    return out


def _closing_index(text: str, quote: str) -> int:
    index = 1
    while index < len(text):
        if text[index] == "\\" and quote == '"':
            index += 2
            continue
        if text[index] == quote:
            if quote == "'" and text[index + 1 : index + 2] == "'":
                index += 2
                continue
            return index
        index += 1
    return -1


def _closed(text: str, quote: str) -> bool:
    return _closing_index(text, quote) > 0


def _depth(text: str) -> int:
    depth = 0
    quote = ""
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\" and quote == '"':
                index += 2
                continue
            if char == quote:
                quote = ""
        elif char in "'\"" and (index == 0 or text[index - 1] in " \t[{,:"):
            quote = char
        elif char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
        index += 1
    return depth


def loads(text: str, *, yaml11: bool = False, strict: bool = False) -> Any:
    """The first document of *text*; ``None`` for an empty one.

    *yaml11* resolves YAML 1.1 booleans; *strict* refuses anchors, aliases,
    tags and a second document.
    """
    parser = _Parser(text, yaml11, strict)
    first = parser.peek()
    if first is None:
        return None
    if first.indent != 0:
        raise YamlError(first.number, "the document must start at column 0")
    if first.content.startswith(("? ", ": ")):
        raise YamlError(first.number, "complex mapping keys are not supported")
    split = _split_key(first.content)
    if _is_seq_item(first.content) or split is not None:
        value = parser.block(0)
    else:
        value = parser.value(first.content, first, -1)
    leftover = parser.peek()
    if leftover is not None:
        raise YamlError(leftover.number, "unexpected content")
    return value
