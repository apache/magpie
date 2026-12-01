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
What the catalogue and the wiki runner share: the report-name shape and the plan type.

A leaf below both: `ops` validates a report name and types an operation's
builder with `WikiPlan`, and `wiki` runs the plan, so neither has to import the
other. Its only package import is `procedures`, for the refusal a plan raises,
and `procedures` imports nothing that leads back here.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from .procedures import ProcedureRefused

#: A report-store name (tools/report-store/README.md): a plain slug under the
#: store's fixed `reports/` prefix, so it never names a path, a flag or a URL.
REPORT_NAME = re.compile(r"^[a-z0-9-]{1,80}$")


@dataclass(frozen=True)
class WikiPlan:
    """What a ``wiki`` builder returns: a fixed wiki procedure bound to its parameters."""

    op: str
    tracker: str
    run: Callable[..., int]
    params: dict[str, str] = field(default_factory=dict)

    def execute(self, runner: object, body: bytes | None) -> int:
        """Run the procedure with ``runner`` (a `wiki.WikiRunner`), the body decoded as its text."""
        kwargs: dict[str, object] = dict(self.params)
        if body is not None:
            try:
                kwargs["text"] = body.decode("utf-8")
            except UnicodeDecodeError:
                raise ProcedureRefused("body file is not valid UTF-8") from None
        return self.run(runner, **kwargs)

    def describe(self) -> str:
        # A title read from a file shows only as its size, as a body does.
        shown = " ".join(
            f"{k}=<from file, {len(v)} chars>" if k == "title" else f"{k}={v!r}"
            for k, v in self.params.items()
        )
        return f"wiki {self.op} on {self.tracker} {shown}".rstrip()
