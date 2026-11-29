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
"""Step 1a: the tracker body without its embedded CVE JSON block.

Once a CVE is allocated, the regeneration step embeds a paste-ready record in
the tracker body, between `<!-- generate-cve-json: cve=… version=v1 -->` and
its `:end` marker: a heading, a summary table and the CVE 5.x JSON. On a real
tracker that block is about half the body, and nothing Step 1 reads it for:
every later use goes through the generator, which reads the saved issue itself.

`issue_body` reads an issue saved by the vetted `issue-view --save` and returns
the body with that block left out and every other byte kept. The block is found
exactly as the generator finds it (`_attachment_span`: a whole-line marker at
column 0, outside any fence, after the last template field). Any state the
generator would refuse to rewrite (a begin without its end, a second block, a
garbled marker) leaves the body whole, and says why, rather than guess.
"""

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from generate_cve_json import cve_json
from github_body_field import parser as body_field_parser

_BEGIN = re.compile(r"^<!-- generate-cve-json: cve=(?P<cve>\S+) version=v1 -->$")


def _cve_id(body: str) -> str | None:
    """The CVE id of the first begin marker where the generator puts one: a whole
    line, outside any fence, after the last template field heading."""
    lines = body_field_parser.split_lines(body)
    roles = body_field_parser.fence_roles(lines)
    for index in range(cve_json._attachment_anchor(body) + 1, len(lines)):
        if roles[index] != "text":
            continue
        match = _BEGIN.match(lines[index].rstrip("\r\n").rstrip(" \t"))
        if match:
            return match.group("cve")
    return None


def issue_body(data: Mapping[str, Any]) -> dict[str, Any]:
    path = Path(str(data.get("issue_file") or ""))
    if not path.is_file():
        return {"ok": False, "refused": f"no saved issue at {path}"}
    issue = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(issue, dict):
        return {"ok": False, "refused": "the saved issue is not a JSON object"}
    body = str(issue.get("body") or "")
    result: dict[str, Any] = {
        "ok": True,
        "number": issue.get("number"),
        "cve_json_present": False,
        "cve_json_removed": False,
        "cve_json_chars": 0,
        "note": None,
    }
    cve_id = _cve_id(body)
    if cve_id is None:
        return {**result, "body": body}
    result["cve_json_present"] = True
    try:
        cve_json.check_attachment_markers(body, cve_id)
    except cve_json.AttachRefused as refusal:
        return {**result, "body": body, "note": f"kept whole: {refusal}"}
    span = cve_json._attachment_span(body, cve_id)
    begin, end = span if span is not None else (0, None)
    if span is None or end is None:
        return {**result, "body": body, "note": "kept whole: the CVE JSON block has no end marker here"}
    lines = list(body_field_parser.split_lines(body))
    removed = "".join(lines[begin : end + 1])
    kept = "".join([*lines[:begin], *lines[end + 1 :]])
    return {
        **result,
        "body": kept,
        "cve_json_removed": True,
        "cve_json_id": cve_id,
        "cve_json_chars": len(removed),
    }
