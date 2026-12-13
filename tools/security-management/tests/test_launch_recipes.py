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

import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
OLD_LAUNCH = "uv run --project <framework>/tools/security-management"
NEW_LAUNCH = "uvx --from <framework>/tools/security-management"
SECURITY_SKILLS_DIR = REPO / "plugins" / "magpie-security" / "skills"
TOOL_README = REPO / "tools" / "security-management" / "README.md"
PYPROJECT = TOOL_README.with_name("pyproject.toml")
BUILD_CACHE_DIRS = {"__pycache__", "build", "dist", "htmlcov", "node_modules", "site"}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def _is_scannable(path: Path) -> bool:
    directories = path.relative_to(REPO).parts[:-1]
    return not any(part.startswith(".") or part in BUILD_CACHE_DIRS for part in directories)


def _recipe_roots() -> list[Path]:
    config = tomllib.loads(_read(PYPROJECT))
    reads = config["tool"]["magpie"]["checks"]["reads"]
    suffix = "/**/*.md"
    roots = [REPO / entry.removesuffix(suffix) for entry in reads if entry.endswith(suffix)]
    assert roots, "no Markdown recipe roots are declared in pyproject.toml"
    return roots


def test_security_management_recipes_use_uvx() -> None:
    files = []
    for root in _recipe_roots():
        assert root.is_dir(), f"recipe root is missing: {root.relative_to(REPO)}"
        root_files = [path for path in root.rglob("*.md") if _is_scannable(path)]
        assert root_files, f"no Markdown files were read from {root.relative_to(REPO)}"
        files.extend(root_files)

    files = sorted(set(files))
    contents = [(path, _read(path)) for path in files]

    old = [path.relative_to(REPO) for path, content in contents if OLD_LAUNCH in content]
    assert old == []

    skill_files = sorted(SECURITY_SKILLS_DIR.rglob("*.md"))
    assert any(NEW_LAUNCH in _read(path) for path in skill_files)
    assert NEW_LAUNCH in _read(TOOL_README)
