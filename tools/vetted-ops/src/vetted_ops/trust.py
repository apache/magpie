#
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
"""Deterministic collaborator-trust tagging for GitHub read payloads.

Every read-only ``gh`` operation that returns authored GitHub content
(issues, PRs, comments, reviews) can be annotated with a ``magpie_trust``
object (``{"collaborator": bool, "roster_complete": bool}``) before the
calling skill sees it. Collaborator-lookup failures fail closed: unknown
authors are never marked as collaborators.
"""

import json
import subprocess
from collections.abc import Callable

#: Read-only ``gh`` operations whose JSON payloads are annotated with
#: ``magpie_trust``, mapped to the :class:`~vetted_ops.config.Config`
#: attribute that names the repository whose collaborator roster applies.
TRUST_TAGGED_OPS: dict[str, str] = {
    "issue-view": "tracker_repo",
    "issue-comments": "tracker_repo",
    "pr-view": "upstream_repo",
    "pr-view-with-body": "upstream_repo",
    "pr-comments": "upstream_repo",
    "pr-reviews": "upstream_repo",
}


def collaborators_argv(repo: str) -> list[str]:
    """Build the ``gh api`` argv that lists collaborator logins for ``repo``."""
    return ["gh", "api", f"repos/{repo}/collaborators", "--paginate", "--jq", ".[].login"]


def parse_collaborators(output: str) -> set[str]:
    """Parse newline-delimited GitHub logins from ``collaborators_argv`` output."""
    return {line.strip() for line in output.splitlines() if line.strip()}


def default_runner(argv: list[str]) -> tuple[int, str]:
    """Run a read-only ``gh`` helper command and return ``(returncode, stdout)``."""
    completed = subprocess.run(argv, check=False, capture_output=True)
    return completed.returncode, completed.stdout.decode("utf-8", "replace")


def fetch_collaborators(
    repo: str | None,
    *,
    runner: Callable[[list[str]], tuple[int, str]] | None = None,
) -> tuple[set[str], bool]:
    """Fetch the collaborator roster for ``repo``.

    Returns ``(logins, roster_complete)``. Fails closed to ``(set(), False)``
    when ``repo`` is unset or the ``gh`` call fails.
    """
    if not repo:
        return set(), False
    exec_fn = runner or default_runner
    try:
        code, stdout = exec_fn(collaborators_argv(repo))
    except OSError:
        return set(), False
    if code != 0:
        return set(), False
    return parse_collaborators(stdout), True


def _extract_author(obj: dict[str, object]) -> str:
    """Extract a GitHub login from REST (``user.login``) or CLI/GraphQL (``author.login``)."""
    for key in ("author", "user"):
        actor = obj.get(key)
        if isinstance(actor, dict):
            login = actor.get("login")
            if isinstance(login, str) and login.strip():
                return login.strip()
    return ""


def _trust_meta(obj: dict[str, object], lowered: set[str], roster_complete: bool) -> dict[str, bool]:
    login = _extract_author(obj)
    is_collab = bool(login) and roster_complete and (login.lower() in lowered)
    return {"collaborator": is_collab, "roster_complete": roster_complete}


def _annotate_item(obj: dict[str, object], lowered: set[str], roster_complete: bool) -> dict[str, object]:
    out: dict[str, object] = dict(obj)
    out["magpie_trust"] = _trust_meta(obj, lowered, roster_complete)
    comments = obj.get("comments")
    if isinstance(comments, list):
        out["comments"] = [
            _annotate_item(c, lowered, roster_complete) if isinstance(c, dict) else c for c in comments
        ]
    return out


def parse_annotatable_json(raw: bytes) -> dict[str, object] | list[object] | None:
    """Parse non-empty JSON object/array output (including ``gh api --paginate`` array streams).

    ``gh api ... --paginate`` without ``--slurp`` emits concatenated JSON arrays
    (``[...][...]``) across pages; these are decoded via ``raw_decode`` and merged
    into a single list. Returns ``None`` for empty, non-JSON, or non-container input.
    """
    if not raw or not raw.strip():
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None

    decoder = json.JSONDecoder()
    values: list[object] = []
    idx = 0
    length = len(text)
    while idx < length:
        while idx < length and text[idx].isspace():
            idx += 1
        if idx >= length:
            break
        try:
            value, next_idx = decoder.raw_decode(text, idx)
        except json.JSONDecodeError:
            return None
        values.append(value)
        idx = next_idx

    if len(values) == 1:
        single = values[0]
        return single if isinstance(single, (dict, list)) else None
    if len(values) > 1 and all(isinstance(page, list) for page in values):
        merged: list[object] = []
        for page in values:
            assert isinstance(page, list)
            merged.extend(page)
        return merged
    return None


def is_annotatable_json(raw: bytes) -> bool:
    """Whether ``raw`` is non-empty JSON object/array output that can be annotated."""
    return parse_annotatable_json(raw) is not None


def annotate_parsed(
    parsed: dict[str, object] | list[object],
    collaborators: set[str],
    roster_complete: bool,
) -> bytes:
    """Annotate an already-parsed JSON object or array with ``magpie_trust`` metadata."""
    lowered = {c.lower() for c in collaborators if c}
    if isinstance(parsed, dict):
        annotated: object = _annotate_item(parsed, lowered, roster_complete)
    else:
        annotated = [
            _annotate_item(item, lowered, roster_complete) if isinstance(item, dict) else item
            for item in parsed
        ]
    return (json.dumps(annotated) + "\n").encode("utf-8")


def annotate_payload(raw: bytes, collaborators: set[str], roster_complete: bool) -> bytes:
    """Annotate JSON object/array payloads with ``magpie_trust`` metadata.

    Empty, non-JSON, or non-container JSON payloads pass through unchanged.
    """
    parsed = parse_annotatable_json(raw)
    if parsed is None:
        return raw
    return annotate_parsed(parsed, collaborators, roster_complete)
