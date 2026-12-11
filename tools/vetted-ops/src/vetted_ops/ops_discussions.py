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

"""Public archive reads, pinned to the policy's upstream and category."""

import re

from . import discussions
from .ops import Op, ParamError, _register


def channel(cfg: dict[str, str]) -> str:
    base = f"https://github.com/{cfg['upstream_repo']}/discussions"
    category = cfg.get("discussions_category")
    if category is None:
        return base
    if not isinstance(category, str) or not re.fullmatch(r"[a-z0-9-]+", category):
        raise ParamError("[values] discussions_category must be a category slug")
    return f"{base}/categories/{category}"


def fetch(cfg: dict[str, str], number: str) -> list[str]:
    if not re.fullmatch(r"[1-9][0-9]{0,9}", number) or int(number) > 2_147_483_647:
        raise ParamError("discussion number must be a positive GraphQL Int")
    url = f"https://github.com/{cfg['upstream_repo']}/discussions/{number}"
    return discussions.argv(channel(cfg), "fetch-thread-by-url", url)


def advisory(cfg: dict[str, str], vuln_id: str) -> list[str]:
    if not re.fullmatch(
        r"(?:CVE-[0-9]{4}-[0-9]{4,}|GHSA-[23456789cfghjmpqrvwx]{4}(?:-[23456789cfghjmpqrvwx]{4}){2})",
        vuln_id,
    ):
        raise ParamError("advisory must be a CVE or GHSA identifier")
    return discussions.argv(channel(cfg), "resolve-advisory-announcement-url", vuln_id)


_register(
    Op(
        name="discussions-search-thread-url",
        params=("year", "month", "query"),
        backend="discussions",
        summary="Build a monthly public Discussions search URL for the policy's channel.",
        build=lambda cfg, year, month, query: discussions.argv(
            channel(cfg),
            "search-thread-url",
            "--year",
            year,
            "--month",
            month,
            "--query",
            query,
        ),
    )
)
_register(
    Op(
        name="discussions-fetch-thread",
        params=("number",),
        backend="discussions",
        summary="Read a complete public discussion from the policy's channel.",
        build=fetch,
    )
)
_register(
    Op(
        name="discussions-list-recent-threads",
        params=("since",),
        backend="discussions",
        summary="List public threads by actual message creation time in the policy's channel.",
        build=lambda cfg, since: discussions.argv(channel(cfg), "list-recent-threads", "--since", since),
    )
)
_register(
    Op(
        name="discussions-resolve-advisory-announcement-url",
        params=("vuln_id",),
        backend="discussions",
        summary="Find a public advisory announcement candidate in the policy's channel.",
        build=advisory,
    )
)
_register(
    Op(
        name="discussions-publication-signal-url",
        params=(),
        backend="discussions",
        summary="Return the policy's public Discussions channel URL without a network call.",
        build=lambda cfg: discussions.argv(channel(cfg), "publication-signal-url"),
    )
)
