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
"""Read `board-sync.toml`: which boards to keep in step, and by which columns and lanes."""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+")


class ConfigError(ValueError):
    """The configuration cannot be used; the message names the board and key."""


@dataclass(frozen=True)
class Status:
    """The columns of a board, by the part they play."""

    field: str
    waiting: tuple[str, ...]
    in_progress: str
    in_review: str
    done: str
    keep: tuple[str, ...]

    def columns(self) -> set[str]:
        return {*self.waiting, self.in_progress, self.in_review, self.done, *self.keep}


@dataclass(frozen=True)
class Swimlane:
    """A single-select field filled from the labels that share a prefix."""

    field: str
    label_prefix: str
    strip_prefix: bool
    order: tuple[str, ...]
    add_options: bool

    def option(self, name: str) -> str:
        return name if self.strip_prefix else self.label_prefix + name


@dataclass(frozen=True)
class Board:
    number: int
    issues: bool
    pull_requests: bool
    milestone: str | None
    archive_closed: bool
    status: Status
    swimlane: Swimlane | None


@dataclass(frozen=True)
class Config:
    repositories: tuple[str, ...]
    boards: tuple[Board, ...]

    def board(self, number: int) -> Board:
        for board in self.boards:
            if board.number == number:
                return board
        raise ConfigError(f"board {number} is not configured")


class _Table:
    """One TOML table; every key is read with its type, and an unknown key is an error."""

    def __init__(self, data: object, where: str) -> None:
        if not isinstance(data, dict):
            raise ConfigError(f"{where} must be a table")
        self._data: dict[str, object] = {str(key): value for key, value in data.items()}
        self._where = where

    def take[T](self, key: str, kind: type[T], default: T | None = None) -> T:
        value = self._data.pop(key, default)
        if value is None:
            raise ConfigError(f"{self._where}: `{key}` is missing")
        # `isinstance` would let `true` pass as a number.
        if not isinstance(value, kind) or type(value) is not kind or value == "":
            raise ConfigError(f"{self._where}: `{key}` must be a non-empty {kind.__name__}")
        return value

    def names(self, key: str, default: list[str] | None = None) -> tuple[str, ...]:
        value = list(self.take(key, list, default))
        names = tuple(name for name in value if isinstance(name, str) and name)
        if len(names) != len(value) or len(set(names)) != len(names):
            raise ConfigError(f"{self._where}: `{key}` must list distinct names")
        return names

    def pop(self, key: str) -> object:
        return self._data.pop(key, None)

    def finish(self) -> None:
        if self._data:
            raise ConfigError(f"{self._where}: unknown key `{min(self._data)}`")


def _status(data: object, where: str) -> Status:
    table = _Table(data, where)
    in_progress = table.take("in_progress", str)
    status = Status(
        field=table.take("field", str, "Status"),
        waiting=table.names("waiting"),
        in_progress=in_progress,
        in_review=table.take("in_review", str, in_progress),
        done=table.take("done", str),
        keep=table.names("keep", []),
    )
    table.finish()
    if not status.waiting:
        raise ConfigError(f"{where}: `waiting` must name at least one column")
    return status


def _swimlane(data: object, where: str) -> Swimlane:
    table = _Table(data, where)
    lane = Swimlane(
        field=table.take("field", str),
        label_prefix=table.take("label_prefix", str),
        strip_prefix=table.take("strip_prefix", bool, True),
        order=table.names("order"),
        add_options=table.take("add_options", bool, False),
    )
    table.finish()
    return lane


def _board(data: object, index: int) -> Board:
    number = data.get("number") if isinstance(data, dict) else None
    where = f"board {number}" if isinstance(number, int) else f"board entry {index}"
    table = _Table(data, where)
    lane = table.pop("swimlane")
    milestone = table.pop("milestone")
    if milestone is not None and (not isinstance(milestone, str) or not milestone):
        raise ConfigError(f"{where}: `milestone` must be a milestone title")
    board = Board(
        number=table.take("number", int),
        issues=table.take("issues", bool, True),
        pull_requests=table.take("pull_requests", bool, False),
        milestone=milestone,
        archive_closed=table.take("archive_closed", bool, True),
        status=_status(table.pop("status"), f"{where} status"),
        swimlane=None if lane is None else _swimlane(lane, f"{where} swimlane"),
    )
    table.finish()
    return board


def load(path: Path) -> Config:
    """The configuration in `path`, or a `ConfigError` that names what is wrong."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"cannot read {path}: {error}") from error
    table = _Table(data, path.name)
    repositories = table.names("repositories")
    entries = table.pop("board")
    table.finish()
    if not repositories or not all(_REPOSITORY.fullmatch(name) for name in repositories):
        raise ConfigError(f"{path.name}: `repositories` must list owner/name repositories")
    if not isinstance(entries, list) or not entries:
        raise ConfigError(f"{path.name}: no [[board]] is configured")
    boards = tuple(_board(entry, index) for index, entry in enumerate(entries, 1))
    if len({board.number for board in boards}) != len(boards):
        raise ConfigError(f"{path.name}: a board number is listed twice")
    return Config(repositories, boards)
