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
"""Two independent ASF podling votes on the same release candidate."""

import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from release_management.verify_rc.common import parse_project_stage

IPMC_LIST = "general@incubator.apache.org"
ELECTORATES = ("ppmc", "ipmc")


def _dev_list(loaded: dict[str, Any]) -> str:
    return str(
        (loaded.get("config") or {}).get("vote_dev_list")
        or (loaded.get("metadata") or {}).get("vote_list")
        or ""
    ).strip()


def is_podling(loaded: dict[str, Any]) -> bool:
    """Read the stage every run. Non-ASF adopters do not use this vocabulary."""
    meta = loaded.get("metadata") or {}
    config = loaded.get("config") or {}
    if str(loaded.get("organization") or meta.get("organization")).upper() != "ASF":
        return False
    if parse_project_stage(config) != "incubating":
        return False
    if "atr" in (config.get("release_dist_backend"), meta.get("dist_backend")) or any(
        backend != "manual"
        for backend in (config.get("release_vote_backend", "manual"), meta.get("vote_backend", "manual"))
    ):
        raise ValueError(
            "podling votes require the manual backend: two independent ATR votes are not supported"
        )
    if config.get("release_approval_mechanism", "dev-list-vote") != "dev-list-vote":
        raise ValueError("podling votes require dev-list-vote")
    dev = _dev_list(loaded)
    if not re.fullmatch(r"[^@;,<>\s]+@[^@;,<>\s]+", dev) or dev.lower() == IPMC_LIST:
        raise ValueError("vote_dev_list must name one project list distinct from the IPMC list")
    return True


def vote_list(loaded: dict[str, Any], electorate: str | None) -> str:
    """A podling vote belongs to exactly one list."""
    if is_podling(loaded):
        if electorate not in ELECTORATES:
            raise ValueError("podling vote needs --electorate ppmc or ipmc")
        return IPMC_LIST if electorate == "ipmc" else _dev_list(loaded)
    if electorate is not None:
        raise ValueError("--electorate only applies to ASF incubating projects")
    return _dev_list(loaded)


def _thread_id(url: object) -> str:
    """The canonical Apache archive thread ID. Query strings and anchors do not distinguish votes."""
    if isinstance(url, str):
        link = urlsplit(url)
        thread = re.fullmatch(r"/thread/([A-Za-z0-9_-]+)/?", link.path)
        if (
            link.scheme == "https"
            and link.netloc.lower() in {"lists.apache.org", "lists.apache.org:443"}
            and thread
        ):
            return thread[1]
    raise ValueError("--thread-url must identify a vote at https://lists.apache.org/thread/...")


def bind_vote(
    loaded: dict[str, Any],
    count: dict[str, Any],
    *,
    electorate: str | None,
    thread_url: str | None,
    roster: str,
) -> None:
    """Bind one local tally to the roster, project and candidate used to obtain it."""
    vote_list(loaded, electorate)
    if not electorate:
        if thread_url is not None:
            raise ValueError("--thread-url needs --electorate")
        return
    meta = loaded.get("metadata") or {}
    rosters = meta.get("vote_rosters") or {}
    if (
        not meta.get("version")
        or not meta.get("rc")
        or not isinstance(rosters, dict)
        or not all(isinstance(rosters.get(k), str) and rosters[k] for k in ELECTORATES)
    ):
        raise ValueError("run release-config load --skill vote-tally for this RC with both rosters present")
    if Path(rosters["ppmc"]).samefile(rosters["ipmc"]) or not Path(roster).samefile(rosters[electorate]):
        raise ValueError(f"select the separate {electorate.upper()} roster from vote_rosters")
    if count["mechanism"] != "dev-list-vote":
        raise ValueError("podling votes require dev-list-vote")
    thread = _thread_id(thread_url)
    count["podling_vote"] = {
        "electorate": electorate,
        "thread_url": f"https://lists.apache.org/thread/{thread}",
        "project_list": _dev_list(loaded),
        "rc_tag": f"{meta['version']}-{meta['rc']}",
    }
    # A single tally can never authorise promotion.
    count["proposed_label"] = None


def checked_votes(votes: object, *, tag: str, project_list: str, require_both: bool = False) -> str | None:
    """Validate the compact records carried from result drafting to promotion.

    Return the proposed label, or None while the other committee is still voting.
    """
    if not isinstance(votes, list) or len(votes) not in (1, 2):
        raise ValueError("podling promotion needs PPMC and IPMC results for this RC")
    seen: set[str] = set()
    threads: set[str] = set()
    failed = False
    for vote in votes:
        if not isinstance(vote, dict) or vote.get("electorate") not in ELECTORATES:
            raise ValueError("each podling result must identify its electorate")
        name = vote["electorate"]
        if not project_list or vote.get("project_list") != project_list or vote.get("rc_tag") != tag:
            raise ValueError(f"{name.upper()} vote is not for {project_list} {tag}")
        thread = _thread_id(vote.get("thread_url"))
        if name in seen or thread in threads:
            raise ValueError("PPMC and IPMC must have distinct electorates and vote threads")
        seen.add(name)
        threads.add(thread)
        if vote.get("result") == "FAILED":
            failed = True
            continue
        plus, minus = vote.get("binding_plus1"), vote.get("binding_minus1")
        if (
            vote.get("result") != "PASSED"
            or not isinstance(plus, int)
            or isinstance(plus, bool)
            or not isinstance(minus, int)
            or isinstance(minus, bool)
            or not (plus >= 3 and plus > minus >= 0)
        ):
            raise ValueError(f"missing or invalid binding result for {name.upper()}")
    if require_both and (failed or len(seen) != 2):
        raise ValueError(f"both the PPMC and IPMC must pass {tag} before promotion")
    if failed:
        return "rc-rolled"
    return "vote-passed" if len(seen) == 2 else None
