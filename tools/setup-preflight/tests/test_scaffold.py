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

"""`setup-scaffold` copies the template without overwriting or following links."""

import json

import pytest

from setup_preflight import scaffold


def _template(tmp_path):
    template = tmp_path / "template"
    (template / "nested").mkdir(parents=True)
    (template / "a.md").write_text("a\n", encoding="utf-8")
    (template / "nested" / "b.md").write_text("b\n", encoding="utf-8")
    (template / ".gitignore").write_text("ignored\n", encoding="utf-8")
    (template / "contributor-identities.md").write_text("personal\n", encoding="utf-8")
    (template / "user.md").write_text("personal\n", encoding="utf-8")
    return template


def test_a_fresh_scaffold_copies_the_template(tmp_path):
    dest = tmp_path / "overrides"
    report = scaffold.run(_template(tmp_path), dest, write=True)
    assert report["action"] == "create"
    assert report["copied"] == ["a.md"]
    assert (dest / "a.md").read_text(encoding="utf-8") == "a\n"
    assert not (dest / "nested").exists()
    assert not (dest / "user.md").exists()
    assert not (dest / ".gitignore").exists()
    assert not (dest / "contributor-identities.md").exists()


def test_an_existing_file_is_never_overwritten(tmp_path):
    template = _template(tmp_path)
    dest = tmp_path / "overrides"
    dest.mkdir()
    (dest / "a.md").write_text("keep\n", encoding="utf-8")
    report = scaffold.run(template, dest, write=True)
    assert report["action"] == "merge"
    assert report["skipped_existing"] == ["a.md"]
    assert report["copied"] == []
    assert (dest / "a.md").read_text(encoding="utf-8") == "keep\n"


def test_an_extra_exclude_is_honoured(tmp_path):
    dest = tmp_path / "overrides"
    report = scaffold.run(_template(tmp_path), dest, excludes={"a.md"}, write=True)
    assert report["excluded"] == [".gitignore", "a.md", "contributor-identities.md", "nested/", "user.md"]
    assert not (dest / "a.md").exists()


def test_a_template_symlink_is_refused_not_followed(tmp_path):
    template = _template(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_text("secret\n", encoding="utf-8")
    (template / "link.md").symlink_to(elsewhere)
    dest = tmp_path / "overrides"
    report = scaffold.run(template, dest, write=True)
    assert report["symlinks_refused"] == ["link.md"]
    assert not (dest / "link.md").exists()


def test_a_symlinked_destination_is_refused(tmp_path):
    template = _template(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    dest = tmp_path / "overrides"
    dest.symlink_to(elsewhere)
    with pytest.raises(scaffold.Refused, match="symlink"):
        scaffold.run(template, dest, write=True)
    assert list(elsewhere.iterdir()) == []


def test_without_write_nothing_is_created(tmp_path):
    dest = tmp_path / "overrides"
    report = scaffold.run(_template(tmp_path), dest, write=False)
    assert report["copied"] == ["a.md"]
    assert not dest.exists()


def test_cli_refusal_reports_json_on_stdout(tmp_path, capsys):
    dest = tmp_path / "overrides"
    dest.write_text("not a directory\n", encoding="utf-8")
    code = scaffold.main(["--template", str(_template(tmp_path)), "--dest", str(dest), "--write"])
    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["action"] == "refuse"
    assert "not a directory" in payload["error"]
