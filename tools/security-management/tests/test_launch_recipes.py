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
"""The documented launcher keeps uv's environment out of the source tree."""

from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
OLD_LAUNCH = "uv run --project <framework>/tools/security-management"
NEW_LAUNCH = "uvx --from <framework>/tools/security-management"
SECURITY_SKILLS_DIR = REPO / "plugins" / "magpie-security" / "skills"
TOOL_README = REPO / "tools" / "security-management" / "README.md"
RECIPE_DIRS = (
    SECURITY_SKILLS_DIR,
    REPO / "tools" / "skill-evals" / "evals",
)
RECIPE_FILES = (
    REPO / "plugins" / "magpie-security-tools" / "tools" / "security-management" / "README.md",
    REPO / "tools" / "gmail" / "draft-backends.md",
    REPO / "tools" / "mail-source" / "contract.md",
    TOOL_README,
    REPO / "tools" / "skill-evals" / "README.md",
    REPO / "tools" / "spec-loop" / "specs" / "security-issue-lifecycle.md",
)
BUILD_CACHE_DIRS = {"__pycache__", "build", "dist", "htmlcov", "node_modules", "site"}


def _markdown_files(path: Path) -> list[Path]:
    return sorted(path.rglob("*.md")) if path.is_dir() else [path]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def _is_scannable(path: Path) -> bool:
    directories = path.relative_to(REPO).parts[:-1]
    return not any(part.startswith(".") or part in BUILD_CACHE_DIRS for part in directories)


def test_recipe_paths_exist() -> None:
    for path in RECIPE_DIRS:
        assert path.is_dir(), f"recipe directory is missing: {path.relative_to(REPO)}"
    for path in RECIPE_FILES:
        assert path.is_file(), f"recipe file is missing: {path.relative_to(REPO)}"


def test_security_management_recipes_use_uvx() -> None:
    files = sorted(path for path in REPO.rglob("*.md") if _is_scannable(path))
    contents = [(path, _read(path)) for path in files]
    assert contents, "no Markdown files were read"

    old = [path.relative_to(REPO) for path, content in contents if OLD_LAUNCH in content]
    assert old == []

    skill_files = _markdown_files(SECURITY_SKILLS_DIR)
    assert any(NEW_LAUNCH in _read(path) for path in skill_files)
    assert NEW_LAUNCH in _read(TOOL_README)
