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
    canonical = CANONICAL.read_bytes().replace(b"\r\n", b"\n")
    guard = GUARD_COPY.read_bytes().replace(b"\r\n", b"\n")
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
def test_the_write_entry_point_composes_the_same_resolution(
    tmp_path, monkeypatch, committed, policy_reader_stand_in
) -> None:
    """`git_ops.load_source` — what `cli.main` and `batch.load_policy` call."""
    vetted_src = REPO_ROOT / "tools/vetted-ops/src"
    monkeypatch.syspath_prepend(str(vetted_src))
    from vetted_ops import git_ops
    from vetted_ops import policy_source as shipped

    if policy_reader_stand_in is not None:
        monkeypatch.setattr(shipped, "read_regular_file", policy_reader_stand_in(shipped))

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
def test_the_dispatcher_keeps_its_order_around_the_shared_steps(
    tmp_path, monkeypatch, committed, policy_reader_stand_in
) -> None:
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

    if policy_reader_stand_in is not None:
        # `config._approved` imports the reader by name and reads through its own
        # module's global: stood in there too, or approval cannot run here.
        for module in (shipped, shipped_config):
            monkeypatch.setattr(module, "read_regular_file", policy_reader_stand_in(module))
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
    """The launch as one command line, the label quoted — as the skill writes it,
    through the protected-cache launcher."""
    argv = ["~/.claude/magpie/vetted-ops/launcher/vetted-op", *vetted_argv(policy_from)[4:-1]]
    return " ".join(argv) + f' "{READY}"'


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
