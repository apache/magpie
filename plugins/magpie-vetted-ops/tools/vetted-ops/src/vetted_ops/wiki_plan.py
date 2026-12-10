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
"""
What the catalogue and the wiki runner share: the page-name shapes and the plan type.

A leaf below both: `ops` and `ops_report_store` build a `WikiPlan`, and `wiki`
executes it through `wiki.execute`, so the catalogue never has to import `wiki`
(which imports `config` and `git_ops`).
"""

import re
from dataclasses import dataclass, field

#: A report-store name (tools/report-store/README.md): a plain slug under the
#: store's fixed `reports/` prefix, so it never names a path, a flag or a URL.
REPORT_NAME = re.compile(r"^[a-z0-9-]{1,80}$")

#: A release-plan name: a version (`3.0.0`, `3.0.0rc1`) or a provider wave
#: (`providers-2026-12-15`). Lowercase like a report name, since GitHub
#: addresses wiki pages by file name; it never starts or ends with `.` or `-`.
PLAN_NAME = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,78}[a-z0-9])?$")


def is_plan_name(value: str) -> bool:
    """Whether ``value`` is a release-plan name: `PLAN_NAME`, and no ``..``."""
    return bool(PLAN_NAME.fullmatch(value)) and ".." not in value


@dataclass(frozen=True)
class WikiPlan:
    """What a ``wiki`` builder returns: a fixed wiki operation bound to its parameters."""

    op: str
    tracker: str
    params: dict[str, str] = field(default_factory=dict)

    def describe(self) -> str:
        # A title read from a file shows only as its size, as a body does.
        shown = " ".join(
            f"{k}=<from file, {len(v)} chars>" if k == "title" else f"{k}={v!r}"
            for k, v in self.params.items()
        )
        return f"wiki {self.op} on {self.tracker} {shown}".rstrip()
