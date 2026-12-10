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

"""`setup-user-write` copies the per-user template without overwriting it."""

import json

import pytest

from setup_preflight import user_write


def _template(tmp_path):
    path = tmp_path / "template.md"
    path.write_text("# Per-user configuration\n\n- `role_flags`: TODO\n", encoding="utf-8")
    return path


def test_a_fresh_copy_is_written(tmp_path):
    template = _template(tmp_path)
    dest = tmp_path / "config" / "user.md"
    report = user_write.run(template, dest, write=True)
    assert report["action"] == "create" and report["copied"] is True
    assert dest.read_text(encoding="utf-8") == template.read_text(encoding="utf-8")
    assert dest.stat().st_mode & 0o777 == 0o600
    assert dest.parent.stat().st_mode & 0o777 == 0o700


def test_an_existing_file_is_left_alone(tmp_path):
    template = _template(tmp_path)
    dest = tmp_path / "user.md"
    dest.write_text("keep\n", encoding="utf-8")
    report = user_write.run(template, dest, write=True)
    assert report["action"] == "unchanged" and report["copied"] is False
    assert dest.read_text(encoding="utf-8") == "keep\n"


def test_without_write_nothing_is_created(tmp_path):
    template = _template(tmp_path)
    dest = tmp_path / "config" / "user.md"
    report = user_write.run(template, dest, write=False)
    assert report["action"] == "would-create"
    assert not dest.exists()


def test_a_symlinked_template_is_refused(tmp_path):
    target = _template(tmp_path)
    template = tmp_path / "link.md"
    template.symlink_to(target)
    with pytest.raises(user_write.Refused, match="symlink"):
        user_write.run(template, tmp_path / "user.md", write=True)


def test_a_symlinked_destination_is_refused(tmp_path):
    template = _template(tmp_path)
    elsewhere = tmp_path / "elsewhere.md"
    elsewhere.write_text("keep\n", encoding="utf-8")
    dest = tmp_path / "user.md"
    dest.symlink_to(elsewhere)
    with pytest.raises(user_write.Refused, match="symlink"):
        user_write.run(template, dest, write=True)
    assert elsewhere.read_text(encoding="utf-8") == "keep\n"


def test_a_missing_template_is_refused(tmp_path):
    with pytest.raises(user_write.Refused, match="does not exist"):
        user_write.run(tmp_path / "missing.md", tmp_path / "user.md", write=True)


def test_cli_refusal_reports_json_on_stdout(tmp_path, capsys):
    code = user_write.main(
        ["--template", str(tmp_path / "missing.md"), "--dest", str(tmp_path / "user.md"), "--write"]
    )
    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["action"] == "refuse"
    assert "does not exist" in payload["error"]
