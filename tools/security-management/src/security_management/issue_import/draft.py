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
"""Step 7: the pre-draft check over every reply body this skill drafts.

The receipt-of-confirmation, the canned negative replies and the
fix-already-public reply all pass through `check` before the create-draft
call. It removes the `[Inline addition for this report]` label that marks a
case-specific augmentation for the reviewer (the augmentation text stays),
then greps what is left with the shared drafting scan: a `<tracker>`
reference, the CVE-tool URL, a bare `#NNN`, a re-opening phrase, a CVSS
score, other ASF project names when `organization` is `ASF`, any template
marker still in it (an unfilled canned-response slot), and, given `to`,
`cc` and `private_list`, the private list in To or Cc. The returned `body`
is the text to draft; a draft is created only when `clean` is true.
"""

from collections.abc import Mapping
from typing import Any

from security_management.shared import drafting, recipients


def check(data: Mapping[str, Any]) -> dict[str, Any]:
    text = drafting.strip_inline_labels(str(data.get("body") or ""))
    hits = drafting.scan(
        text,
        str(data["tracker"]),
        data.get("own_names") or [],
        data.get("organization"),
        data.get("cve_tool_url"),
    )
    for address in recipients.private_in_recipients(data.get("private_list"), data.get("to"), data.get("cc")):
        hits.append({"kind": "private-list-recipient", "line": None, "text": address})
    return {"clean": not hits, "hits": hits, "body": text}
