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
"""Verify policy resolver packaging and the vetted write entry point."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
CANONICAL = REPO_ROOT / "tools/vetted-ops/src/vetted_ops/policy_source.py"
GUARD_COPY = REPO_ROOT / "tools/agent-guard/src/agent_guard/policy_source.py"
BUNDLED_GUARD = REPO_ROOT / "plugins/magpie-agent-guard/tools/agent-guard/src/agent_guard/policy_source.py"
BUNDLED_VETTED = REPO_ROOT / "plugins/magpie-vetted-ops/tools/vetted-ops/src/vetted_ops/policy_source.py"

#: Where the guard's copy starts repeating the canonical file, and the note
#: `tools/dev/sync-policy-source.py` puts between the licence and the docstring.
LICENCE_END = "# under the License.\n"
NOTE_HEAD = "# Generated from tools/vetted-ops/src/vetted_ops/policy_source.py by\n"

POLICY = Path("tools/vetted-ops/config.toml")
COMMITTED = Path(".apache-magpie-overrides") / POLICY
#: Where the resolution tests put the committed policy. The secure sandbox
#: denies every write to a vetted-ops policy path, even under a test's
#: temporary directory, so they read a stand-in; the `real` variant puts the
#: real path back and runs wherever that write is allowed (CI, a terminal).
STAND_IN = Path(".policy-under-test", "config.toml")
STAND_IN_PERSONAL = Path("policy-under-test", "config.toml")


@pytest.fixture(params=["stand-in", "real"])
def committed(request, monkeypatch) -> Path:
    """The committed policy's relative path the resolver reads in this run."""
    if request.param == "real":
        return COMMITTED
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools/vetted-ops/src"))
    from vetted_ops import config, policy_source

    for module in (policy_source, config):
        monkeypatch.setattr(module, "DEFAULT_RELATIVE_PATH", STAND_IN)
        monkeypatch.setattr(module, "PERSONAL_RELATIVE_PATH", STAND_IN_PERSONAL)
    return STAND_IN


def write_policy(base: Path, upstream: str, layer: Path = COMMITTED) -> Path:
    path = base / layer
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'[repos]\nupstream = "{upstream}"\n', encoding="utf-8")
    except PermissionError:
        if layer == COMMITTED:
            pytest.skip("the sandbox denies writes to a vetted-ops policy path; CI runs this variant")
        raise
    return path


def write_operator(home: Path, checkouts: list[Path], upstream: str) -> Path:
    listing = ", ".join(f'"{checkout.as_posix()}"' for checkout in checkouts)
    table = home / ".config/apache-magpie/vetted-ops/operator-git.toml"
    table.parent.mkdir(parents=True, exist_ok=True)
    table.write_text(f'["{upstream}"]\ncheckouts = [{listing}]\n', encoding="utf-8")
    return table


def test_the_guard_ships_the_dispatcher_resolver_verbatim() -> None:
    canonical = CANONICAL.read_bytes()
    guard = GUARD_COPY.read_bytes()
    licence, rest = canonical.split(LICENCE_END.encode(), 1)

    # Same licence, then the note, then the canonical body — not a second
    # implementation someone has to keep in step by hand.
    assert guard.startswith(licence + LICENCE_END.encode() + NOTE_HEAD.encode())
    assert guard.endswith(rest)


@pytest.mark.parametrize(
    ("bundled", "source"),
    [
        pytest.param(BUNDLED_GUARD, GUARD_COPY, id="magpie-agent-guard"),
        pytest.param(BUNDLED_VETTED, CANONICAL, id="magpie-vetted-ops"),
    ],
)
def test_each_plugin_ships_the_file_it_was_built_from(bundled: Path, source: Path) -> None:
    # The installed plugin is what runs, so the copy inside it must be the file
    # the source tree generates (`check-family-plugins.py` copies these trees).
    if not bundled.is_file():
        pytest.skip(f"{bundled.relative_to(REPO_ROOT)} is not in this checkout")
    assert bundled.read_bytes() == source.read_bytes()


@pytest.mark.skipif(sys.platform == "win32", reason="vetted_ops requires pwd")
def test_the_write_entry_point_composes_the_same_resolution(tmp_path, monkeypatch, committed) -> None:
    """`git_ops.load_source` — what `cli.main` and `batch.load_policy` call."""
    vetted_src = REPO_ROOT / "tools/vetted-ops/src"
    monkeypatch.syspath_prepend(str(vetted_src))
    from vetted_ops import git_ops

    site = tmp_path / "site"
    policy = write_policy(site, "site/up", committed)
    table = write_operator(tmp_path / "home", [site], upstream="site/up")
    monkeypatch.setattr(git_ops, "approved_dir", lambda: table.parent)
    monkeypatch.setattr(git_ops, "account_home", lambda: tmp_path / "home")

    source = git_ops.load_source(site)
    assert (str(source.policy), source.upstream) == (str(policy.resolve()), "site/up")

    cwd = tmp_path / "checkout"
    write_policy(cwd, "apache/up", committed)
    monkeypatch.chdir(cwd)
    found = git_ops.load_source(None)
    assert (str(found.policy), found.upstream) == (
        str((cwd / committed).resolve()),
        "apache/up",
    )


@pytest.mark.skipif(sys.platform == "win32", reason="vetted_ops requires pwd")
def test_the_dispatcher_keeps_its_order_around_the_shared_steps(tmp_path, monkeypatch, committed) -> None:
    """Approval sits between discovery and the upstream check, where it always did.

    An adopted policy that is both unapproved and for an upstream whose table
    does not list the checkout is refused as *unapproved*: `cli.main` and
    `batch.load_policy` load (approve, validate) before they check the upstream.
    The guard has no approval step and so names the upstream — both refuse, and
    this pins which reason each owes.
    """
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools/vetted-ops/src"))
    from vetted_ops import git_ops
    from vetted_ops import policy_source as shipped

    site = tmp_path / "site"
    write_policy(site, "site/up", committed)
    table = write_operator(tmp_path / "home", [site], upstream="other/up")
    monkeypatch.setattr(git_ops, "approved_dir", lambda: table.parent)
    monkeypatch.setattr(git_ops, "account_home", lambda: tmp_path / "home")

    # The dispatcher: authorise (listed, under any upstream) → load → …
    base = git_ops.policy_from_checkout(site)
    source = git_ops.load_source(base)
    with pytest.raises(git_ops.ConfigError, match="not an approved copy"):
        git_ops.load(None, approved_only=True, source=source)
    # The guard, with no approval step to stop at, names the upstream instead.
    with pytest.raises(shipped.ConfigError, match=r"does not list .* as a checkout"):
        shipped.resolve(
            cwd=tmp_path,
            policy_from=site,
            personal=git_ops.layers.personal_layers,
            operator=shipped.Operator(table=table, home=tmp_path / "home"),
        )
