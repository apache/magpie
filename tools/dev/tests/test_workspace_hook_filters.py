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

"""The workspace static-check hooks must fire on every workspace member.

The hooks discover their members from the root ``pyproject.toml`` and run the
check across all of them, so the ``files:`` filter only decides when to start.
A filter that names only ``tools/src`` and ``tools/tests`` leaves the other
layouts unchecked on a pull request, which is how a formatting break reached
``main`` in #2199 (tracked in #2201).

The paths come from ``git ls-files`` filtered by the workspace members, so a
new member, or a new layout inside an existing one, cannot slip past silently.
"""

import re
import subprocess
import tomllib
from pathlib import Path, PurePosixPath

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]

HOOKS = ("workspace-ruff-check", "workspace-ruff-format", "workspace-ty")

# Markdown-only changes under the members still skip the static checks on
# purpose; widening the filter must not start running them.
MARKDOWN_ONLY_PATH = "plugins/magpie-setup/skills/setup/SKILL.md"


def hook_block(hook_id: str) -> str:
    text = (REPO_ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    return text.split(f"- id: {hook_id}\n", 1)[1].split("- id:", 1)[0]


def files_pattern(hook_id: str) -> str:
    block = hook_block(hook_id)
    match = re.search(r"files: (.+)", block)
    assert match is not None
    return match.group(1)


def workspace_members() -> tuple[str, ...]:
    root = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return tuple(root["tool"]["uv"]["workspace"]["members"])


def checked_paths() -> list[str]:
    tracked = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split("\0")
    members = workspace_members()
    return [
        path
        for path in tracked
        if path.endswith((".py", "pyproject.toml"))
        and any(path == member or path.startswith(f"{member}/") for member in members)
    ]


def test_every_workspace_static_check_fires_on_every_member():
    paths = checked_paths()
    assert paths, "no tracked Python under a workspace member"
    for hook in HOOKS:
        pattern = files_pattern(hook)
        for path in paths:
            assert re.match(pattern, path), f"{hook} would skip {path}"
        assert re.match(pattern, "tools/dev/run-workspace-check.sh"), hook


def test_markdown_only_changes_skip_the_static_checks():
    for hook in HOOKS:
        assert not re.match(files_pattern(hook), MARKDOWN_ONLY_PATH), hook


def test_pytest_hook_passes_external_markdown_inputs_to_the_selector():
    block = hook_block("workspace-pytest")
    files = re.search(r"^        files: (.+)$", block, re.M)
    exclude = re.search(r"^        exclude: (.+)$", block, re.M)

    def included(path):
        return (files is None or re.search(files.group(1), path)) and (
            exclude is None or not re.search(exclude.group(1), path)
        )

    for path in (
        "tools/gmail/operations.md",
        "organizations/ASF/organization.md",
        "docs/setup/secure-agent-setup.md",
        "plugins/magpie-setup/templates/adversarial-review.md",
        "tools/example/.claude-plugin/plugin.json",
    ):
        assert included(path), path
    # The selector reads these by content against the base, so a version-only
    # bump runs nothing and a lock change runs only the members it reaches.
    for path in ("pyproject.toml", "uv.lock"):
        assert included(path), path
    # CI runs every member for a workflow edit; local commits must not.
    for path in (".github/workflows/ci.yml", ".github/workflows/tests.yml"):
        assert not included(path), path


def test_doc_sync_runs_even_when_no_changed_path_remains():
    """A deleted family install page still needs to fail the whole-tree check."""
    block = hook_block("check-doc-sync")
    assert re.search(r"^        always_run: true$", block, re.M)
    assert re.search(r"^        pass_filenames: false$", block, re.M)
    assert not re.search(r"^        files:", block, re.M)


@pytest.mark.parametrize(
    ("hook", "member"),
    [
        ("vetted-ops-doc-tests", "tools/vetted-ops"),
        ("dev-doc-tests", "tools/dev"),
        ("security-management-doc-tests", "tools/security-management"),
    ],
)
def test_markdown_runs_a_members_doc_tests_and_not_its_whole_suite(hook, member):
    """Only these members' `repo_docs` tests scan the docs; the rest of their suites take minutes."""
    block = hook_block(hook)
    assert f"{member}/tests -m repo_docs" in block
    for path in ("README.md", "docs/modes.md", f"{member}/README.md", MARKDOWN_ONLY_PATH):
        assert re.search(files_pattern(hook), path), path
    tool = tomllib.loads((REPO_ROOT / member / "pyproject.toml").read_text(encoding="utf-8"))["tool"]
    reads = tool.get("magpie", {}).get("checks", {}).get("reads", [])
    for path in ("README.md", "docs/modes.md", f"{member}/README.md", MARKDOWN_ONLY_PATH):
        assert not [r for r in reads if PurePosixPath(path).full_match(r)], path
    assert any(m.startswith("repo_docs:") for m in tool["pytest"]["ini_options"]["markers"])


def hook_priorities() -> dict[str, int | None]:
    """Each hook of the config with its `priority` (None: it runs alone, in file order)."""
    text = (REPO_ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    priorities: dict[str, int | None] = {}
    for hook_id in re.findall(r"^ +- id: (\S+)$", text, re.M):
        found = re.search(r"^ +priority: (\d+)$", hook_block(hook_id), re.M)
        priorities[hook_id] = int(found.group(1)) if found else None
    return priorities


# Hooks that write tracked files, by what their `entry` or upstream default does.
WRITING_HOOKS = (
    "doctoc",
    "add-license-headers",
    "end-of-file-fixer",
    "mixed-line-ending",
    "trailing-whitespace",
    "vendor-neutrality-score",
    "check-family-plugins",
    "check-shared-blocks",
    "skill-surface-hash",
    "check-companion-skills",
    "check-skill-config",
    "render-wizard",
    "render-preflight-fixtures",
    "sync-hook-managers",
    "generate-labeler-config",
)


def test_a_hook_that_writes_files_never_runs_beside_another():
    priorities = hook_priorities()
    for hook in WRITING_HOOKS:
        assert priorities[hook] is None, f"{hook} writes files: it must run alone"
    for hook, priority in priorities.items():
        if priority is not None:
            entry = re.search(r"entry: (.+)", hook_block(hook))
            assert not entry or not re.search(r"--(fix|in-place|write)\b", entry.group(1)), hook


def test_the_long_test_run_starts_after_the_quick_checks():
    priorities = hook_priorities()
    pytest_priority = priorities.pop("workspace-pytest")
    assert pytest_priority is not None
    assert all(p is None or p < pytest_priority for p in priorities.values())
