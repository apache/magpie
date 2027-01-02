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

"""The complete change-request `get(id)` result, composed from the read commands."""

from __future__ import annotations

from typing import Any

from magpie_bitbucket import normalize
from magpie_bitbucket.client import BitbucketConfig, BitbucketError


def get_proposal(backend: Any, config: BitbucketConfig, pull_request_id: str) -> dict[str, Any] | None:
    """Return one pull request with its diff, commits and checks, or None when it does not exist."""
    try:
        raw = backend.get_pull_request(config, pull_request_id)
    except BitbucketError as exc:
        if exc.status != 404:
            raise
        # Bitbucket also answers 404 for a repository that is missing or hidden
        # from this token. That must fail, not read as a deleted pull request.
        backend.get_repository(config)
        return None

    # The parts come from separate requests, so a push in between would pair
    # one revision's diff with another revision's checks. Read the revision
    # first, so a pull request without a source commit fails before the rest.
    before = _revision(config.kind, raw)

    diff = normalize.pull_request_diff(config.kind, backend.get_pull_request_diff(config, pull_request_id))
    commits = normalize.pull_request_commits(
        config.kind, backend.get_pull_request_commits(config, pull_request_id)
    )
    status = normalize.pull_request_status(
        config.kind, backend.get_pull_request_status(config, pull_request_id)
    )

    if before != _revision(config.kind, backend.get_pull_request(config, pull_request_id)):
        raise BitbucketError(f"Pull request {pull_request_id} changed while it was being read; run it again")

    proposal = normalize.pull_request(config.kind, raw)
    proposal.pop("raw", None)
    proposal["base"] = proposal["target"]
    proposal["diff"] = diff["diff"]
    proposal["commits"] = commits["commits"]
    proposal["checks"] = status["checks"]
    proposal["mergeable"] = status["mergeable"]
    return proposal


def _revision(kind: str, raw: dict[str, Any]) -> tuple[str, str, str]:
    """Return the state, source commit and target branch the parts must share."""
    if kind == "cloud":
        source = raw.get("source")
        commit = source.get("commit") if isinstance(source, dict) else None
        source_commit = commit.get("hash") if isinstance(commit, dict) else None
    else:
        source = raw.get("fromRef")
        source_commit = source.get("latestCommit") if isinstance(source, dict) else None

    if not source_commit:
        raise BitbucketError("Bitbucket did not report the pull request's source commit")

    summary = normalize.pull_request_summary(kind, raw)
    return str(summary["state"]), str(source_commit), str(summary["target"])
