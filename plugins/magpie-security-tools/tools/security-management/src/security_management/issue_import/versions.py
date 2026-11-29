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
"""Step 4: the *Affected versions* value, in a shape `generate-cve-json` accepts.

The agent reads the report and writes down what the reporter said: an explicit
range or version (`stated`) and the versions they tested (`tested`). This module
decides the field value from those, deterministically:

- an explicit `stated` range or version wins, once it parses;
- several tested versions record everything up to the highest, `<= <highest>`,
  since every version counts as affected until there is evidence otherwise;
- a single tested version is recorded as it is;
- a stated list or span (`2.9.0, 2.9.3`, `2.9.0 through 2.10.2`) counts as tested versions;
- nothing stated or tested is `_No response_`.

A product name in front of a version is dropped (the tracker is already
project-scoped). Every value it prints parses with `generate-cve-json`'s own
`parse_affected_versions`, so a comma-separated list can never reach the field.
"""

import contextlib
import io
import re
from collections.abc import Mapping, Sequence
from typing import Any

from generate_cve_json.cve_json import parse_affected_versions

NO_RESPONSE = "_No response_"
_VERSION = re.compile(r"[0-9][0-9A-Za-z.\-+]*")
_LIST_SEPARATOR = re.compile(r"\s*(?:,|/|\b(?:and|through|to)\b)\s*")


def _strip(token: str, products: Sequence[str]) -> str:
    """One version as written, without backticks, a product name or a leading `v`."""
    text = token.strip().strip("`").strip()
    for product in sorted(products, key=len, reverse=True):
        name = product.strip()
        if name and text.lower().startswith(name.lower() + " "):
            text = text[len(name) :].strip()
            break
    if re.fullmatch(r"[vV][0-9].*", text):
        text = text[1:]
    return text


def _key(version: str) -> tuple[tuple[int, int, str], ...]:
    """Sort key: numbers compare as numbers, and a suffix (`0rc1`) sorts before the bare release (`0`)."""
    parts = []
    for part in re.split(r"[.\-+]", version):
        match = re.match(r"(\d+)(.*)", part)
        if match:
            parts.append((int(match.group(1)), 0 if match.group(2) else 1, match.group(2)))
        else:
            parts.append((-1, 0, part))
    return tuple(parts)


def _parses(value: str) -> bool:
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            parse_affected_versions(value, None)
    except ValueError:
        return False
    return True


def _range(stated: str, products: Sequence[str]) -> str | None:
    """`stated` with product names dropped, or None when it is not one range."""
    text = stated.strip().strip("`").strip()
    for product in sorted(products, key=len, reverse=True):
        name = product.strip()
        if name:
            text = re.sub(rf"(?i)(?<![\w-]){re.escape(name)}\s+(?=[<>=]|[vV]?[0-9])", "", text).strip()
    text = re.sub(r"(?<=[<>=\s])[vV](?=[0-9])", "", text)
    return text if _parses(text) else None


def affected(data: Mapping[str, Any]) -> dict[str, Any]:
    products = [str(p) for p in (data.get("products") or [])]
    stated = str(data.get("stated") or "").strip()
    tested = [str(t) for t in (data.get("tested") or []) if str(t).strip()]

    if stated:
        value = _range(stated, products)
        if value is not None:
            return {"ok": True, "value": value, "source": "stated"}
        parts = [p for p in _LIST_SEPARATOR.split(stated) if p.strip()]
        if len(parts) > 1:
            tested = parts + tested
        else:
            return {
                "ok": False,
                "refused": f"the stated versions {stated!r} are not one range generate-cve-json accepts",
            }

    versions = [_strip(t, products) for t in tested]
    bad = [v for v in versions if not _VERSION.fullmatch(v)]
    if bad:
        return {"ok": False, "refused": f"not a version: {bad[0]!r}"}
    unique = sorted(set(versions), key=_key)
    if not unique:
        return {"ok": True, "value": NO_RESPONSE, "source": "none"}
    value = unique[0] if len(unique) == 1 else f"<= {unique[-1]}"
    if not _parses(value):
        return {"ok": False, "refused": f"{value!r} does not parse in generate-cve-json"}
    return {"ok": True, "value": value, "source": "tested"}
