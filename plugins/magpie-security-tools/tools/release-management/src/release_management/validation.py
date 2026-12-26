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
"""Shared validation for values written into release commands and workflows."""

import re
from collections.abc import Mapping
from typing import Any

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_UNRESOLVED_PLACEHOLDER = re.compile(r"<[A-Za-z0-9_.-]+>")


def reject_unresolved(rendered: str, *, field: str, error: type[ValueError]) -> str:
    """Refuse any `<...>` placeholder left in a rendered command."""
    match = _UNRESOLVED_PLACEHOLDER.search(rendered)
    if match:
        raise error(f"unresolved placeholder {match.group(0)} in {field}")
    return rendered


def slug(value: Any, *, key: str, error: type[ValueError]) -> str:
    """Return one lowercase slug, or raise the caller's render error."""
    if not isinstance(value, str) or not SLUG.fullmatch(value):
        raise error(f"{key} {value!r} is not a single slug")
    return value


def configured_slug(config: Mapping[str, Any], *, key: str, fallback: str, error: type[ValueError]) -> str:
    """Validate only a configured key; leave its caller-supplied fallback alone."""
    if key not in config or config[key] is None:
        return fallback
    return slug(config[key], key=key, error=error)
