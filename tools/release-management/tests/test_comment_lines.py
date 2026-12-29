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
"""The comment lines of every paste-ready block stay harmless in a default interactive zsh.

That shell has no `interactive_comments`, so it reads a pasted `# ...` line as
a command: an apostrophe in it swallows the commands that follow. The check
reads the renderers' own string literals, so a new block is covered without a
fixture for it, on every platform, with or without zsh.
"""

import ast
import re
import shutil
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

import release_management
from release_management.promote import render as promote_render
from release_management.rc_cut import render as rc_render
from release_management.shell import COMMENT_ACTIVE, comment

from . import test_keys_sync, test_promote, test_rc_cut, test_verify_rc

PACKAGE = Path(release_management.__file__).parent
FIELD = "\0"
HAND_WRITTEN = re.compile(r"^\s*#+ .*$", re.M)
TRAILING = re.compile(r"\S[ \t]+# .*$", re.M)
#: Text for a file, not for a shell: Markdown, a `.gitattributes` block, the KEYS file.
NOT_PASTED = (
    ("audit_report/record.py", "# Release audit: "),
    ("prepare/archive.py", f"# {FIELD}\n{FIELD} export-ignore"),
    ("keys_sync/render.py", f"# {FIELD}\n{FIELD}"),
)
MARKDOWN = ("announce_draft/", "audit_report/", "prepare/prep.py", "prepare/plan.py", "verify_rc/report.py")


def _text(node: ast.expr) -> str:
    if isinstance(node, ast.JoinedStr):
        return "".join(str(v.value) if isinstance(v, ast.Constant) else FIELD for v in node.values)
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def problems(source: str, name: str) -> list[str]:
    """Each literal of `source` that prints a comment line a shell could act on."""
    tree = ast.parse(source)
    skip: set[ast.AST] = set()
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr):
                skip.add(first.value)  # a docstring
        if isinstance(node, ast.JoinedStr):
            skip.update(node.values)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "comment":
            for arg in node.args:
                skip.update(ast.walk(arg))
                if COMMENT_ACTIVE.search(_text(arg).replace(FIELD, "x")):
                    found.append(f"{name}:{node.lineno}: reword {_text(arg)!r}")
    for node in ast.walk(tree):
        if node in skip or not isinstance(node, (ast.Constant, ast.JoinedStr)):
            continue
        text = _text(node)
        if any(name == path and text.startswith(start) for path, start in NOT_PASTED):
            continue
        for match in HAND_WRITTEN.finditer(text):
            line = match.group().strip()
            if name.startswith(MARKDOWN) or (name.startswith("rc_cut/") and line.startswith("###")):
                continue
            if FIELD in line:
                found.append(f"{name}:{node.lineno}: a value in {line!r} needs comment()")
            elif COMMENT_ACTIVE.search(line):
                found.append(f"{name}:{node.lineno}: reword {line!r}")
        found += [
            f"{name}:{node.lineno}: {m.group()!r} passes the comment as arguments, give it its own line"
            for m in TRAILING.finditer(text)
        ]
    return found


@pytest.mark.parametrize(
    "path", sorted(PACKAGE.rglob("*.py")), ids=lambda p: p.relative_to(PACKAGE).as_posix()
)
def test_no_printed_comment_line_holds_a_character_the_shell_acts_on(path: Path) -> None:
    name = path.relative_to(PACKAGE).as_posix()
    assert problems(path.read_text(encoding="utf-8"), name) == []


@pytest.mark.parametrize(
    "literal",
    [
        '"# signed with the RM\'s release key"',
        '"# confirm with `atr --help`"',
        '"# Watch the run; it builds"',
        '"# expect: <commit>"',
        'f"# Release for {version}"',
        '"git tag -v 1.0   # confirm the key"',
        'comment("the RM\'s key")',
        'comment(f"the RM\'s key {fingerprint}")',
    ],
)
def test_the_check_reports(literal: str) -> None:
    assert len(problems(f"lines = [{literal}]\n", "x.py")) == 1


def test_comment_replaces_what_a_value_brings_in() -> None:
    assert comment("Release for 1.5.0 → registry, no rebuild") == "# Release for 1.5.0 → registry, no rebuild"
    line = comment("name'\"`$(id)\nrm -rf x; <y> *?!{a}[b]\\ =ls ~root")
    assert "\n" not in line and not COMMENT_ACTIVE.search(line[2:])
    assert comment("to ~/keys/KEYS or a~b") == "# to ~/keys/KEYS or a~b"


def misplaced(block: str) -> list[str]:
    """Each comment line of `block` that stands inside a command that is still open.

    The lines above a comment must be complete commands by themselves: an open
    `(`, `{`, `if`, `for`, `while`, quote or `&&` chain is a syntax error to `bash -n`.
    """
    lines = re.sub(r"<[^<>\n]+>", "x", block).split("\n")
    found = []
    for number, line in enumerate(lines):
        if not number or not line.lstrip().startswith("#"):
            continue
        above = "\n".join(lines[:number]) + "\n"
        done = subprocess.run(["bash", "-n"], input=above, capture_output=True, text=True, check=False)
        if done.returncode or lines[number - 1].endswith("\\"):
            found.append(line)
    return found


def _blocks(value: Any) -> Iterator[str]:
    """Every string of `value` that holds a comment line below another line."""
    if isinstance(value, str):
        if re.search(r"\n\s*#", value):
            yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _blocks(item)
    elif isinstance(value, list):
        if value and all(isinstance(item, str) for item in value):
            yield from _blocks("\n".join(value))
        else:
            for item in value:
                yield from _blocks(item)


BUILT = [{"name": "foo.whl", "kind": "binary", "build_command": "make whl", "reproducibility": "off"}]
RENDERED: dict[str, Callable[[], Any]] = {
    "rc-cut-custom": lambda: rc_render.step2(test_rc_cut.cut(convenience=BUILT)),
    "rc-cut-git-archive": lambda: rc_render.step2(
        test_rc_cut.cut(method="git-archive", prefix="foo", build_command=None, convenience=BUILT)
    ),
    "rc-cut-rebuild": lambda: rc_render.step2b(
        test_rc_cut.cut(repro_source="on", repro_binaries="byte-identical", convenience=BUILT)
    ),
    **{
        f"rc-cut-stage-{backend}": lambda backend=backend: rc_render.step3(
            test_rc_cut.cut(backend=backend, convenience=BUILT), asf_id="rm"
        )
        for backend in ("svnpubsub", "github-releases", "atr")
    },
    "promote-svnpubsub": lambda: promote_render.step2(test_promote.promote()),
    "promote-github-releases": lambda: promote_render.step2(
        test_promote.held_promote("github-releases", "https://github.com/apache/foo/releases/tag/<version>"),
        draft_tag="4.1.0-rc2",
    ),
    "keys-sync-svn": lambda: test_keys_sync.git_step2("https://dist.apache.org/repos/dist/release/r/KEYS"),
    "keys-sync-git": lambda: test_keys_sync.git_step2("https://github.com/o/r/blob/main/KEYS"),
    "keys-sync-generic": lambda: test_keys_sync.git_step2("https://example.org/KEYS"),
    "verify-rc-nexus": lambda: test_verify_rc.run_nexus(
        test_verify_rc.vrc(nexus_staging_repo="orgapachefoo-1001")
    ),
    "verify-rc-repro": lambda: test_verify_rc.run_repro(test_verify_rc.vrc()),
    "verify-rc-repro-custom": lambda: test_verify_rc.run_repro(
        test_verify_rc.vrc(source_archive_method="custom", build_command="make dist")
    ),
}


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash to parse the blocks")
@pytest.mark.parametrize("name", RENDERED)
def test_no_comment_line_stands_inside_an_open_command(name: str) -> None:
    blocks = list(_blocks(RENDERED[name]()))
    assert blocks
    assert {block: misplaced(block) for block in blocks if misplaced(block)} == {}


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash to parse the blocks")
@pytest.mark.parametrize(
    "above",
    ["(\nset -e", "{\ntrue", "if true; then", "for x in a; do", "while true; do", "true &&", "true \\"],
)
def test_the_check_reports_a_comment_inside_an_open_command(above: str) -> None:
    assert misplaced(f"{above}\n# note\ntrue") == ["# note"]
    assert misplaced("( true )\n# note\nfor x in <a>; do true; done\n# more") == []
