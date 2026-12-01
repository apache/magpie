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

"""Claude Code's `attribution.commit` against the project's commit-attribution convention."""

import hashlib
import json
from pathlib import Path

import pytest

from setup_preflight import attribution

from .conftest import personal


def project_convention(root: Path, value: str) -> None:
    path = root / ".apache-magpie-overrides" / "commit-attribution.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'convention = "{value}"\n', encoding="utf-8")


def personal_convention(root: Path, value: str) -> None:
    layer = personal(root)
    layer.mkdir(parents=True, exist_ok=True)
    (layer / "commit-attribution.toml").write_text(f'convention = "{value}"\n', encoding="utf-8")


def local_settings(root: Path, data: dict) -> Path:
    path = root / ".claude" / "settings.local.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_default_is_generated_by(project: Path) -> None:
    assert attribution.resolve(project) == "generated-by"


def test_project_wins_over_personal(project: Path) -> None:
    project_convention(project, "assisted-by")
    personal_convention(project, "co-authored-by")
    assert attribution.resolve(project) == "assisted-by"


def test_contributor_choice_defers_to_personal(project: Path) -> None:
    project_convention(project, "contributor-choice")
    personal_convention(project, "none")
    assert attribution.resolve(project) == "none"


@pytest.mark.parametrize("bad", ["bogus", "contributor-choice"])
def test_unknown_or_unresolved_fails_closed(project: Path, bad: str) -> None:
    personal_convention(project, bad)
    assert attribution.resolve(project) == "generated-by"


def test_unparsable_project_file_fails_closed(project: Path) -> None:
    path = project / ".apache-magpie-overrides" / "commit-attribution.toml"
    path.parent.mkdir(parents=True)
    path.write_text("convention = [", encoding="utf-8")
    personal_convention(project, "none")
    assert attribution.resolve(project) == "generated-by"


def test_check_missing_when_no_settings(project: Path) -> None:
    answer = attribution.check(project)
    assert answer["status"] == "missing"
    assert answer["wanted"] == "Generated-by: Claude Code"


def test_check_in_sync_and_differs(project: Path) -> None:
    local_settings(project, {"attribution": {"commit": "Generated-by: Claude Code"}})
    assert attribution.check(project)["status"] == "in-sync"
    project_convention(project, "none")
    answer = attribution.check(project)
    assert answer["status"] == "differs"
    assert answer["wanted"] == ""


def test_check_uses_supplied_content(project: Path) -> None:
    supplied = json.dumps({"attribution": {"commit": "Generated-by: Claude Code"}})
    assert attribution.check(project, supplied)["status"] == "in-sync"


def test_custom_is_never_written(project: Path, tmp_path: Path) -> None:
    project_convention(project, "custom")
    answer = attribution.check(project)
    assert answer["status"] == "custom"
    assert answer["wanted"] is None
    with pytest.raises(ValueError):
        attribution.merge(project, tmp_path / "out.json")


def test_merge_keeps_other_keys(project: Path, tmp_path: Path) -> None:
    local_settings(
        project,
        {"enabledPlugins": {"x@y": False}, "attribution": {"pr": "keep me", "commit": "old"}},
    )
    out = tmp_path / "merged.json"
    answer = attribution.merge(project, out)
    text = out.read_text(encoding="utf-8")
    assert answer["sha256"] == hashlib.sha256(text.encode()).hexdigest()
    merged = json.loads(text)
    assert merged["enabledPlugins"] == {"x@y": False}
    assert merged["attribution"] == {"pr": "keep me", "commit": "Generated-by: Claude Code"}


def test_cli_check(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert attribution.main(["check", "--project-root", str(project)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "missing"


def test_check_reports_hook_option(project: Path) -> None:
    assert attribution.check(project)["hook_option"] is None
    local_settings(
        project,
        {"pluginConfigs": {attribution.PLUGIN: {"options": {"attribution_hook": False}}}},
    )
    assert attribution.check(project)["hook_option"] is False


def test_merge_hook_off_keeps_other_options(project: Path, tmp_path: Path) -> None:
    local_settings(project, {"pluginConfigs": {attribution.PLUGIN: {"options": {"other": 1}}, "x": {}}})
    out = tmp_path / "merged.json"
    attribution.merge(project, out, hook_off=True)
    merged = json.loads(out.read_text(encoding="utf-8"))
    assert merged["pluginConfigs"][attribution.PLUGIN]["options"] == {"other": 1, "attribution_hook": False}
    assert merged["pluginConfigs"]["x"] == {}


def test_merge_leaves_hook_on_by_default(project: Path, tmp_path: Path) -> None:
    out = tmp_path / "merged.json"
    attribution.merge(project, out)
    assert "pluginConfigs" not in json.loads(out.read_text(encoding="utf-8"))
