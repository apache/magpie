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

import pytest

from pr_management.config import upstream_github_url, upstream_pr_url


def test_upstream_pr_url_uses_configured_repository() -> None:
    assert upstream_pr_url("apache/airflow", 42) == "https://github.com/apache/airflow/pull/42"


def test_upstream_github_url_rewrites_fork_url_and_preserves_suffix() -> None:
    assert (
        upstream_github_url("apache/airflow", "https://github.com/potiuk/airflow/pull/42#discussion_r1")
        == "https://github.com/apache/airflow/pull/42#discussion_r1"
    )


def test_upstream_pr_url_requires_repository() -> None:
    with pytest.raises(ValueError, match="upstream_repo"):
        upstream_pr_url(None, 42)


def test_upstream_pr_url_uses_fallback_without_repository() -> None:
    assert (
        upstream_pr_url(None, 42, "https://github.com/potiuk/airflow/pull/42")
        == "https://github.com/potiuk/airflow/pull/42"
    )


def test_upstream_github_url_uses_original_without_repository() -> None:
    url = "https://github.com/potiuk/airflow/pull/42"
    assert upstream_github_url(None, url) == url
