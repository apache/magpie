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
"""Project identity for the gateway: one label, one slug, one filter."""

import json
from collections.abc import Mapping
from pathlib import Path

from .canonical import loads

LABEL_KEY = "org.apache.magpie.project"


def project_slug(root: Path) -> str:
    """The project root as Claude Code's scratch-tree slug: resolved path, ``/`` -> ``-``."""
    return str(Path(root).resolve()).replace("/", "-")


def label_filter_value(slug: str) -> str:
    return f"{LABEL_KEY}={slug}"


def has_label(labels: Mapping[str, str] | None, slug: str) -> bool:
    if not labels:
        return False
    return labels.get(LABEL_KEY) == slug


def with_label(labels: Mapping[str, str] | None, slug: str) -> dict[str, str]:
    out = dict(labels or {})
    out[LABEL_KEY] = slug
    return out


def _to_filter_list(key: str, value: object) -> list[str]:
    if isinstance(value, dict):
        return [k for k, v in value.items() if v]
    if isinstance(value, list):
        return [str(x) for x in value]
    raise ValueError(f"filters.{key} must be a list or an object")


def merge_filters(raw: str | None, slug: str, *, replace_label: bool = False) -> str:
    """Add the project label to a Docker ``filters`` query value.

    Accepts the list form ``{"label": ["k=v"]}`` and the legacy map form
    ``{"label": {"k=v": true}}``; always emits the list form, for every key,
    because the daemon rejects a mix of the two as ``invalid filter``. List
    filters use AND logic across label values, so a client-supplied label for
    another project simply matches nothing.

    ``replace_label`` drops the client's own ``label`` values and keeps only
    the project label. Event streams need it: podman matches an event that
    satisfies *any* value of one filter key, so a second label value there
    widens the stream instead of narrowing it. Every case spelling of the
    key is dropped, so ``LABEL`` cannot carry a value past the replacement.
    """
    filters: dict[str, object] = {}
    if raw:
        try:
            parsed = loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"filters is not valid JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("filters must be a JSON object")
        filters = parsed
    normalised = {key: _to_filter_list(key, value) for key, value in filters.items()}
    if replace_label:
        normalised = {key: value for key, value in normalised.items() if key.casefold() != "label"}
    labels = normalised.setdefault("label", [])
    wanted = label_filter_value(slug)
    if wanted not in labels:
        labels.append(wanted)
    return json.dumps(normalised, separators=(",", ":"))
