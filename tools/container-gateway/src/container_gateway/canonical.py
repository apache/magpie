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
"""The one key-canonicalisation step every gateway check reads through.

The daemons decode what the gateway forwards with their own rules:

* JSON bodies (and JSON-valued query parameters) go through Go's
  ``encoding/json``, which binds an object key to a struct field
  case-insensitively and lets the last of two colliding keys win.
* Query parameter names are read exactly by dockerd (``r.Form.Get``,
  first value), and case-insensitively by podman (gorilla/schema matches
  a name with ``strings.EqualFold``, takes the last value of a repeated
  name, and visits differently-spelled names in map order).

This module makes the gateway's view and the daemon's agree before any
rule runs:

* ``loads`` parses JSON and refuses an object that repeats a key exactly
  (at any depth), and the non-JSON constants ``NaN`` / ``Infinity``.
* ``key_violation`` checks one object level against a ``KeySet``: two keys
  that casefold to the same name are refused, a known name must be spelled
  canonically, and a closed level refuses names it does not know. A level
  that passes is in canonical form, so a rule's exact-case ``.get()`` reads
  what the daemon will decode.
* ``query_violation`` does the same for query parameter names.
* ``dumps`` is the re-serialisation the relay forwards; the client's
  original bytes are never sent on.

A future per-level value allow-list belongs on ``KeySet``: every caller
already passes the level's ``KeySet`` through ``key_violation``.
"""

import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

CATALOG_ANCHOR = "docs/setup/sandbox-troubleshooting.md#docker--podman-command-fails-with-a-socket-error"


@dataclass(frozen=True)
class Deny:
    """A request the policy refuses, and why.

    Defined here, at the bottom of the import chain, so every policy
    module can import it without a circular import.
    """

    reason: str
    status: int = 403

    @property
    def message(self) -> str:
        return f"container-gateway: {self.reason}; see {CATALOG_ANCHOR}"


class DuplicateKeyError(ValueError):
    """A JSON object names the same key twice."""


@dataclass(frozen=True)
class KeySet:
    """The keys of one JSON object level, as the gateway models it.

    ``names`` are the canonical spellings. A casefolded name may carry
    more than one accepted spelling when the daemons themselves use both
    (libpod's ``networks`` / ``Networks``). ``closed`` refuses any key
    outside ``names``; an open level (a map keyed by client data, or a
    struct the gateway models only in part) passes unknown keys through
    after the collision check.
    """

    names: frozenset[str]
    closed: bool = False

    @property
    def by_casefold(self) -> dict[str, frozenset[str]]:
        grouped: dict[str, set[str]] = {}
        for name in self.names:
            grouped.setdefault(name.casefold(), set()).add(name)
        return {k: frozenset(v) for k, v in grouped.items()}


# A map keyed by client data (labels, network names): only collisions count.
OPEN = KeySet(frozenset())


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise DuplicateKeyError(f"duplicate key {key!r}")
        out[key] = value
    return out


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


def _finite_float(text: str) -> float:
    # A number too large for a float (1e999) parses as infinity, which dumps()
    # then cannot write; refuse it here, with the other refusals.
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"number {text[:40]!r} is out of range")
    return value


def loads(raw: str | bytes) -> Any:
    """``json.loads`` that refuses repeated keys, the ``NaN`` / ``Infinity`` constants
    and numbers too large for a float.

    Raises ``json.JSONDecodeError`` for every refusal, so callers keep a
    single ``except``.
    """
    try:
        text = raw.decode() if isinstance(raw, bytes) else raw
    except UnicodeDecodeError as exc:
        raise json.JSONDecodeError(f"body is not UTF-8: {exc.reason}", "", 0) from exc
    try:
        return json.loads(
            text, object_pairs_hook=_unique_pairs, parse_constant=_no_constant, parse_float=_finite_float
        )
    except (DuplicateKeyError, ValueError) as exc:
        if isinstance(exc, json.JSONDecodeError):
            raise
        raise json.JSONDecodeError(str(exc), text, 0) from exc


def dumps(value: Any) -> str:
    """The canonical serialisation the relay forwards."""
    return json.dumps(value, separators=(",", ":"), allow_nan=False)


def key_violation(obj: dict[str, Any], keys: KeySet, where: str = "") -> Deny | None:
    """Refuse a colliding, non-canonical or (on a closed level) unknown key.

    Collisions are reported first, so a duplicate is named as one even when
    one of its spellings is canonical.
    """
    by_casefold: dict[str, list[str]] = {}
    for key in obj:
        if not isinstance(key, str):
            return Deny("malformed: object keys must be strings")
        by_casefold.setdefault(key.casefold(), []).append(key)

    for spellings in by_casefold.values():
        if len(spellings) > 1:
            a, b = sorted(spellings)[:2]
            return Deny(f"ambiguous-field: {a} and {b} name the same field")

    known = keys.by_casefold
    prefix = f"{where}." if where else ""
    for folded, (key,) in by_casefold.items():
        accepted = known.get(folded)
        if accepted is None:
            if keys.closed:
                return Deny(f"unknown-field: {prefix}{key} is not accepted by the gateway")
            continue
        if key not in accepted:
            canonical = "/".join(sorted(accepted))
            return Deny(f"ambiguous-field: {prefix}{key} is not the canonical spelling of {canonical}")
    return None


def query_violation(query: dict[str, list[str]], read: Iterable[str]) -> Deny | None:
    """Refuse query names the two daemons would read differently.

    Two spellings of one name (``container`` and ``Container``) are
    refused on every route, unless each carries one value, the same one:
    then dockerd (exact name, first value) and podman (any spelling, last
    value) read the same thing (remote podman's attach sends
    ``detachKeys`` and ``detachkeys`` so). A list of several values is
    read first-value by one daemon and last-value by the other, so it
    never counts as the same. A name in
    ``read`` -- one the gateway reads as a single value -- must be spelled
    exactly so and appear once, whatever the values.
    """
    read = tuple(read)  # walked twice below
    read_folded = {name.casefold() for name in read}
    by_casefold: dict[str, list[str]] = {}
    for name in query:
        by_casefold.setdefault(name.casefold(), []).append(name)
    for folded, spellings in by_casefold.items():
        first = query[spellings[0]]
        same = len(first) == 1 and all(query[s] == first for s in spellings)
        if len(spellings) > 1 and (folded in read_folded or not same):
            a, b = sorted(spellings)[:2]
            return Deny(f"ambiguous-query: {a} and {b} name the same parameter")
    for name in read:
        spellings = by_casefold.get(name.casefold())
        if not spellings:
            continue
        (spelled,) = spellings
        if spelled != name:
            return Deny(f"ambiguous-query: {spelled} is not the canonical spelling of {name}")
        if len(query[spelled]) > 1:
            return Deny(f"ambiguous-query: {name} is given more than once")
    return None
