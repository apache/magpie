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
"""Where the triage report goes: the `report_store` key and the report-store contract.

`tools/report-store/README.md` is the contract. This module resolves
`report_store.backend` from `<project-config>/project.md` (default `local`), says
whether a report may be published to that store given its source, and builds the
`gist` backend's command. It runs nothing: the skill runs the command it prints.
"""

from typing import Any

#: Backend -> the visibility class it declares.
BACKENDS = {"local": "local", "github-wiki": "private", "gist": "shareable-secret"}
DEFAULT = "local"
SOURCES = ("public", "private")


class ReportStoreError(ValueError):
    """The configuration names no store, or the store refuses this report."""


def resolve(block: Any) -> dict[str, Any]:
    """The configured store and its visibility class; unset, empty or `TODO` is `local`."""
    if block is None or block == {}:
        return {"backend": DEFAULT, "visibility": BACKENDS[DEFAULT], "default": True}
    if not isinstance(block, dict):
        raise ReportStoreError("report_store must be a mapping with a `backend` key")
    unknown = set(block) - {"backend"}
    if unknown:
        raise ReportStoreError(f"report_store has unknown keys: {sorted(unknown)}")
    backend = block.get("backend")
    if backend in (None, "", "TODO"):
        return {"backend": DEFAULT, "visibility": BACKENDS[DEFAULT], "default": True}
    if backend not in BACKENDS:
        raise ReportStoreError(f"report_store.backend must be one of {sorted(BACKENDS)}, not {backend!r}")
    return {"backend": backend, "visibility": BACKENDS[backend], "default": False}


def gist_argv(title: str, report: str, *, source: str) -> list[str]:
    """The `gist` backend's publish: always secret (`gh gist create` without `--public`).

    A secret gist is readable by anyone holding the link, so a report built from a
    private source is refused, whatever the caller says it scrubbed.
    """
    if source != "public":
        raise ReportStoreError(
            "the gist store is shareable-secret: a report built from a private source may not go there"
        )
    if not title.strip() or "\n" in title or "\r" in title:
        raise ReportStoreError("the report title must be one non-empty line")
    if report.startswith("-"):
        raise ReportStoreError("the report path may not start with '-'")
    return ["gh", "gist", "create", "--desc", title, report]


def decide(block: Any, source: str, *, title: str | None = None, report: str | None = None) -> dict[str, Any]:
    """Where this report goes: published to the store, or kept as a local file, and why."""
    if source not in SOURCES:
        raise ReportStoreError(f"source must be one of {list(SOURCES)}, not {source!r}")
    store = resolve(block)
    out: dict[str, Any] = {**store, "source": source}
    visibility = store["visibility"]
    if visibility == "local":
        return {**out, "publish": False, "scrub_required": False, "reason": "the configured store is local"}
    if visibility == "private":
        # Same access as the tracker, proven by the backend at write time.
        return {**out, "publish": True, "scrub_required": False}
    if source == "private":
        return {
            **out,
            "publish": False,
            "scrub_required": False,
            "reason": "a report built from a private source goes only to a private store; keep it as a local file",
        }
    out = {**out, "publish": True, "scrub_required": True}
    if title is not None and report is not None:
        out["argv"] = gist_argv(title, report, source=source)
    return out
