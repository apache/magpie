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
"""The guard and the vetted-ops write entry points resolve one policy, one way.

Rule 1b only holds if `agent-guard` checks the PR head in the repository the
label write actually reaches, and `pr-add-label` writes to the repository its
policy names. The two used to work that out separately. These tests pin them to
one answer: the guard's normal entry (`vetted_policy`, what `GuardContext` calls)
against the shared discovery and checks in `policy_source.resolve` —
same input, same policy, same upstream, or the same refusal.

The dispatcher module is loaded by path rather than imported as a package:
`vetted_ops` imports `pwd` (POSIX only), and the guard's suite also runs where
there is no password database. The POSIX-only test at the end imports the real
write entry point where it can, so the composition `cli` uses is covered too.
"""

from __future__ import annotations

import importlib.util
import itertools
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import agent_guard

policy_source = agent_guard.policy_source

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
READY = "ready for maintainer review"


def load_by_path(name: str, path: Path):
    """Import a module from a file, the way the guard ships it, without a package.

    Registered in ``sys.modules`` first: the module defines dataclasses, and
    resolving their annotations looks the defining module up there.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def write_policy(base: Path, upstream: str, layer: Path = COMMITTED) -> Path:
    path = base / layer
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'[repos]\nupstream = "{upstream}"\n', encoding="utf-8")
    return path


def write_operator(home: Path, checkouts: list[Path], upstream: str) -> Path:
    listing = ", ".join(f'"{checkout.as_posix()}"' for checkout in checkouts)
    table = home / ".config/apache-magpie/vetted-ops/operator-git.toml"
    table.parent.mkdir(parents=True, exist_ok=True)
    table.write_text(f'["{upstream}"]\ncheckouts = [{listing}]\n', encoding="utf-8")
    return table


def vetted_argv(policy_from: Path | None = None, label: str = READY) -> list[str]:
    """A ``vetted-op`` launch, as the skill writes it, already split into argv."""
    argv = [
        "uv",
        "run",
        "--project",
        "~/.claude/magpie/vetted-ops",
        "vetted-op",
        "--caller",
        "pr-management-triage",
    ]
    if policy_from is not None:
        argv += ["--policy-from", str(policy_from)]
    return [*argv, "pr-add-label", "5", label]


def guard_answer(argv: list[str], cwd: Path, home: Path) -> tuple[str, str] | tuple[None, str]:
    """What the guard's normal entry concludes: ``(policy, upstream)`` or ``(None, refusal)``."""
    answer = agent_guard.vetted_policy(argv, cwd=str(cwd), home=str(home))
    assert answer is not None, "the command is a vetted-op launch"
    upstream = answer.get("upstream_repo")
    if isinstance(upstream, str):
        return str(answer.get("policy")), upstream
    error = answer.get("error")
    assert isinstance(error, str) and error, f"refused without a reason: {answer}"
    return None, error


def write_answer(module, cwd: Path, home: Path, personal, policy_from: Path | None = None):
    """What the write side concludes through ``policy_source.resolve``."""
    try:
        source = module.resolve(
            cwd=cwd,
            policy_from=policy_from,
            personal=personal,
            operator=module.Operator(
                table=home / ".config/apache-magpie/vetted-ops/operator-git.toml",
                home=home,
            ),
        )
    except module.ConfigError as exc:
        return None, str(exc)
    return str(source.policy), source.upstream


# --- the generated copies are the dispatcher's file -------------------------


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


def test_the_guard_resolver_is_the_one_the_tests_import() -> None:
    assert Path(policy_source.__file__).resolve() == GUARD_COPY.resolve()


# --- same input, same answer ------------------------------------------------


@pytest.fixture()
def dispatcher(request):
    """`policy_source` as `vetted_ops` ships it, loaded from its own file.

    A second module object, so the write side answers with its own globals. On a
    platform where the real reader cannot run it gets the same stand-in the
    guard's copy has (`conftest.py`): both ends read through one contract.
    """
    module = load_by_path("vetted_ops_policy_source", CANONICAL)
    stand_in = request.getfixturevalue("policy_reader_stand_in")
    if stand_in is not None:
        module.read_regular_file = stand_in(module)
    return module


@pytest.fixture()
def policy_reads(monkeypatch, dispatcher):
    """Every file either end reads a policy or the operator table from, in order."""
    reads: list[Path] = []
    for module in (policy_source, dispatcher):
        reader = module.read_regular_file

        def recording(path: Path, *, _reader=reader, _reads=reads):
            _reads.append(Path(path))
            return _reader(path)

        monkeypatch.setattr(module, "read_regular_file", recording)
    return reads


def symlink_or_skip(target: Path, link: Path) -> None:
    """A symlink at ``link``, or a skip where the platform will not let a test make one."""
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"this platform does not let the test create a symlink ({exc})")


def both_ends(dispatcher, tmp_path: Path, policy_from: Path | None = None):
    """The guard's answer and the write side's, for the same inputs."""
    home = tmp_path / "home"
    cwd = tmp_path / "checkout"
    cwd.mkdir(exist_ok=True)

    def personal(base: Path) -> list[Path]:
        return agent_guard.personal_layers(base)

    guard = guard_answer(vetted_argv(policy_from), cwd, home)
    write = write_answer(dispatcher, cwd, home, personal, policy_from)
    return guard, write


def test_committed_policy_is_the_one_both_ends_pick(dispatcher, tmp_path) -> None:
    policy = write_policy(tmp_path / "checkout", "apache/up")
    guard, write = both_ends(dispatcher, tmp_path)
    assert guard == write == (str(policy.resolve()), "apache/up")


def test_both_ends_ignore_a_personal_layer_under_a_committed_policy(dispatcher, tmp_path) -> None:
    # Committed first, first match wins: a personal layer below it is not the
    # policy the write acts on, so neither end may check that repository.
    committed = write_policy(tmp_path / "checkout", "apache/up")
    write_policy(tmp_path / "checkout", "personal/other", layer=Path(".apache-magpie-local") / POLICY)
    guard, write = both_ends(dispatcher, tmp_path)
    assert guard == write == (str(committed.resolve()), "apache/up")


def test_both_ends_fall_back_to_the_personal_layer(dispatcher, tmp_path) -> None:
    personal = write_policy(
        tmp_path / "checkout", "personal/other", layer=Path(".apache-magpie-local") / POLICY
    )
    guard, write = both_ends(dispatcher, tmp_path)
    assert guard == write == (str(personal.resolve()), "personal/other")


def test_both_ends_skip_a_personal_layer_the_sandbox_does_not_cover(dispatcher, tmp_path) -> None:
    # A git directory that is not `.git` (a custom `gitdir:`) leaves the policy
    # agent-writable, so `protected` refuses to read it — both ends, not one.
    checkout = tmp_path / "checkout"
    outside = tmp_path / "elsewhere" / "my-git"
    outside.mkdir(parents=True)
    checkout.mkdir()
    (checkout / ".git").write_text(f"gitdir: {outside.as_posix()}\n", encoding="utf-8")
    skipped = outside / "apache-magpie" / POLICY
    skipped.parent.mkdir(parents=True)
    skipped.write_text('[repos]\nupstream = "unprotected/up"\n', encoding="utf-8")

    guard, write = both_ends(dispatcher, tmp_path)
    assert guard[0] is None and write[0] is None
    assert "no vetted-ops config at" in guard[1]
    assert guard == write


def test_both_ends_follow_an_authorised_policy_from(dispatcher, tmp_path) -> None:
    site = tmp_path / "site"
    policy = write_policy(site, "site/up")
    write_operator(tmp_path / "home", [site], upstream="site/up")
    guard, write = both_ends(dispatcher, tmp_path, site)
    assert guard == write == (str(policy.resolve()), "site/up")


def test_both_ends_refuse_an_unlisted_policy_from(dispatcher, tmp_path, policy_reads) -> None:
    site = tmp_path / "site"
    site_policy = write_policy(site, "site/up")
    table = write_operator(tmp_path / "home", [tmp_path / "somewhere-else"], upstream="site/up")
    guard, write = both_ends(dispatcher, tmp_path, site)
    assert guard[0] is None and "is not a checkout your" in guard[1]
    assert guard == write
    # Authorised as text, before anything under the directory is looked at: each
    # end read the operator's table once, and nothing in the unlisted directory.
    assert policy_reads == [table, table]
    assert site_policy not in policy_reads


def test_both_ends_refuse_a_policy_from_without_an_operator_table(dispatcher, tmp_path, policy_reads) -> None:
    # No table at all is "nothing is authorised", not "everything is": the
    # directory is refused and its policy is never opened, on both sides.
    site = tmp_path / "site"
    site_policy = write_policy(site, "site/up")
    (tmp_path / "home").mkdir()
    guard, write = both_ends(dispatcher, tmp_path, site)
    assert guard[0] is None and "is not a checkout your" in guard[1]
    assert guard == write
    assert site_policy not in policy_reads


def test_both_ends_refuse_a_relative_policy_from(dispatcher, tmp_path, policy_reads) -> None:
    write_policy(tmp_path / "checkout", "apache/up")
    guard, write = both_ends(dispatcher, tmp_path, Path("relative/dir"))
    assert guard[0] is None and "must be an absolute directory" in guard[1]
    assert guard == write
    # Refused as given, before even the operator's table is consulted.
    assert policy_reads == []


def test_both_ends_refuse_when_the_operator_table_is_not_a_regular_file(dispatcher, tmp_path) -> None:
    # A directory where the operator's table should be: the read refuses rather
    # than reporting "no checkouts", on both sides.
    site = tmp_path / "site"
    write_policy(site, "site/up")
    table = tmp_path / "home/.config/apache-magpie/vetted-ops/operator-git.toml"
    table.mkdir(parents=True)
    guard, write = both_ends(dispatcher, tmp_path, site)
    assert guard[0] is None and "not a regular file" in guard[1]
    assert guard == write


def test_both_ends_refuse_a_symlinked_operator_table(dispatcher, tmp_path, policy_reads) -> None:
    # A table the agent can write, linked where the operator's should be. It
    # would authorise the directory; neither end may so much as parse it.
    site = tmp_path / "site"
    site_policy = write_policy(site, "site/up")
    planted = tmp_path / "planted.toml"
    planted.write_text(
        f'["site/up"]\ncheckouts = ["{site.as_posix()}"]\n',
        encoding="utf-8",
    )
    table = tmp_path / "home/.config/apache-magpie/vetted-ops/operator-git.toml"
    table.parent.mkdir(parents=True)
    symlink_or_skip(planted, table)
    guard, write = both_ends(dispatcher, tmp_path, site)
    assert guard[0] is None and "symlink" in guard[1]
    assert guard == write
    assert site_policy not in policy_reads


def test_both_ends_refuse_a_committed_policy_that_is_not_a_regular_file(dispatcher, tmp_path) -> None:
    # A directory in the committed policy's place is refused the same way as a
    # symlink would be (and is what a platform without symlink permission can
    # still build).
    (tmp_path / "checkout" / COMMITTED).mkdir(parents=True)
    guard, write = both_ends(dispatcher, tmp_path)
    assert guard[0] is None and "refusing the vetted-ops config" in guard[1]
    assert guard == write


def test_both_ends_refuse_a_symlinked_committed_policy(dispatcher, tmp_path) -> None:
    # A policy the agent can write, linked where the committed one should be:
    # the read is refused, not followed, and it does not fall through to a
    # personal layer either.
    planted = tmp_path / "planted.toml"
    planted.write_text('[repos]\nupstream = "planted/up"\n', encoding="utf-8")
    link = tmp_path / "checkout" / COMMITTED
    link.parent.mkdir(parents=True)
    symlink_or_skip(planted, link)
    write_policy(tmp_path / "checkout", "personal/other", layer=Path(".apache-magpie-local") / POLICY)
    guard, write = both_ends(dispatcher, tmp_path)
    assert guard[0] is None and "refusing the vetted-ops config" in guard[1]
    assert guard == write
    assert "planted/up" not in guard[1] and "personal/other" not in guard[1]


def test_both_ends_name_every_candidate_when_there_is_no_policy(dispatcher, tmp_path) -> None:
    guard, write = both_ends(dispatcher, tmp_path)
    assert guard[0] is None and "no vetted-ops config at" in guard[1]
    assert str(tmp_path / "checkout" / COMMITTED) in guard[1]
    assert guard == write


def test_both_ends_refuse_a_policy_for_another_upstream(dispatcher, tmp_path) -> None:
    # The checkout is authorised, but the policy found there names an upstream
    # whose table does not list it: the dispatcher refuses, and so does the guard.
    site = tmp_path / "site"
    write_policy(site, "other/up")
    write_operator(tmp_path / "home", [site], upstream="apache/up")
    guard, write = both_ends(dispatcher, tmp_path, site)
    assert guard[0] is None and "does not list" in guard[1]
    assert guard == write


# --- the write entry point's own composition, where it can be imported ------


@pytest.mark.skipif(sys.platform == "win32", reason="vetted_ops requires pwd")
def test_the_write_entry_point_composes_the_same_resolution(tmp_path, monkeypatch, request) -> None:
    """`git_ops.load_source` — what `cli.main` and `batch.load_policy` call."""
    vetted_src = REPO_ROOT / "tools/vetted-ops/src"
    monkeypatch.syspath_prepend(str(vetted_src))
    from vetted_ops import git_ops
    from vetted_ops import policy_source as shipped

    stand_in = request.getfixturevalue("policy_reader_stand_in")
    if stand_in is not None:
        monkeypatch.setattr(shipped, "read_regular_file", stand_in(shipped))

    site = tmp_path / "site"
    policy = write_policy(site, "site/up")
    table = write_operator(tmp_path / "home", [site], upstream="site/up")
    monkeypatch.setattr(git_ops, "approved_dir", lambda: table.parent)
    monkeypatch.setattr(git_ops, "account_home", lambda: tmp_path / "home")

    source = git_ops.load_source(site)
    assert (str(source.policy), source.upstream) == (str(policy.resolve()), "site/up")

    cwd = tmp_path / "checkout"
    write_policy(cwd, "apache/up")
    monkeypatch.chdir(cwd)
    committed = git_ops.load_source(None)
    assert (str(committed.policy), committed.upstream) == (
        str((cwd / COMMITTED).resolve()),
        "apache/up",
    )


@pytest.mark.skipif(sys.platform == "win32", reason="vetted_ops requires pwd")
def test_the_dispatcher_keeps_its_order_around_the_shared_steps(tmp_path, monkeypatch, request) -> None:
    """Approval sits between discovery and the upstream check, where it always did.

    An adopted policy that is both unapproved and for an upstream whose table
    does not list the checkout is refused as *unapproved*: `cli.main` and
    `batch.load_policy` load (approve, validate) before they check the upstream.
    The guard has no approval step and so names the upstream — both refuse, and
    this pins which reason each owes.
    """
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools/vetted-ops/src"))
    from vetted_ops import config as shipped_config
    from vetted_ops import git_ops
    from vetted_ops import policy_source as shipped

    stand_in = request.getfixturevalue("policy_reader_stand_in")
    if stand_in is not None:
        # `config._approved` imports the reader by name and reads through its own
        # module's global: stood in there too, or approval cannot run here.
        for module in (shipped, shipped_config):
            monkeypatch.setattr(module, "read_regular_file", stand_in(module))
    site = tmp_path / "site"
    write_policy(site, "site/up")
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


# --- the engine as the plugin ships it ---------------------------------------


@pytest.fixture(scope="session")
def installed_guard(policy_reader_stand_in):
    """The engine exactly as the plugin ships it, imported from the bundled tree.

    Everything above drives the development tree's ``agent_guard`` import. What
    runs for the user is the copy inside ``plugins/magpie-agent-guard``, which
    loads its resolver beside itself (``_load_policy_source``) rather than
    through an installed package, and discovers the contributed guards from the
    framework tree it sits in. Importing that copy as a package exercises both
    paths, so a bundle that works in the source layout but not the install
    layout fails here rather than on the user's machine.
    """
    package = BUNDLED_GUARD.parent
    spec = importlib.util.spec_from_file_location(
        "installed_agent_guard",
        package / "__init__.py",
        submodule_search_locations=[str(package)],
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(spec.name, None)
        raise
    resolver = getattr(module, "policy_source", None)
    assert resolver is not None, "the bundled engine did not load the resolver beside itself"
    if policy_reader_stand_in is not None:
        # The autouse fixture stands the canonical copy's reader in; this
        # instance is the bundled file's own module and needs the same.
        resolver.read_regular_file = policy_reader_stand_in(resolver)
    return module


def test_the_installed_engine_uses_its_own_bundled_resolver(installed_guard) -> None:
    assert Path(installed_guard.policy_source.__file__).resolve() == BUNDLED_GUARD.resolve()


def installed_answer(module, argv: list[str], cwd: Path, home: Path) -> tuple[str, str] | tuple[None, str]:
    """What the installed engine concludes, as ``guard_answer`` does for the dev tree."""
    answer = module.vetted_policy(argv, cwd=str(cwd), home=str(home))
    assert answer is not None, "the command is a vetted-op launch"
    upstream = answer.get("upstream_repo")
    if isinstance(upstream, str):
        return str(answer.get("policy")), upstream
    error = answer.get("error")
    assert isinstance(error, str) and error, f"refused without a reason: {answer}"
    return None, error


def test_the_installed_engine_agrees_with_the_write_side(tmp_path, installed_guard, dispatcher) -> None:
    """Same input, same answer — from the install layout, not just the dev tree."""
    cwd = tmp_path / "checkout"
    write_policy(cwd, "apache/up")
    home = tmp_path / "home"

    def personal(base: Path) -> list[Path]:
        return agent_guard.personal_layers(base)

    # The committed policy the checkout triages from.
    guard = installed_answer(installed_guard, vetted_argv(), cwd, home)
    assert guard == write_answer(dispatcher, cwd, home, personal)

    # An authorised `--policy-from` checkout, adopted by both ends alike.
    site = tmp_path / "site"
    write_policy(site, "site/up")
    write_operator(home, [site], upstream="site/up")
    guard = installed_answer(installed_guard, vetted_argv(site), cwd, home)
    assert guard == write_answer(dispatcher, cwd, home, personal, site)


def installed_runs(calls: list[list[str]], pending: str):
    """`gh` answers for the triage guard's lookups, recording every call."""

    def handler(args: list[str], cwd=None):
        calls.append(args)
        if args[:3] == ["gh", "repo", "view"]:
            return "fork/checkout"  # the checkout, which the guard must not use
        if args[:3] == ["gh", "pr", "view"]:
            return "deadbeefcafebabe1234"
        if args[:2] == ["gh", "api"]:
            return pending
        return None

    return handler


def installed_command(policy_from: Path | None = None) -> str:
    """The launch as one command line, the label quoted — as the skill writes it."""
    return " ".join(vetted_argv(policy_from)[:-1]) + f' "{READY}"'


def test_the_installed_engine_dispatches_the_triage_guard(tmp_path, installed_guard, monkeypatch) -> None:
    """The full hook path, from the bundled tree: the engine discovers
    ``mark_ready.py`` among the family plugins' skill guards, resolves the
    policy through its own bundled resolver, checks the head in the policy's
    upstream, and refuses the write while runs await approval."""
    write_policy(tmp_path, "apache/up")
    calls: list[list[str]] = []
    monkeypatch.setattr(installed_guard, "_run", installed_runs(calls, pending="2"))
    reason = installed_guard.dispatch(installed_command(), cwd=str(tmp_path))
    assert reason and "awaiting approval" in reason and "apache/up" in reason
    view = next(args for args in calls if args[:3] == ["gh", "pr", "view"])
    assert view[view.index("--repo") + 1] == "apache/up"
    assert not any(args[:3] == ["gh", "repo", "view"] for args in calls)


def test_the_installed_engine_allows_a_clean_target(tmp_path, installed_guard, monkeypatch) -> None:
    write_policy(tmp_path, "apache/up")
    calls: list[list[str]] = []
    monkeypatch.setattr(installed_guard, "_run", installed_runs(calls, pending="0"))
    assert installed_guard.dispatch(installed_command(), cwd=str(tmp_path)) is None
    assert calls  # the guard actually ran its lookups, not skipped by discovery


# --- the user-scope standalone install ----------------------------------------


ENGINE_SOURCE = REPO_ROOT / "tools/agent-guard/src/agent_guard/__init__.py"
PLUGIN_MARK_READY = REPO_ROOT / "plugins/magpie-pr-management/skills/pr-triage/guards/mark_ready.py"
BUNDLED_NO_VERIFY = REPO_ROOT / "tools/agent-guard/src/agent_guard/guards.d/no_verify_commit.py"

_MODULE_NAMES = itertools.count()


def lay_out_user_scope(scripts: Path, *, resolver: bool = True, rules: bool = True) -> Path:
    """The user-scope layout the setup docs install, in a scratch ``scripts/``.

    The engine and the generated resolver are a pair from one framework version
    (`docs/setup/secure-agent-setup.md → Install (user-scope)`); ``guards.d``
    collects the bundled guard and every skill-owned one. ``resolver=False``
    lays out the *old* shape — an engine alone, which pre-#2438 installs have —
    to pin the failure the pair exists to prevent; ``rules=False`` lays out the
    shape the sync-repo docs described before ``guards.d`` was tracked — the
    pair without any rule directory, which discovers nothing.
    """
    scripts.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ENGINE_SOURCE, scripts / "agent-guard.py")
    if resolver:
        shutil.copyfile(GUARD_COPY, scripts / "policy_source.py")
    if rules:
        guards_d = scripts / "guards.d"
        guards_d.mkdir(exist_ok=True)
        shutil.copyfile(BUNDLED_NO_VERIFY, guards_d / "no_verify_commit.py")
        shutil.copyfile(PLUGIN_MARK_READY, guards_d / "mark_ready.py")
    return scripts


def load_standalone(script: Path) -> object:
    """Import an installed ``agent-guard.py`` the way ``python3 agent-guard.py`` runs it.

    A top-level script, not a package: ``__package__`` is empty, so
    ``_load_policy_source`` can only find the resolver beside this file — the
    exact load path the user-scope layout exercises.
    """
    spec = importlib.util.spec_from_file_location(f"user_scope_agent_guard_{next(_MODULE_NAMES)}", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(spec.name, None)
        raise
    return module


def standalone_engine(scripts: Path, stand_in) -> tuple[object, object | None]:
    """Load the laid-out install; stand the reader in where the real one cannot run."""
    engine = load_standalone(scripts / "agent-guard.py")
    resolver = getattr(engine, "policy_source", None)
    if resolver is not None and stand_in is not None:
        resolver.read_regular_file = stand_in(resolver)
    return engine, resolver


def test_the_user_scope_install_loads_its_resolver_beside_itself(tmp_path, policy_reader_stand_in) -> None:
    scripts = lay_out_user_scope(tmp_path / "scripts")
    _engine, resolver = standalone_engine(scripts, policy_reader_stand_in)
    assert resolver is not None, "the installed engine did not load the resolver beside itself"
    assert Path(resolver.__file__).resolve() == (scripts / "policy_source.py").resolve()


def test_the_user_scope_install_blocks_the_label_write_until_approved(
    tmp_path, policy_reader_stand_in, monkeypatch
) -> None:
    write_policy(tmp_path, "apache/up")
    engine, _ = standalone_engine(lay_out_user_scope(tmp_path / "scripts"), policy_reader_stand_in)
    calls: list[list[str]] = []
    monkeypatch.setattr(engine, "_run", installed_runs(calls, pending="2"))
    reason = engine.dispatch(installed_command(), cwd=str(tmp_path))
    assert reason and "awaiting approval" in reason and "apache/up" in reason
    view = next(args for args in calls if args[:3] == ["gh", "pr", "view"])
    assert view[view.index("--repo") + 1] == "apache/up"
    assert not any(args[:3] == ["gh", "repo", "view"] for args in calls)


def test_the_user_scope_install_allows_a_clean_target(tmp_path, policy_reader_stand_in, monkeypatch) -> None:
    write_policy(tmp_path, "apache/up")
    engine, _ = standalone_engine(lay_out_user_scope(tmp_path / "scripts"), policy_reader_stand_in)
    calls: list[list[str]] = []
    monkeypatch.setattr(engine, "_run", installed_runs(calls, pending="0"))
    assert engine.dispatch(installed_command(), cwd=str(tmp_path)) is None
    assert calls


def test_an_old_user_scope_install_reports_the_missing_resolver(
    tmp_path, policy_reader_stand_in, monkeypatch
) -> None:
    """The pre-#2438 layout — engine alone, no resolver beside it — fails closed.

    The refusal names the missing artifact, so the operator reads a repair
    (reinstall the pair), not a verdict that the policy is invalid. It refuses
    even a clean target: without the resolver the repository cannot be
    established, and rule 1b does not guess.
    """
    write_policy(tmp_path, "apache/up")
    engine, resolver = standalone_engine(
        lay_out_user_scope(tmp_path / "scripts", resolver=False), policy_reader_stand_in
    )
    assert resolver is None, "the resolver loaded from somewhere it should not exist"
    monkeypatch.setattr(engine, "_run", installed_runs([], pending="0"))
    reason = engine.dispatch(installed_command(), cwd=str(tmp_path))
    assert reason and "policy_source.py" in reason and "missing beside agent-guard" in reason
    assert "install as a pair" in reason  # the refusal says how to repair it


def link_sync_pair(store: Path, home: Path) -> Path:
    """The fresh-host steps the sync docs give for the guard, and no more.

    Exactly what "Setting up a fresh host" says: link the pair into
    ``~/.claude/scripts``. Nothing else — ``guards.d`` is never linked; the
    clone brought the tracked ``scripts/guards.d/`` beside the real engine,
    which is where guard discovery looks. A helper that sneaks in extra
    directories here would hide a doc that tracks too little.
    """
    scripts = home / ".claude" / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    for name in ("agent-guard.py", "policy_source.py"):
        link = scripts / name
        try:
            link.symlink_to(store / name)
        except OSError as exc:
            pytest.skip(f"symlinks are not available on this account ({exc})")
    return scripts


def test_the_sync_repo_entry_serves_the_pair_and_the_rules_through_the_links(
    tmp_path, policy_reader_stand_in, monkeypatch
) -> None:
    """The dotfiles sync installs symlinks, and the engine runs through the link.

    ``_load_policy_source`` looks beside the *running path* (``Path(__file__)``),
    not beside the link target, so both files must be linked into the same
    directory — the pair travels together through the sync, and launching via
    either the link or the target finds the resolver. Guard discovery works the
    other way round: it resolves the real path, so the tracked ``guards.d/``
    beside the checkout's ``agent-guard.py`` is what loads — the store the docs
    now list, rules included, and the mark-ready guard with them.
    """
    store = lay_out_user_scope(tmp_path / ".claude-config" / "scripts")
    scripts = link_sync_pair(store, tmp_path / "home")
    engine, resolver = standalone_engine(scripts, policy_reader_stand_in)
    assert resolver is not None
    assert Path(resolver.__file__).resolve() == (store / "policy_source.py").resolve()

    # The rules are found beside the *real* path, not the link's parent.
    discovered = {fn.__module__.rsplit("_agentguard_", 1)[-1] for fn, _t in engine.discover_guards()}
    assert {"no_verify_commit", "mark_ready"} <= discovered
    assert engine.guard_dirs()[-1].resolve() == (store / "guards.d").resolve()

    write_policy(tmp_path, "apache/up")
    calls: list[list[str]] = []
    monkeypatch.setattr(engine, "_run", installed_runs(calls, pending="2"))
    reason = engine.dispatch(installed_command(), cwd=str(tmp_path))
    assert reason and "awaiting approval" in reason


# --- the user-scope hook, as the harness actually runs it ---------------------


GH_STUB = """\
#!/bin/sh
# Test stub for the GitHub CLI. Answers the triage guard's two lookups; the
# pending-run count arrives in $MAGPIE_STUB_PENDING_RUNS (default 0). Writes
# nothing: it only answers reads, so the hook under test cannot touch GitHub.
# When $MAGPIE_STUB_LOG is set, every invocation is appended there, one line
# of space-joined arguments — how the subprocess tests assert which upstream
# was asked and that the checkout's own repository never was.
case "$1" in
  pr) echo "deadbeefcafebabe1234" ;;
  api) echo "${MAGPIE_STUB_PENDING_RUNS:-0}" ;;
  *) exit 1 ;;
esac
if [ -n "${MAGPIE_STUB_LOG:-}" ]; then
  printf '%s\\n' "$*" >> "$MAGPIE_STUB_LOG"
fi
"""


def hook_event(command: str, cwd: Path) -> str:
    """A Claude Code ``PreToolUse`` payload, as the user-scope hook receives it."""
    return json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)})


def run_hook(
    script: Path, command: str, cwd: Path, stub_dir: Path, home: Path, pending: str, log: Path | None = None
) -> subprocess.CompletedProcess:
    """Run the installed script's no-argument entry on a ``PreToolUse`` event."""
    env = dict(os.environ)
    for leaked in ("MAGPIE_ALLOW_MARK_READY", "MAGPIE_GUARD_OFF", "MAGPIE_GUARD_DIRS"):
        env.pop(leaked, None)
    env["MAGPIE_STUB_PENDING_RUNS"] = pending
    if log is not None:
        env["MAGPIE_STUB_LOG"] = str(log)
    env["HOME"] = str(home)
    env["PATH"] = f"{stub_dir}{os.pathsep}{env.get('PATH', '')}"
    return subprocess.run(
        [sys.executable, str(script)],
        input=hook_event(command, cwd),
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


def decision_of(result: subprocess.CompletedProcess) -> dict[str, object] | None:
    """The hook's decision JSON, or ``None`` when it allowed silently."""
    if not result.stdout.strip():
        return None
    parsed = json.loads(result.stdout)
    assert isinstance(parsed, dict)
    return parsed


def gh_stub_dir(tmp_path: Path) -> Path:
    """A directory on ``PATH`` whose ``gh`` answers the guard's lookups."""
    stub_dir = tmp_path / "bin"
    stub_dir.mkdir()
    (stub_dir / "gh").write_text(GH_STUB)
    (stub_dir / "gh").chmod(0o755)
    return stub_dir


@pytest.mark.skipif(sys.platform == "win32", reason="the gh stub needs a POSIX shell on PATH")
def test_the_user_scope_hook_denies_the_label_write_until_approved(tmp_path) -> None:
    scripts = lay_out_user_scope(tmp_path / "scripts")
    stub_dir = gh_stub_dir(tmp_path)
    checkout = tmp_path / "checkout"
    write_policy(checkout, "apache/up")

    result = run_hook(
        scripts / "agent-guard.py",
        installed_command(),
        checkout,
        stub_dir,
        tmp_path / "home",
        pending="2",
    )
    assert result.returncode == 0, result.stderr  # the decision, not a crash, is the contract
    decision = decision_of(result)
    assert decision is not None, "a pending head must be refused"
    output = decision["hookSpecificOutput"]
    assert isinstance(output, dict)
    assert output["permissionDecision"] == "deny"
    reason = output["permissionDecisionReason"]
    assert "awaiting approval" in reason and "apache/up" in reason


@pytest.mark.skipif(sys.platform == "win32", reason="the gh stub needs a POSIX shell on PATH")
def test_the_user_scope_hook_allows_a_clean_head(tmp_path) -> None:
    scripts = lay_out_user_scope(tmp_path / "scripts")
    stub_dir = gh_stub_dir(tmp_path)
    checkout = tmp_path / "checkout"
    write_policy(checkout, "apache/up")

    result = run_hook(
        scripts / "agent-guard.py",
        installed_command(),
        checkout,
        stub_dir,
        tmp_path / "home",
        pending="0",
    )
    assert result.returncode == 0, result.stderr
    assert decision_of(result) is None, "a clean head must pass through without a decision"


def test_the_user_scope_hook_reports_a_missing_resolver(tmp_path) -> None:
    """The old layout through the real hook entry: a named missing artifact.

    Runs everywhere, because the refusal happens before any ``gh`` call: the
    hook denies the write — even a clean one — and the reason is the missing
    ``policy_source.py``, not a verdict about the policy.
    """
    scripts = lay_out_user_scope(tmp_path / "scripts", resolver=False)
    checkout = tmp_path / "checkout"
    write_policy(checkout, "apache/up")

    result = run_hook(
        scripts / "agent-guard.py",
        installed_command(),
        checkout,
        tmp_path / "bin",  # empty: no gh at all, and none is needed to refuse
        tmp_path / "home",
        pending="0",
    )
    assert result.returncode == 0, result.stderr
    decision = decision_of(result)
    assert decision is not None
    output = decision["hookSpecificOutput"]
    assert isinstance(output, dict)
    assert output["permissionDecision"] == "deny"
    reason = output["permissionDecisionReason"]
    assert "policy_source.py" in reason and "missing beside agent-guard" in reason


@pytest.mark.skipif(sys.platform == "win32", reason="the gh stub needs a POSIX shell on PATH")
def test_reinstalling_the_pair_repairs_an_old_install(tmp_path) -> None:
    """The upgrade path, through the real hook: lay down the resolver, guard returns.

    An old install (engine alone) refuses everything with the missing-artifact
    reason; copying the resolver beside the engine — what the re-install does,
    the rest of the layout untouched — restores the guard's real verdict on the
    very next hook run, with no rewiring.
    """
    scripts = lay_out_user_scope(tmp_path / "scripts", resolver=False)
    stub_dir = gh_stub_dir(tmp_path)
    checkout = tmp_path / "checkout"
    write_policy(checkout, "apache/up")

    def run(pending: str) -> dict[str, object] | None:
        return decision_of(
            run_hook(
                scripts / "agent-guard.py",
                installed_command(),
                checkout,
                stub_dir,
                tmp_path / "home",
                pending=pending,
            )
        )

    # Before the repair: the missing artifact, even though the head is clean.
    before = run("0")
    assert before is not None and "missing beside agent-guard" in str(before["hookSpecificOutput"])

    # The re-install's action: the resolver joins the engine, nothing else moves.
    shutil.copyfile(GUARD_COPY, scripts / "policy_source.py")

    # After: the guard's own answer again — pending runs block, policy named.
    after = run("2")
    assert after is not None
    output = after["hookSpecificOutput"]
    assert isinstance(output, dict)
    reason = output["permissionDecisionReason"]
    assert "awaiting approval" in reason and "apache/up" in reason
    assert "missing beside agent-guard" not in reason


# --- the sync-repo fresh host, as the docs' steps actually build it -----------


@pytest.mark.skipif(sys.platform == "win32", reason="needs real symlinks and a POSIX shell for the gh stub")
def test_the_sync_repo_hook_denies_the_label_write_until_approved(tmp_path) -> None:
    """The full fresh-host path the sync docs describe, through a real hook run.

    The store carries exactly the artifacts the docs now track — the pair and
    the rule directory; the fresh host performs exactly the documented steps —
    link the pair, nothing else. The linked engine discovers the mark-ready
    guard beside its real path, asks the policy's upstream about the head, and
    refuses the write while runs await approval; the checkout's own repository
    is never consulted.
    """
    store = lay_out_user_scope(tmp_path / ".claude-config" / "scripts")
    scripts = link_sync_pair(store, tmp_path / "home")
    stub_dir = gh_stub_dir(tmp_path)
    checkout = tmp_path / "checkout"
    write_policy(checkout, "apache/up")
    log = tmp_path / "gh-calls.log"

    result = run_hook(
        scripts / "agent-guard.py",
        installed_command(),
        checkout,
        stub_dir,
        tmp_path / "home",
        pending="2",
        log=log,
    )
    assert result.returncode == 0, result.stderr
    decision = decision_of(result)
    assert decision is not None, "a pending head must be refused through the links"
    output = decision["hookSpecificOutput"]
    assert isinstance(output, dict)
    assert output["permissionDecision"] == "deny"
    reason = output["permissionDecisionReason"]
    assert "awaiting approval" in reason and "apache/up" in reason

    # The mark-ready guard actually ran: the policy's upstream was asked, the
    # checkout's default repository was not.
    asked = log.read_text().splitlines()
    assert any(line.startswith("pr view") and "--repo apache/up" in line for line in asked)
    assert not any(line.startswith("repo view") for line in asked)


@pytest.mark.skipif(sys.platform == "win32", reason="needs real symlinks and a POSIX shell for the gh stub")
def test_the_sync_repo_hook_allows_a_clean_head(tmp_path) -> None:
    store = lay_out_user_scope(tmp_path / ".claude-config" / "scripts")
    scripts = link_sync_pair(store, tmp_path / "home")
    stub_dir = gh_stub_dir(tmp_path)
    checkout = tmp_path / "checkout"
    write_policy(checkout, "apache/up")

    result = run_hook(
        scripts / "agent-guard.py",
        installed_command(),
        checkout,
        stub_dir,
        tmp_path / "home",
        pending="0",
    )
    assert result.returncode == 0, result.stderr
    assert decision_of(result) is None, "a clean head must pass through without a decision"


@pytest.mark.skipif(sys.platform == "win32", reason="needs real symlinks and a POSIX shell for the gh stub")
def test_a_sync_repo_that_tracked_only_the_pair_intercepts_nothing(tmp_path) -> None:
    """The shape the sync-repo docs described before ``guards.d`` was tracked.

    A store with the pair and no rule directory, fresh-hosted per the old
    steps: the linked engine loads its resolver but discovers no guard
    anywhere, and the hook decides nothing — the write would pass through
    silently. This is the regression the tracked ``guards.d`` exists to
    prevent: discovery failing to find a rule directory is not an error, so
    nothing names it; only the docs listing the directory (and the update
    skill flagging its absence as drift) repairs it. Bringing the rules into
    the checkout — what the update does — restores the real verdict on the
    same wiring, with no relinking.
    """
    store = lay_out_user_scope(tmp_path / ".claude-config" / "scripts", rules=False)
    scripts = link_sync_pair(store, tmp_path / "home")
    stub_dir = gh_stub_dir(tmp_path)
    checkout = tmp_path / "checkout"
    write_policy(checkout, "apache/up")

    def run(pending: str) -> dict[str, object] | None:
        return decision_of(
            run_hook(
                scripts / "agent-guard.py",
                installed_command(),
                checkout,
                stub_dir,
                tmp_path / "home",
                pending=pending,
            )
        )

    # Before: no guard, no decision — a pending head passes through.
    assert run("2") is None

    # The update the docs now describe: the checkout gains the tracked guards.d.
    guards_d = store / "guards.d"
    guards_d.mkdir()
    shutil.copyfile(BUNDLED_NO_VERIFY, guards_d / "no_verify_commit.py")
    shutil.copyfile(PLUGIN_MARK_READY, guards_d / "mark_ready.py")

    # After: the mark-ready guard's own answer, same wiring, nothing relinked.
    after = run("2")
    assert after is not None
    output = after["hookSpecificOutput"]
    assert isinstance(output, dict)
    assert output["permissionDecision"] == "deny"
    reason = output["permissionDecisionReason"]
    assert "awaiting approval" in reason and "apache/up" in reason
