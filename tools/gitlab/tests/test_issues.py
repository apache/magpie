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

import json

import pytest

from magpie_gitlab.client import GitLabError, load_config
from magpie_gitlab.issues import (
    close_issue,
    comment_issue,
    create_issue,
    edit_issue,
    get_issue,
    label_issue,
    list_issues,
)

from .conftest import build_mock_response


def test_list_issues(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response([{"id": 1, "title": "Issue 1"}])
    cfg = load_config()
    res = list_issues("group/project", cfg)
    assert len(res) == 1
    assert res[0]["title"] == "Issue 1"

    req = mock_urlopen.call_args[0][0]
    assert (
        req.full_url
        == "https://gitlab.example.com/api/v4/projects/group%2Fproject/issues?state=opened&per_page=100"
    )


def test_list_issues_limit(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response([{"id": 1}, {"id": 2}])
    cfg = load_config()
    res = list_issues("group/project", cfg, limit=2)
    assert len(res) == 2


def test_get_issue(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response({"id": 1, "title": "Issue 1"})
    cfg = load_config()
    res = get_issue("group/project", 1, cfg)
    assert res["id"] == 1

    req = mock_urlopen.call_args[0][0]
    assert req.full_url == "https://gitlab.example.com/api/v4/projects/group%2Fproject/issues/1"


def test_create_issue(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response({"iid": 10})
    cfg = load_config()
    res = create_issue("group/project", cfg, title="Bug", description="Details", labels=["bug", "triage"])
    assert res["iid"] == 10
    req = mock_urlopen.call_args[0][0]
    assert req.get_method() == "POST"
    assert req.full_url == "https://gitlab.example.com/api/v4/projects/group%2Fproject/issues"
    assert json.loads(req.data.decode("utf-8")) == {
        "title": "Bug",
        "description": "Details",
        "labels": "bug,triage",
    }


def test_edit_issue(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response({"iid": 10})
    cfg = load_config()
    edit_issue("group/project", 10, cfg, title="New title")
    req = mock_urlopen.call_args[0][0]
    assert req.get_method() == "PUT"
    assert req.full_url == "https://gitlab.example.com/api/v4/projects/group%2Fproject/issues/10"
    assert json.loads(req.data.decode("utf-8")) == {"title": "New title"}


def test_edit_issue_requires_field(mock_env):
    cfg = load_config()
    with pytest.raises(GitLabError, match="at least one of title or description"):
        edit_issue("group/project", 10, cfg)


def test_label_issue(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response({"iid": 10})
    cfg = load_config()
    label_issue("group/project", 10, cfg, add_labels=["bug"], remove_labels=["triage"])
    req = mock_urlopen.call_args[0][0]
    assert req.get_method() == "PUT"
    assert json.loads(req.data.decode("utf-8")) == {"add_labels": "bug", "remove_labels": "triage"}


def test_label_issue_requires_field(mock_env):
    cfg = load_config()
    with pytest.raises(GitLabError, match="at least one of add_labels or remove_labels"):
        label_issue("group/project", 10, cfg)


def test_comment_issue(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response({"id": 99})
    cfg = load_config()
    comment_issue("group/project", 10, cfg, body="Thanks for reporting")
    req = mock_urlopen.call_args[0][0]
    assert req.get_method() == "POST"
    assert req.full_url == "https://gitlab.example.com/api/v4/projects/group%2Fproject/issues/10/notes"
    assert json.loads(req.data.decode("utf-8")) == {"body": "Thanks for reporting"}


def test_close_issue(mock_urlopen, mock_env):
    mock_urlopen.return_value = build_mock_response({"iid": 10, "state": "closed"})
    cfg = load_config()
    close_issue("group/project", 10, cfg)
    req = mock_urlopen.call_args[0][0]
    assert req.get_method() == "PUT"
    assert json.loads(req.data.decode("utf-8")) == {"state_event": "close"}
