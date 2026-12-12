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
"""The licence a Python package version declares on PyPI.

`uv.lock` records no licence, so the dependency review reads it from PyPI's
public JSON API (`https://pypi.org/pypi/<name>/<version>/json`), anonymous and
read-only. The extraction is a pure function of that document, in this order:
the PEP 639 `license_expression`, a short `license` field, then the
`License ::` trove classifiers. A long `license` field (a pasted licence text)
is matched against the common licence names in its opening lines.
"""

import http.client
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

PYPI_JSON = "https://pypi.org/pypi/{name}/{version}/json"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")

_CLASSIFIERS = {
    "Apache Software License": "Apache-2.0",
    "MIT License": "MIT",
    "MIT No Attribution License (MIT-0)": "MIT-0",
    "BSD License": "BSD",
    "ISC License (ISCL)": "ISC",
    "Python Software Foundation License": "PSF-2.0",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "Eclipse Public License 2.0 (EPL-2.0)": "EPL-2.0",
    "The Unlicense (Unlicense)": "Unlicense",
    "zlib/libpng License": "Zlib",
    "GNU General Public License v2 (GPLv2)": "GPL-2.0",
    "GNU General Public License v3 (GPLv3)": "GPL-3.0",
    "GNU Lesser General Public License v2 (LGPLv2)": "LGPL-2.0",
    "GNU Lesser General Public License v3 (LGPLv3)": "LGPL-3.0",
    "GNU Affero General Public License v3": "AGPL-3.0",
}
_TEXTS = (
    ("Apache-2.0", re.compile(r"Apache License,?\s+Version 2\.0", re.IGNORECASE)),
    ("MIT", re.compile(r"\bMIT License\b|Permission is hereby granted, free of charge", re.IGNORECASE)),
    ("BSD", re.compile(r"\bBSD\b|Redistribution and use in source and binary forms", re.IGNORECASE)),
    ("MPL-2.0", re.compile(r"Mozilla Public License", re.IGNORECASE)),
    ("LGPL", re.compile(r"GNU Lesser General Public License", re.IGNORECASE)),
    ("GPL", re.compile(r"GNU General Public License", re.IGNORECASE)),
)


def licence_from_info(info: dict[str, Any]) -> str | None:
    """The licence a PyPI `info` object declares, or None when it declares none."""
    expression = (info.get("license_expression") or "").strip()
    if expression:
        return expression
    declared = (info.get("license") or "").strip()
    if declared and "\n" not in declared and len(declared) <= 80 and declared.upper() != "UNKNOWN":
        return declared
    for classifier in info.get("classifiers") or []:
        if classifier.startswith("License ::"):
            leaf = classifier.split("::")[-1].strip()
            if leaf in _CLASSIFIERS:
                return _CLASSIFIERS[leaf]
    if declared:
        head = declared[:400]
        for name, pattern in _TEXTS:
            if pattern.search(head):
                return name
    return None


def _get(url: str, timeout: float, attempts: int = 2) -> tuple[dict[str, Any] | None, str | None]:
    """One JSON document, retried once on a dropped or truncated response."""
    error = None
    for _ in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:
                return json.load(response), None
        except urllib.error.HTTPError as exc:
            return None, f"HTTP {exc.code}"
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
            error = f"{type(exc).__name__}: {exc}"
    return None, error


def fetch(packages: list[dict[str, str]], timeout: float = 20.0) -> dict[str, Any]:
    """`name@version` → licence (None when PyPI records none), plus the lookups that failed."""
    found: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for item in packages:
        name, version = item.get("package", ""), item.get("version", "")
        key = f"{name}@{version}"
        if key in found or key in errors:
            continue
        if not _NAME.match(name) or not _NAME.match(version):
            errors[key] = "not a valid package name or version"
            continue
        url = PYPI_JSON.format(name=urllib.parse.quote(name), version=urllib.parse.quote(version))
        document, error = _get(url, timeout)
        if document is None:
            errors[key] = error or "no response"
            continue
        found[key] = licence_from_info(document.get("info") or {})
    return {"licences": found, "errors": errors}
