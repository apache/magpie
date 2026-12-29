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
Organization community health reads.

GitHub lets an organization supply default community health files from its
public ``.github`` repository. These reads fetch the organization's default
``SECURITY.md`` from the policy upstream owner's ``.github`` repository, in the
order GitHub resolves it: ``.github/``, root then ``docs/``. The owner comes
from policy and the repository name is fixed, so the read cannot be pointed at
another repository.
"""

from . import ops as _ops
from .ops import Op, _register, _upstream

_ORG_SECURITY_MD_QUERY = (
    'query($owner:String!){repository(owner:$owner,name:".github"){'
    "nameWithOwner "
    'root:object(expression:"HEAD:SECURITY.md"){... on Blob{text}} '
    'dotgithub:object(expression:"HEAD:.github/SECURITY.md"){... on Blob{text}} '
    'docs:object(expression:"HEAD:docs/SECURITY.md"){... on Blob{text}}}}'
)


def _org_security_md_argv(cfg: dict[str, str]) -> list[str]:
    owner, _name = _ops._owner_name(_upstream(cfg))
    return [
        "gh",
        "api",
        "graphql",
        "-F",
        f"owner={owner}",
        "-f",
        f"query={_ORG_SECURITY_MD_QUERY}",
    ]


_register(
    Op(
        name="org-community-health",
        params=(),
        summary=(
            "Read the organization's .github SECURITY.md default (.github/, root or docs/) "
            "through a read-only GraphQL call."
        ),
        build=_org_security_md_argv,
    )
)
