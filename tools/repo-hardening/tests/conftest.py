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

"""Fixture repositories for the file checks.

The trees under ``fixtures/repos/`` are stored so that no tool of this
repository mistakes them for its own configuration: a path part ``dot-x``
stands for ``.x`` (``dot-github`` for ``.github``) and a ``.fixture`` suffix
is dropped (``pyproject.toml.fixture``).  :func:`materialize` copies a tree
into a temporary directory under its real names.
"""

import importlib
import shutil
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

FIXTURES = Path(__file__).parent / "fixtures" / "repos"


def _real_name(part: str) -> str:
    if part.startswith("dot-"):
        part = "." + part[len("dot-") :]
    return part.removesuffix(".fixture")


def materialize(name: str, dest: Path) -> Path:
    """Copy fixture repository *name* into *dest* under its real file names."""
    source = FIXTURES / name
    for path in sorted(source.rglob("*")):
        if not path.is_file():
            continue
        rel = Path(*(_real_name(part) for part in path.relative_to(source).parts))
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    return dest


@pytest.fixture
def fixture_repo(tmp_path: Path):
    """Factory: ``fixture_repo("hardened")`` returns the materialized checkout."""

    def make(name: str) -> Path:
        return materialize(name, tmp_path / name)

    return make


@pytest.fixture(scope="session")
def shared_repo(tmp_path_factory):
    """Factory like :func:`fixture_repo`, materialized once per session; do not modify the tree."""
    made: dict[str, Path] = {}

    def make(name: str) -> Path:
        if name not in made:
            made[name] = materialize(name, tmp_path_factory.mktemp(name))
        return made[name]

    return make


@pytest.fixture
def vetted_ops(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], ModuleType]:
    """Import a module of `tools/vetted-ops` from the source tree.

    This member does not depend on that package, and CI installs only what a
    member declares. `reads` in `pyproject.toml` lists the files used.
    """
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "vetted-ops" / "src"))
    return lambda name: importlib.import_module(f"vetted_ops.{name}")
