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

"""The security-model implementation's plugin reminder: missing, stale, rubric changed, and silence."""

import json
from pathlib import Path

import pytest

from setup_preflight import sections
from setup_preflight import threat_model_companion as tmc

COMMIT = "192fd60cd0afe8851128ce4c68ed68c174c11948"
NEWER = "a" * 40
PLUGIN = tmc.IMPLEMENTATIONS["alpha-omega"]["plugin"]


def _configure(root: Path, body: str) -> None:
    path = root / ".apache-magpie-overrides" / "security-model.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# Security model\n\n### Implementation\n\n```yaml\n{body}```\n", encoding="utf-8")


@pytest.fixture(autouse=True)
def alpha_omega(project: Path) -> None:
    """Most cases are about the one plugin-backed implementation; the neutrality cases reconfigure."""
    _configure(
        project, "security_model:\n  implementation: alpha-omega\n  rubric: https://example.org/rubric\n"
    )


def _install(config: Path, entries: list[dict[str, object]]) -> None:
    plugins = config / "plugins"
    plugins.mkdir(parents=True, exist_ok=True)
    (plugins / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {PLUGIN: entries}}), encoding="utf-8"
    )


def _user_install(config: Path, version: str = "1.2.1", commit: str = COMMIT) -> None:
    _install(config, [{"scope": "user", "version": version, "gitCommitSha": commit}])


def _marketplace(config: Path, version: str = "1.2.1", commit: str = COMMIT) -> None:
    clone = config / "plugins" / "marketplaces" / "threat-model"
    (clone / ".claude-plugin").mkdir(parents=True)
    (clone / ".claude-plugin" / "marketplace.json").write_text(
        json.dumps({"name": "threat-model", "plugins": [{"name": "threat-model", "version": version}]}),
        encoding="utf-8",
    )
    (clone / ".git" / "refs" / "heads").mkdir(parents=True)
    (clone / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (clone / ".git" / "refs" / "heads" / "main").write_text(commit + "\n", encoding="utf-8")
    (config / "plugins" / "known_marketplaces.json").write_text(
        json.dumps({"threat-model": {"installLocation": str(clone)}}), encoding="utf-8"
    )


def _model(root: Path, rubric: str) -> None:
    path = root / "docs" / "security" / "threat-model.md"
    path.parent.mkdir(parents=True)
    path.write_text(
        f"## 1.1 Header\n\n| Field | Value |\n|---|---|\n| Project | Example |\n| Rubric | {rubric} |\n",
        encoding="utf-8",
    )


@pytest.fixture
def config(tmp_path: Path) -> Path:
    return tmp_path / "claude"


def codes(
    project: Path, config: Path, skill: str = "model-verify", harness: str | None = "claude"
) -> list[str]:
    return [f.code for f in tmc.findings(project, skill, harness, config)]


def test_missing_when_no_install_applies(project: Path, config: Path) -> None:
    _install(config, [{"scope": "project", "projectPath": "/somewhere/else", "version": "1.2.1"}])
    [finding] = tmc.findings(project, "model-prepare", "claude", config)
    assert finding.code == "threat-model-missing"
    assert finding.facts["implementation"] == "alpha-omega"
    assert finding.facts["install"] == [
        "/plugin marketplace add alpha-omega-security/threat-model",
        "/plugin install threat-model@threat-model",
    ]
    assert finding.section in sections.available()


def test_a_project_install_for_this_checkout_counts(project: Path, config: Path) -> None:
    _install(
        config,
        [{"scope": "project", "projectPath": str(project), "version": "1.2.1", "gitCommitSha": COMMIT}],
    )
    _marketplace(config)
    assert codes(project, config) == []


def test_up_to_date_and_matching_is_silent(project: Path, config: Path) -> None:
    _user_install(config)
    _marketplace(config)
    _model(project, f"Alpha-Omega threat-model 1.2.1 @ {COMMIT[:7]}")
    assert codes(project, config) == []


@pytest.mark.parametrize(("version", "commit"), [("1.3.0", COMMIT), ("1.2.1", NEWER)])
def test_stale_when_the_marketplace_moved(project: Path, config: Path, version: str, commit: str) -> None:
    _user_install(config)
    _marketplace(config, version=version, commit=commit)
    [finding] = tmc.findings(project, "model-update", "claude", config)
    assert finding.code == "threat-model-stale"
    assert finding.facts["marketplace"] == {"version": version, "commit": commit}


def test_stale_reads_a_packed_head(project: Path, config: Path) -> None:
    _user_install(config)
    _marketplace(config)
    git = config / "plugins" / "marketplaces" / "threat-model" / ".git"
    (git / "refs" / "heads" / "main").unlink()
    (git / "packed-refs").write_text(f"# pack-refs\n{NEWER} refs/heads/main\n", encoding="utf-8")
    assert codes(project, config) == ["threat-model-stale"]


def test_rubric_changed_when_the_model_records_another_copy(project: Path, config: Path) -> None:
    _user_install(config, version="1.3.0", commit=NEWER)
    _marketplace(config, version="1.3.0", commit=NEWER)
    _model(project, f"Alpha-Omega threat-model 1.2.1 @ {COMMIT[:7]}")
    [finding] = tmc.findings(project, "issue-triage", "claude", config)
    assert finding.code == "threat-model-rubric-changed"
    assert finding.facts["model"] == {
        "path": "docs/security/threat-model.md",
        "name": "Alpha-Omega threat-model",
        "version": "1.2.1",
        "commit": COMMIT[:7],
    }


def test_a_header_without_a_version_is_left_to_model_verify(project: Path, config: Path) -> None:
    _user_install(config)
    _marketplace(config)
    _model(project, "Alpha-Omega threat-model, §1.1 to §1.19")
    assert codes(project, config) == []


@pytest.mark.parametrize("harness", [None, "codex", "antigravity"])
def test_silent_off_claude_code(project: Path, config: Path, harness: str | None) -> None:
    assert codes(project, config, harness=harness) == []


@pytest.mark.parametrize("skill", ["issue-import", "pr-triage", "model-verify-extra"])
def test_silent_for_other_skills(project: Path, config: Path, skill: str) -> None:
    assert codes(project, config, skill=skill) == []


def test_mirror_names_count(project: Path, config: Path) -> None:
    _install(config, [])
    assert codes(project, config, skill="magpie-security-issue-invalidate") == ["threat-model-missing"]


def test_no_plugin_record_at_all_is_missing(project: Path, config: Path) -> None:
    assert not (config / "plugins" / "installed_plugins.json").exists()
    assert codes(project, config) == ["threat-model-missing"]


def test_silent_when_the_record_is_malformed(project: Path, config: Path) -> None:
    (config / "plugins").mkdir(parents=True)
    (config / "plugins" / "installed_plugins.json").write_text("{not json", encoding="utf-8")
    assert codes(project, config) == []
    (config / "plugins" / "installed_plugins.json").write_text('{"plugins": []}', encoding="utf-8")
    assert codes(project, config) == []


def test_silent_when_the_record_is_unreadable(project: Path, config: Path) -> None:
    (config / "plugins" / "installed_plugins.json").mkdir(parents=True)  # exists, read fails
    assert codes(project, config) == []


def test_an_unreadable_marketplace_skips_only_the_stale_check(project: Path, config: Path) -> None:
    _user_install(config, version="1.3.0", commit=NEWER)
    _model(project, f"Alpha-Omega threat-model 1.2.1 @ {COMMIT[:7]}")
    assert codes(project, config) == ["threat-model-rubric-changed"]


def test_record_reminder_silences_the_same_facts_until_they_change(project: Path, config: Path) -> None:
    _install(config, [])
    assert codes(project, config) == ["threat-model-missing"]
    tmc.record_reminder(project, config)
    assert codes(project, config) == []
    _user_install(config)
    _marketplace(config, version="1.3.0")
    assert codes(project, config) == ["threat-model-stale"]


def test_claude_config_dir_is_honoured(tmp_path: Path) -> None:
    assert tmc.claude_dir({"CLAUDE_CONFIG_DIR": str(tmp_path)}) == tmp_path


@pytest.mark.parametrize(
    "body",
    [
        None,
        "security_model:\n  implementation: built-in\n",
        "security_model:\n  rubric: https://example.org/rubric\n",
        "security_model:\n  implementation: some-future-tool\n",
    ],
    ids=["no-config", "built-in", "no-implementation-key", "unknown"],
)
def test_no_plugin_backed_implementation_recommends_nothing(
    project: Path, config: Path, body: str | None
) -> None:
    if body is None:
        (project / ".apache-magpie-overrides" / "security-model.md").unlink()
    else:
        _configure(project, body)
    assert tmc.implementation(project) in {"built-in", "some-future-tool"}
    assert codes(project, config) == []


def test_a_pin_from_another_implementation_is_left_to_model_verify(project: Path, config: Path) -> None:
    _user_install(config, version="1.3.0", commit=NEWER)
    _marketplace(config, version="1.3.0", commit=NEWER)
    _model(project, f"Other rubric 2.0 @ {COMMIT[:7]}")
    assert codes(project, config) == []


def test_the_implementation_is_read_from_the_committed_layer(project: Path) -> None:
    assert tmc.implementation(project) == "alpha-omega"
