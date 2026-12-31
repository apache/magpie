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

"""The line between the engine and the per-harness adapters.

An adapter reaches the engine, and the engine an adapter, only through public
names; and the engine reads no harness's own configuration. A harness's
knowledge lives in its adapter and reaches the engine as an argument to
``evaluate``.
"""

import ast
from pathlib import Path

import pytest

from agent_guard.protected_home import PROTECTED_HOME_FILES

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "agent_guard"
ADAPTERS = sorted(p for p in (PACKAGE / "harnesses").glob("*.py") if p.name != "__init__.py")
#: Modules under ``harnesses/`` that are not a harness: the hook schema Claude Code and Codex share.
SHARED = {"pretooluse"}
ENGINE = sorted(PACKAGE.glob("*.py"))

#: Harness configuration the engine must leave to the adapter that owns it: a
#: list of known names, not a proof that no other one appears. The
#: ``~/.claude/magpie/`` stable path and the ``~/.claude/plugins/cache`` a
#: marketplace install links it into are where the framework itself is
#: installed, whichever harness runs, so they are not on it.
HARNESS_CONFIG = ("CLAUDE_PROJECT_DIR", "CODEX_HOME", ".codex/", "settings.local.json")


def _private_imports(path: Path, *, only_from: str | None = None) -> list[str]:
    """Private names ``path`` takes from the package: imported, or read off a module it imported.

    A module counts however it is imported: ``from .. import vetted_git``,
    ``import agent_guard`` or ``import agent_guard.vetted_git as vg``. Reading a
    public name off it is fine; a private one is reported, and so is a private
    module (``import agent_guard._x``). ``only_from`` keeps
    only names taken from that subpackage (``"harnesses"``), resolved for both
    spellings, so the engine's own ``import agent_guard.layers`` is not one.
    """

    def private(part: str) -> bool:
        return part.startswith("_") and not part.startswith("__")

    found = []
    #: Local name -> the package module it is bound to ("" is the package).
    modules: dict[str, str] = {}
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                parts = a.name.split(".")
                if parts[0] != "agent_guard":
                    continue
                owner = ".".join(parts[1:])
                if any(map(private, parts[1:])) and (only_from is None or owner.startswith(only_from)):
                    found.append(f"import {a.name}")
                # `import agent_guard.x` binds `agent_guard`; `... as y` binds `y` to `x`.
                modules[a.asname or "agent_guard"] = ".".join(parts[1:]) if a.asname else ""
        elif isinstance(node, ast.ImportFrom) and (
            node.level or (node.module or "").startswith("agent_guard")
        ):
            module = (node.module or "").removeprefix("agent_guard").lstrip(".")
            if only_from is not None and not module.startswith(only_from):
                continue
            found += [
                f"from {'.' * node.level}{node.module or ''} import {a.name}"
                for a in node.names
                if private(a.name) or any(map(private, module.split(".")))
            ]
            modules |= {a.asname or a.name: ".".join(filter(None, (module, a.name))) for a in node.names}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Attribute) and private(node.attr)):
            continue
        chain = []
        base = node.value
        while isinstance(base, ast.Attribute):
            chain.insert(0, base.attr)
            base = base.value
        if not (isinstance(base, ast.Name) and base.id in modules):
            continue
        if any(map(private, (*modules[base.id].split("."), *chain))):
            continue  # reported at the first private name in the chain
        owner = ".".join(filter(None, (modules[base.id], *chain)))
        if only_from is not None and not owner.startswith(only_from):
            continue
        found.append(".".join((base.id, *chain, node.attr)))
    return found


def _sandbox_without_ask(path: Path) -> list[int]:
    """Lines where ``path`` hands ``evaluate`` a sandbox without a literal ``can_ask=True``.

    ``evaluate`` is recognised by its own name, by an ``as`` alias of it, or
    read off any module (``agent_guard.evaluate``); a call through a variable
    assigned from it is not.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = {"evaluate"} | {
        a.asname
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for a in node.names
        if a.name == "evaluate" and a.asname
    }
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (
            (isinstance(func, ast.Name) and func.id in names)
            or (isinstance(func, ast.Attribute) and func.attr == "evaluate")
        ):
            continue
        keywords = {k.arg: k.value for k in node.keywords}
        if "sandbox" not in keywords:
            continue
        can_ask = keywords.get("can_ask")
        if not (isinstance(can_ask, ast.Constant) and can_ask.value is True):
            lines.append(node.lineno)
    return lines


def test_there_are_adapters_to_check():
    assert SHARED <= {p.stem for p in ADAPTERS}
    assert len([p for p in ADAPTERS if p.stem not in SHARED]) >= 9


@pytest.mark.parametrize("path", ADAPTERS, ids=lambda p: p.stem)
def test_an_adapter_uses_only_public_names(path):
    assert _private_imports(path) == []


@pytest.mark.parametrize("path", ADAPTERS, ids=lambda p: p.stem)
def test_an_adapter_gives_a_sandbox_only_to_a_hook_that_can_ask(path):
    # `evaluate` raises on the other combination; that would surface only when
    # the hook runs, so it is caught here instead.
    assert _sandbox_without_ask(path) == []


@pytest.mark.parametrize("path", ENGINE, ids=lambda p: p.stem)
def test_the_engine_uses_only_public_adapter_names(path):
    assert _private_imports(path, only_from="harnesses") == []


@pytest.mark.parametrize("path", ENGINE, ids=lambda p: p.stem)
def test_the_engine_reads_no_harness_configuration(path):
    text = path.read_text(encoding="utf-8")
    # a sign-in file named to be refused is not read
    for name in PROTECTED_HOME_FILES:
        text = text.replace(f'"{name}"', "")
    assert [name for name in HARNESS_CONFIG if name in text] == []


def test_the_check_sees_a_private_import(tmp_path):
    adapter = tmp_path / "adapter.py"
    adapter.write_text("from .. import ALLOW_EXIT, _run\nfrom agent_guard.vetted_git import _run\n")
    assert _private_imports(adapter) == ["from .. import _run", "from agent_guard.vetted_git import _run"]


def test_the_check_sees_a_private_module(tmp_path):
    adapter = tmp_path / "adapter.py"
    adapter.write_text(
        "import agent_guard._internal\nimport agent_guard._internal.x as m\n"
        "from agent_guard._internal import helper\nfrom .._internal import helper\n"
        "from agent_guard import __version__\nm.public\n"
    )
    assert _private_imports(adapter) == [
        "import agent_guard._internal",
        "import agent_guard._internal.x",
        "from agent_guard._internal import helper",
        "from .._internal import helper",
    ]


def test_the_check_allows_public_names_read_off_an_absolute_import(tmp_path):
    adapter = tmp_path / "adapter.py"
    adapter.write_text(
        "import agent_guard\nimport agent_guard.vetted_git as vg\n"
        "agent_guard.evaluate(c)\nagent_guard.vetted_git.Sandbox\nvg.vetted_git_ask\nagent_guard.__name__\n"
    )
    assert _private_imports(adapter) == []


def test_the_check_sees_a_private_name_read_off_an_absolute_import(tmp_path):
    adapter = tmp_path / "adapter.py"
    adapter.write_text(
        "import agent_guard.vetted_git\nimport agent_guard.vetted_git as vg\n"
        "agent_guard._run\nagent_guard.vetted_git._run\nvg._run._x\n"
    )
    assert _private_imports(adapter) == ["agent_guard._run", "agent_guard.vetted_git._run", "vg._run"]


def test_the_engine_check_counts_only_names_from_the_adapters(tmp_path):
    engine = tmp_path / "engine.py"
    engine.write_text(
        "import agent_guard.layers\nimport agent_guard.harnesses.claude as hc\n"
        "from .layers import _merge\nfrom .harnesses import claude\n"
        "agent_guard.layers._x\nagent_guard.harnesses.claude._y\nhc._z\nclaude._w\n"
    )
    assert _private_imports(engine, only_from="harnesses") == [
        "agent_guard.harnesses.claude._y",
        "hc._z",
        "claude._w",
    ]


def test_the_check_sees_a_private_name_read_off_a_module(tmp_path):
    adapter = tmp_path / "adapter.py"
    adapter.write_text("from .. import vetted_git as vg\nvg._run(['git'])\nvg.__name__\n")
    assert _private_imports(adapter) == ["vg._run"]


def test_the_check_sees_a_sandbox_given_to_a_hook_that_cannot_ask(tmp_path):
    adapter = tmp_path / "adapter.py"
    adapter.write_text(
        "evaluate(c, can_ask=True, sandbox=s)\n"
        "evaluate(c, can_ask=False, sandbox=s)\n"
        "evaluate(c, can_ask=flag, sandbox=s)\n"
        "evaluate(c, can_ask=False)\n"
        "from .. import evaluate as ev\n"
        "ev(c, can_ask=False, sandbox=s)\n"
        "agent_guard.evaluate(c, can_ask=False, sandbox=s)\n"
        "ev(c, can_ask=True, sandbox=s)\n"
    )
    assert _sandbox_without_ask(adapter) == [2, 3, 6, 7]
