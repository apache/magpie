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

"""Tests for ``ci-pytest-batches.py``: which members the `tests` workflow runs, in which jobs."""

import importlib.util
import io
import json
import shutil
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "ci-pytest-batches.py"
REPO_ROOT = Path(__file__).resolve().parents[3]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ci_pytest_batches", _SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cpb = _load()


def _workspace(tmp_path: Path, members: dict[str, str]) -> Path:
    """`members` maps a member path to its pyproject `[tool]` text."""
    listed = ", ".join(f'"{p}"' for p in members)
    (tmp_path / "pyproject.toml").write_text(f"[tool.uv.workspace]\nmembers = [{listed}]\n")
    for path, tool in members.items():
        (tmp_path / path / "tests").mkdir(parents=True)
        (tmp_path / path / "pyproject.toml").write_text(
            f'[project]\nname = "pkg-{path.rsplit("/", 1)[-1]}"\n' + tool
        )
    return tmp_path


PYTEST = "[tool.pytest.ini_options]\ntestpaths = ['tests']\n"


def _reads(*paths: str) -> str:
    return "[tool.magpie.checks]\nreads = " + json.dumps(paths) + "\n"


@pytest.mark.parametrize(
    ("changed", "picked"),
    [
        ("tools/a/recipe.md", ["tools/a"]),
        ("docs/shared.md", ["tools/a", "tools/b"]),
        ("docs/data.json", ["tools/a"]),
        ("docs/recipes/new.md", ["tools/a"]),
        ("docs/recipes/nested/deleted.md", ["tools/a"]),
        ("tools/a/.claude-plugin/plugin.json", ["tools/a"]),
        ("tools/a/README.md", []),
        ("docs/shared.md.bak", []),
        ("docs/SHARED.md", []),
        ("other/docs/shared.md", []),
        ("docs/recipes/example.txt", []),
    ],
)
def test_declared_reads_select_consumers_without_requiring_files_to_exist(tmp_path, changed, picked):
    root = _workspace(
        tmp_path,
        {
            "tools/a": PYTEST
            + _reads(
                "tools/a/recipe.md",
                "docs/shared.md",
                "docs/data.json",
                "docs/recipes/**/*.md",
                "tools/a/.claude-plugin/plugin.json",
            ),
            "tools/b": PYTEST + _reads("docs/shared.md"),
            "tools/c": PYTEST,
        },
    )
    assert cpb.select(root, [changed]) == picked


def test_declared_reads_propagate_to_transitive_dependents(tmp_path):
    root = _workspace(
        tmp_path,
        {
            "tools/a": PYTEST + _reads("docs/input.md"),
            "tools/b": 'dependencies = ["pkg-a"]\n' + PYTEST,
            "tools/c": '[dependency-groups]\ntest = ["pkg-b"]\n' + PYTEST,
        },
    )
    assert cpb.select(root, ["docs/input.md"]) == ["tools/a", "tools/b", "tools/c"]


def test_declared_reads_respect_pytest_opt_out(tmp_path):
    root = _workspace(
        tmp_path,
        {
            "tools/a": _reads("docs/input.md"),
            "tools/b": PYTEST + _reads("docs/input.md") + 'skip = ["pytest"]\n',
        },
    )
    assert cpb.select(root, ["docs/input.md"]) == []


@pytest.mark.parametrize(
    "reads",
    [
        '"docs/input.md"',
        "[1]",
        '[""]',
        '["/docs/input.md"]',
        '["../input.md"]',
        '["docs/../input.md"]',
        '["C:/input.md"]',
        "['docs\\input.md']",
    ],
)
def test_invalid_reads_fail_instead_of_silently_missing_tests(tmp_path, reads):
    root = _workspace(tmp_path, {"tools/a": PYTEST + f"[tool.magpie.checks]\nreads = {reads}\n"})
    with pytest.raises(ValueError, match=r"tools/a/pyproject.toml: tool.magpie.checks.reads"):
        cpb.select(root, ["docs/input.md"])


def test_single_star_does_not_match_nested_inputs(tmp_path):
    root = _workspace(tmp_path, {"tools/a": PYTEST + _reads("docs/*.md")})
    assert cpb.select(root, ["docs/input.md"]) == ["tools/a"]
    assert cpb.select(root, ["docs/nested/input.md"]) == []


def test_declared_reads_use_the_same_selection_for_paths_and_matrix(tmp_path, monkeypatch, capsys):
    root = _workspace(tmp_path, {"tools/a": PYTEST + _reads("docs/input.md"), "tools/b": PYTEST})
    for flags in (["--paths"], []):
        monkeypatch.setattr("sys.stdin", io.StringIO("docs\\input.md\n"))
        assert cpb.main(["--root", str(root), "--changed-file", "-", *flags]) == 0
        output = capsys.readouterr().out
        if flags:
            assert output == "tools/a\n"
        else:
            assert json.loads(output) == [{"key": "a", "name": "a", "paths": "tools/a", "packages": "pkg-a"}]


@pytest.mark.parametrize(
    ("changed", "consumer"),
    [
        (".pre-commit-config.yaml", "tools/dev"),
        ("tools/gmail/operations.md", "tools/gmail/oauth-draft"),
        ("tools/dev/blocks/pre-pr-adversarial-review.md", "tools/adversarial-review"),
        ("organizations/ASF/organization.md", "tools/cve-tool"),
        ("tools/agent-isolation/agents/magpie-gatherer.md", "tools/agent-isolation"),
    ],
)
def test_real_inputs_select_their_consumers(changed, consumer):
    assert consumer in cpb.select(REPO_ROOT, [changed])


def test_only_members_with_pytest_and_no_opt_out_are_picked(tmp_path):
    root = _workspace(
        tmp_path,
        {
            "tools/a": PYTEST,
            "tools/b": "[tool.ruff]\n",
            "tools/c": PYTEST + "[tool.magpie.checks]\nskip = ['pytest']\n",
        },
    )
    assert cpb.select(root, None) == ["tools/a"]


@pytest.mark.parametrize(
    ("changed", "picked"),
    [
        (["tools/a/src/x.py"], ["tools/a"]),
        (["tools/a/tests/fixtures/data.json"], ["tools/a"]),
        (["tools/a/README.md"], []),
        (["tools/a/scripts/run.sh"], ["tools/a"]),
        (["tools/a/pyproject.toml"], ["tools/a"]),
        (["tools/a/.claude-plugin/plugin.json"], []),
        (["uv.lock"], ["tools/a", "tools/b"]),
        ([".github/workflows/ci.yml"], ["tools/a", "tools/b"]),
        ([".github/workflows/tests.yml"], ["tools/a", "tools/b"]),
        (["tools/dev/ci-pytest-batches.py"], ["tools/a", "tools/b"]),
        ([], []),
    ],
)
def test_a_pull_request_picks_only_what_it_changed(tmp_path, changed, picked):
    root = _workspace(tmp_path, {"tools/a": PYTEST, "tools/b": PYTEST})
    assert cpb.select(root, changed) == picked


def test_a_change_behind_a_member_symlink_picks_the_member(tmp_path):
    root = _workspace(tmp_path, {"tools/a": PYTEST, "tools/b": PYTEST})
    (root / "plugins" / "shared").mkdir(parents=True)
    (root / "tools" / "a" / "src").mkdir()
    try:
        (root / "tools" / "a" / "src" / "shared").symlink_to(
            root / "plugins" / "shared", target_is_directory=True
        )
    except OSError as exc:
        pytest.skip(f"symlinks not supported on this platform: {exc}")
    assert cpb.select(root, ["plugins/shared/x.py"]) == ["tools/a"]


@pytest.mark.parametrize(
    ("changed", "picked"),
    [
        (["tools/c/src/z.py"], ["tools/a", "tools/b", "tools/c"]),
        (["tools/b/src/y.py"], ["tools/a", "tools/b"]),
        (["tools/a/src/x.py"], ["tools/a"]),
    ],
)
def test_a_change_picks_the_members_depending_on_it(tmp_path, changed, picked):
    root = _workspace(
        tmp_path,
        {
            "tools/a": '[project.optional-dependencies]\nall = ["pkg-b>=1"]\n' + PYTEST,
            "tools/b": 'dependencies = ["Pkg_C"]\n' + PYTEST,
            "tools/c": PYTEST,
        },
    )
    assert cpb.select(root, changed) == picked


def test_a_dependency_group_makes_a_dependent(tmp_path):
    root = _workspace(
        tmp_path,
        {"tools/a": '[dependency-groups]\ndev = ["pkg-b"]\n' + PYTEST, "tools/b": PYTEST},
    )
    assert cpb.select(root, ["tools/b/src/y.py"]) == ["tools/a", "tools/b"]


def test_the_shared_toolchain_does_not_make_a_dependent(tmp_path):
    root = _workspace(
        tmp_path,
        {
            "tools/a": '[dependency-groups]\ndev = ["magpie-dev"]\n' + PYTEST,
            "tools/dev": PYTEST,
        },
    )
    (root / "tools" / "dev" / "pyproject.toml").write_text('[project]\nname = "magpie-dev"\n' + PYTEST)
    assert cpb.select(root, ["tools/dev/src/z.py"]) == ["tools/dev"]


def test_the_cli_reads_stdin_with_dash(tmp_path, monkeypatch, capsys):
    root = _workspace(tmp_path, {"tools/a": PYTEST, "tools/b": PYTEST})
    monkeypatch.setattr("sys.stdin", io.StringIO("tools\\a\\src\\x.py\ntools/b/tests/test_y.py\n"))
    assert cpb.main(["--root", str(root), "--changed-file", "-", "--paths"]) == 0
    assert capsys.readouterr().out == "tools/a\ntools/b\n"


def test_the_cli_prints_the_picked_paths(tmp_path, capsys):
    root = _workspace(tmp_path, {"tools/a": PYTEST, "tools/b": PYTEST})
    changed = tmp_path / "changed.txt"
    changed.write_text("tools/a/src/x.py\ntools/b/tests/test_y.py\n")
    assert cpb.main(["--root", str(root), "--changed-file", str(changed), "--paths"]) == 0
    assert capsys.readouterr().out == "tools/a\ntools/b\n"


def test_up_to_solo_max_members_get_one_job_each_named_after_the_member():
    paths = [f"tools/m{i}" for i in range(cpb.SOLO_MAX)]
    out = cpb.batches(paths, dict.fromkeys(paths, 1))
    assert [b["name"] for b in out] == [f"m{i}" for i in range(cpb.SOLO_MAX)]
    assert [b["paths"] for b in out] == paths


def test_more_members_are_capped_at_max_batches_and_balanced():
    paths = [f"tools/m{i:02}" for i in range(49)]
    weights = {p: (i % 7 + 1) * 100 for i, p in enumerate(paths)}
    out = cpb.batches(paths, weights)
    assert len(out) == cpb.MAX_BATCHES
    grouped = [b["paths"].split() for b in out]
    assert sorted(p for g in grouped for p in g) == paths
    loads = [sum(weights[p] for p in g) for g in grouped]
    assert max(loads) - min(loads) <= max(weights.values())
    assert [b["key"] for b in out] == [f"batch-{i}" for i in range(1, cpb.MAX_BATCHES + 1)]


def test_a_batch_name_lists_three_members_then_a_count():
    paths = [f"tools/m{i:02}" for i in range(cpb.MAX_BATCHES * 5)]
    first = cpb.batches(paths, dict.fromkeys(paths, 1))[0]
    assert first["name"].startswith(f"1/{cpb.MAX_BATCHES}: ")
    assert first["name"].endswith(", +2")


def test_the_split_is_deterministic():
    paths = [f"tools/m{i:02}" for i in range(20)]
    weights = dict.fromkeys(paths, 5)
    assert cpb.batches(paths, weights) == cpb.batches(list(reversed(paths)), weights)


def test_the_cli_prints_the_matrix(tmp_path, capsys):
    root = _workspace(tmp_path, {"tools/a": PYTEST, "tools/b": PYTEST})
    changed = tmp_path / "changed.txt"
    changed.write_text("tools/b/src/y.py\n")
    assert cpb.main(["--root", str(root), "--changed-file", str(changed)]) == 0
    assert json.loads(capsys.readouterr().out) == [
        {"key": "b", "name": "b", "paths": "tools/b", "packages": "pkg-b"}
    ]


def test_packages_follow_the_paths_of_each_batch(tmp_path, capsys):
    members = {f"tools/m{i:02}": PYTEST for i in range(cpb.SOLO_MAX + 3)}
    root = _workspace(tmp_path, members)
    assert cpb.main(["--root", str(root)]) == 0
    for batch in json.loads(capsys.readouterr().out):
        names = [p.rsplit("/", 1)[-1] for p in batch["paths"].split()]
        assert batch["packages"].split() == [f"pkg-{n}" for n in names]


@pytest.mark.skipif(not (REPO_ROOT / "pyproject.toml").is_file(), reason="needs the framework tree")
def test_the_real_workspace_splits_into_the_capped_batches():
    paths = cpb.select(REPO_ROOT, None)
    assert len(paths) > cpb.SOLO_MAX
    out = cpb.batches(paths, {p: cpb.weight(REPO_ROOT, p) for p in paths})
    assert len(out) == cpb.MAX_BATCHES
    assert sorted(p for b in out for p in b["paths"].split()) == sorted(paths)


def test_single_job_puts_every_member_into_one_job():
    paths = [f"tools/m{i:02}" for i in range(cpb.SOLO_MAX + 5)]
    out = cpb.single_job(paths)
    assert len(out) == 1
    assert out[0]["key"] == "all"
    assert out[0]["paths"].split() == paths
    assert out[0]["name"] == f"{len(paths)} members: m00, m01, m02, +{len(paths) - 3}"


def test_single_job_names_a_lone_member_after_it():
    assert cpb.single_job(["tools/a"]) == [{"key": "all", "name": "a", "paths": "tools/a"}]


def test_single_job_of_an_empty_selection_is_no_job():
    # `[]` is what the workflow skips the pytest job on.
    assert cpb.single_job([]) == []


def test_the_cli_prints_a_single_job_with_its_packages(tmp_path, capsys):
    members = {f"tools/m{i:02}": PYTEST for i in range(cpb.SOLO_MAX + 3)}
    root = _workspace(tmp_path, members)
    assert cpb.main(["--root", str(root), "--single-job"]) == 0
    (job,) = json.loads(capsys.readouterr().out)
    assert job["paths"].split() == sorted(members)
    assert job["packages"].split() == [f"pkg-{p.rsplit('/', 1)[-1]}" for p in sorted(members)]


def test_the_cli_prints_no_single_job_for_an_empty_selection(tmp_path, capsys):
    root = _workspace(tmp_path, {"tools/a": PYTEST})
    changed = tmp_path / "changed.txt"
    changed.write_text("docs/unrelated.md\n")
    assert cpb.main(["--root", str(root), "--changed-file", str(changed), "--single-job"]) == 0
    assert json.loads(capsys.readouterr().out) == []


# --- `--base-ref`: a root pyproject.toml or uv.lock read by content ---------

_ROOT = '[project]\nname = "root"\nversion = "1.0.dev1"\n\n[tool.uv.workspace]\nmembers = ["tools/a", "tools/b", "tools/c"]\n'


def _lock(entries: dict[str, tuple[str, list[str]]], top: str = "") -> str:
    """`entries` maps a package name to its version and dependency names."""
    out = ["version = 1", "revision = 3", 'requires-python = ">=3.14"', top, ""]
    for name, (version, deps) in entries.items():
        out += ["[[package]]", f'name = "{name}"', f'version = "{version}"']
        if deps:
            out.append("dependencies = [" + ", ".join(f'{{ name = "{d}" }}' for d in deps) + "]")
        out.append("")
    return "\n".join(out)


_BASE_LOCK = {
    "root": ("1.0.dev1", []),
    "pkg-a": ("0.1", ["requests"]),
    "pkg-b": ("0.1", ["pkg-c"]),
    "pkg-c": ("0.1", ["idna"]),
    "requests": ("2.0", ["idna"]),
    "idna": ("3.0", []),
}


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    """A workspace committed to git as the base; the test edits its files on top."""
    if shutil.which("git") is None:
        pytest.skip("needs git")
    _workspace(tmp_path, {"tools/a": PYTEST, "tools/b": PYTEST, "tools/c": PYTEST})
    (tmp_path / "pyproject.toml").write_text(_ROOT)
    (tmp_path / "uv.lock").write_text(_lock(_BASE_LOCK))
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    _git(tmp_path, *identity, "commit", "-q", "-m", "base")
    return tmp_path


def _select(root: Path, *changed: str, base: str | None = "HEAD") -> list[str]:
    return cpb.select(root, list(changed), base)


def test_a_version_only_root_bump_picks_nothing(repo):
    (repo / "pyproject.toml").write_text(_ROOT.replace("1.0.dev1", "1.0.dev2"))
    lock = dict(_BASE_LOCK, root=("1.0.dev2", []))
    (repo / "uv.lock").write_text(_lock(lock))
    assert _select(repo, "pyproject.toml", "uv.lock") == []


def test_any_other_root_pyproject_change_picks_everything(repo):
    (repo / "pyproject.toml").write_text(_ROOT + '\n[tool.uv]\nexclude-newer = "7 days"\n')
    assert _select(repo, "pyproject.toml") == ["tools/a", "tools/b", "tools/c"]


def test_without_a_base_ref_a_shared_input_picks_everything(repo):
    assert _select(repo, "uv.lock", base=None) == ["tools/a", "tools/b", "tools/c"]


@pytest.mark.parametrize(
    ("bumped", "picked"),
    [
        ("requests", ["tools/a"]),
        # Reached through the member `pkg-c`, which `pkg-b` depends on.
        ("idna", ["tools/a", "tools/b", "tools/c"]),
        ("pkg-c", ["tools/b", "tools/c"]),
    ],
)
def test_a_lock_change_picks_the_members_whose_closure_holds_it(repo, bumped, picked):
    version, deps = _BASE_LOCK[bumped]
    (repo / "uv.lock").write_text(_lock(dict(_BASE_LOCK, **{bumped: (version + ".1", deps)})))
    assert _select(repo, "uv.lock") == picked


def test_a_new_package_in_the_lock_picks_the_members_now_using_it(repo):
    lock = dict(_BASE_LOCK, **{"pkg-a": ("0.1", ["requests", "certifi"]), "certifi": ("1.0", [])})
    (repo / "uv.lock").write_text(_lock(lock))
    assert _select(repo, "uv.lock") == ["tools/a"]


def test_new_resolution_markers_alone_pick_nothing(repo):
    (repo / "uv.lock").write_text(_lock(_BASE_LOCK, top="resolution-markers = [\"sys_platform == 'win32'\"]"))
    assert _select(repo, "uv.lock") == []


def test_a_lock_change_outside_the_packages_picks_everything(repo):
    (repo / "uv.lock").write_text(_lock(_BASE_LOCK, top='[options]\nexclude-newer = "2026-01-01T00:00:00Z"'))
    assert _select(repo, "uv.lock") == ["tools/a", "tools/b", "tools/c"]


def test_a_root_lock_entry_changed_beyond_its_version_picks_everything(repo):
    (repo / "uv.lock").write_text(_lock(dict(_BASE_LOCK, root=("1.0.dev1", ["idna"]))))
    assert _select(repo, "uv.lock") == ["tools/a", "tools/b", "tools/c"]


def test_an_unreadable_base_picks_everything(repo):
    (repo / "uv.lock").write_text(_lock(dict(_BASE_LOCK, requests=("2.1", ["idna"]))))
    assert _select(repo, "uv.lock", base="no-such-ref") == ["tools/a", "tools/b", "tools/c"]


def test_other_shared_inputs_still_pick_everything_with_a_base_ref(repo):
    assert _select(repo, ".github/workflows/tests.yml") == ["tools/a", "tools/b", "tools/c"]


def test_a_lock_change_adds_to_the_members_a_pull_request_touched(repo):
    (repo / "uv.lock").write_text(_lock(dict(_BASE_LOCK, requests=("2.1", ["idna"]))))
    # `tools/b` depends on `pkg-c` only in this fixture's lock, not in its
    # pyproject.toml, which is where the dependents of a touched member come from.
    assert _select(repo, "uv.lock", "tools/c/src/x.py") == ["tools/a", "tools/c"]
