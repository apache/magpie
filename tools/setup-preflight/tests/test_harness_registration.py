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

"""Project Magpie registrations are separate from the shell's active harness."""

import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

from setup_preflight import harness

CANONICAL = Path(".agents/skills/magpie-setup")
SOURCE = Path("plugins/magpie-setup/skills/setup")
DETECTOR = CANONICAL.with_name("magpie-setup-detect-harness")


def test_standalone_target_paths_follow_the_setup_registry() -> None:
    skills = Path(__file__).resolve().parents[3] / "plugins/magpie-setup/skills"
    status = runpy.run_path(str(skills / "status/scripts/collect_status.py"))
    targets, source = status["load_agent_targets"]()
    assert source == "agents.md"
    assert harness.PROJECT_TARGETS == {key: directory for key, directory, _, _ in targets}
    assert [key for key, _, kind, _ in targets if kind == "canonical"] == ["universal"]


def bootstrap(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text("---\nname: setup\nfamily: setup\n---\n", encoding="utf-8")


def link(path: Path, destination: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(destination, target_is_directory=True)


def test_adopter_bootstrap_and_only_wired_relays(project: Path) -> None:
    bootstrap(project / CANONICAL)
    assert harness.registered_targets(project) == ["universal"]
    for agent in ("windsurf", "claude", "github"):
        link(project / f".{agent}/skills/magpie-setup", Path("../..") / CANONICAL)
    (project / ".kiro/skills").mkdir(parents=True)
    bootstrap(project / ".grok/skills/unrelated")
    assert harness.registered_targets(project) == ["claude-code", "github", "universal", "windsurf"]


@pytest.mark.parametrize("has_bootstrap", [False, True])
def test_new_worktree_target_can_relay_the_detector_without_a_setup_relay(
    tmp_path: Path, has_bootstrap: bool
) -> None:
    project = tmp_path / "worktree"
    if has_bootstrap:
        bootstrap(project / CANONICAL)
    else:
        link(project / ".github/skills/magpie-setup", Path("../..") / CANONICAL)
    link(project / ".kiro/skills" / DETECTOR.name, Path("../..") / DETECTOR)
    assert harness.registered_targets(project) == (["universal"] if has_bootstrap else [])
    link(project / DETECTOR, Path("../../.apache-magpie/skills/setup-detect-harness"))
    snapshot = project / ".apache-magpie"
    link(snapshot, Path(".apache-magpie"))
    assert harness.registered_targets(project) == (["universal"] if has_bootstrap else [])
    snapshot.unlink()
    # Registration records the relay, even if the shared checkout is offline.
    link(snapshot, tmp_path / "main/.apache-magpie")
    assert harness.registered_targets(project) == ["kiro", "universal"]


def test_detector_link_requires_a_local_source_or_snapshot(tmp_path: Path) -> None:
    source = SOURCE.with_name("detect-harness")
    link(tmp_path / DETECTOR, Path("../..") / source)
    assert harness.registered_targets(tmp_path) == []
    bootstrap(tmp_path / source)
    assert harness.registered_targets(tmp_path) == ["universal"]


def test_local_snapshot_detector_must_resolve_inside_the_snapshot(project: Path) -> None:
    snapshot = project / ".apache-magpie"
    source = SOURCE.with_name("detect-harness")
    link(project / DETECTOR, Path("../../.apache-magpie/skills/setup-detect-harness"))
    link(snapshot / "skills/setup-detect-harness", Path("..") / source)
    assert harness.registered_targets(project) == []
    bootstrap(snapshot / source)
    assert harness.registered_targets(project) == ["universal"]


def test_detector_relay_to_an_arbitrary_location_does_not_register(project: Path) -> None:
    bootstrap(project / CANONICAL)
    link(project / ".kiro/skills" / DETECTOR.name, Path("../..") / DETECTOR)
    link(project / DETECTOR, Path("../../somewhere-else"))
    assert harness.registered_targets(project) == ["universal"]


def test_framework_link_and_relays_require_live_canonical_setup(project: Path) -> None:
    link(project / CANONICAL, Path("../..") / SOURCE)
    for agent in ("grok", "kiro"):
        link(project / f".{agent}/skills/magpie-setup", Path("../..") / CANONICAL)
    assert harness.registered_targets(project) == []
    bootstrap(project / SOURCE)
    link(project / ".github/skills/magpie-setup", Path("../..") / SOURCE)
    assert harness.registered_targets(project) == ["grok", "kiro", "universal"]


def test_empty_project_and_unrelated_skills_are_not_registrations(project: Path) -> None:
    assert harness.registered_targets(project) == []
    (project / CANONICAL).mkdir(parents=True)
    bootstrap(project / ".agents/skills/magpie-examples")
    bootstrap(project / ".claude/skills/magpie-setup")
    assert harness.registered_targets(project) == []


@pytest.mark.parametrize("entry", [".agents", ".agents/skills", str(CANONICAL), "plugins", str(SOURCE)])
def test_setup_outside_project_does_not_register(tmp_path: Path, entry: str) -> None:
    root = tmp_path / "repo"
    outside = tmp_path / "other-project"
    bootstrap(outside / CANONICAL)
    bootstrap(outside / SOURCE)
    if entry.startswith("plugins"):
        link(root / CANONICAL, Path("../..") / SOURCE)
    link(root / entry, outside / entry)
    assert harness.registered_targets(root) == []


def test_redirected_skill_file_and_redirected_relay_directory(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    bootstrap(tmp_path / "elsewhere")
    (root / CANONICAL).mkdir(parents=True)
    (root / CANONICAL / "SKILL.md").symlink_to(tmp_path / "elsewhere/SKILL.md")
    assert harness.registered_targets(root) == []
    (root / CANONICAL / "SKILL.md").unlink()
    bootstrap(root / CANONICAL)
    link(tmp_path / "elsewhere/skills/magpie-setup", Path("../..") / CANONICAL)
    link(root / ".github", tmp_path / "elsewhere")
    assert harness.registered_targets(root) == ["universal"]


@pytest.mark.parametrize(
    ("state", "env", "active", "targets"),
    [
        ("registered", {}, "unknown", ["github", "universal"]),
        ("registered", {"CODEX_THREAD_ID": "private"}, "codex", ["github", "universal"]),
        ("empty", {"AI_AGENT": "kiro-cli"}, "kiro", []),
        ("file", {}, "unknown", None),
        ("absent", {"GROK_SESSION_ID": "private"}, "grok", None),
    ],
)
def test_project_report(
    tmp_path: Path, state: str, env: dict[str, str], active: str, targets: list[str] | None
) -> None:
    root = tmp_path / "project root"
    if state == "registered":
        bootstrap(root / CANONICAL)
        link(root / ".github/skills/magpie-setup", Path("../..") / CANONICAL)
    elif state == "empty":
        root.mkdir()
    elif state == "file":
        root.touch()
    result = subprocess.run(
        [sys.executable, "-I", harness.__file__, "--project-root", str(root)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stderr == ""
    assert json.loads(result.stdout) == {
        "harness": active,
        "registered_targets": targets,
        "supported_harnesses": sorted(harness.SUPPORTED_HARNESSES),
    }
    assert root.exists() == (state != "absent")
