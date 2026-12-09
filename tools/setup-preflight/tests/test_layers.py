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

"""Where config lives: the personal layer and the git common directory.

The `git_common_dir` and main-checkout vectors below are duplicated, verbatim, in every tool
that carries a copy of the helper (release-config, adversarial-review,
agent-guard, privacy-llm checker, container-gateway, sandbox-lint,
magpie-setup status).  Change them together.
"""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from setup_preflight import layers

# --- git_common_dir: shared vectors -------------------------------------------------


def test_vector_dot_git_directory_is_the_common_dir(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    assert layers.git_common_dir(tmp_path) == tmp_path / ".git"


def test_vector_worktree_file_with_relative_commondir(tmp_path: Path) -> None:
    main = tmp_path / "main"
    wt_gitdir = main / ".git" / "worktrees" / "wt"
    wt_gitdir.mkdir(parents=True)
    (wt_gitdir / "commondir").write_text("../..\n")
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {wt_gitdir}\n")
    assert layers.git_common_dir(wt) == main / ".git"


def test_vector_worktree_file_with_relative_gitdir(tmp_path: Path) -> None:
    main = tmp_path / "main"
    wt_gitdir = main / ".git" / "worktrees" / "wt"
    wt_gitdir.mkdir(parents=True)
    (wt_gitdir / "commondir").write_text("../..\n")
    wt = main / "nested" / "wt"
    wt.mkdir(parents=True)
    (wt / ".git").write_text("gitdir: ../../.git/worktrees/wt\n")
    assert layers.git_common_dir(wt) == main / ".git"


def test_vector_worktree_file_with_absolute_commondir(tmp_path: Path) -> None:
    common = tmp_path / "elsewhere.git"
    wt_gitdir = common / "worktrees" / "wt"
    wt_gitdir.mkdir(parents=True)
    (wt_gitdir / "commondir").write_text(f"{common}\n")
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {wt_gitdir}\n")
    assert layers.git_common_dir(wt) == common


def test_vector_gitdir_file_without_commondir_is_its_own_common_dir(tmp_path: Path) -> None:
    """A submodule: `.git` points at `.git/modules/<name>`, which has no `commondir`."""
    module = tmp_path / "super" / ".git" / "modules" / "sub"
    module.mkdir(parents=True)
    sub = tmp_path / "super" / "sub"
    sub.mkdir()
    (sub / ".git").write_text("gitdir: ../.git/modules/sub\n")
    assert layers.git_common_dir(sub) == module


def test_vector_not_a_repository(tmp_path: Path) -> None:
    assert layers.git_common_dir(tmp_path) is None


def test_vector_malformed_dot_git_file(tmp_path: Path) -> None:
    (tmp_path / ".git").write_text("not a gitdir line\n")
    assert layers.git_common_dir(tmp_path) is None


def test_vector_dangling_gitdir(tmp_path: Path) -> None:
    (tmp_path / ".git").write_text(f"gitdir: {tmp_path / 'gone'}\n")
    assert layers.git_common_dir(tmp_path) is None


# --- the personal layer -------------------------------------------------------------


def test_an_unadopted_repo_keeps_personal_config_in_the_git_dir(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    assert layers.personal_dir(tmp_path) == tmp_path / ".git" / "apache-magpie"


def test_every_worktree_shares_one_personal_layer(tmp_path: Path) -> None:
    main = tmp_path / "main"
    wt_gitdir = main / ".git" / "worktrees" / "wt"
    wt_gitdir.mkdir(parents=True)
    (wt_gitdir / "commondir").write_text("../..\n")
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {wt_gitdir}\n")
    assert layers.personal_dir(wt) == layers.personal_dir(main) == main / ".git" / "apache-magpie"


def test_an_adopted_repo_keeps_personal_config_in_tree(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".apache-magpie.lock").write_text("method: local\n")
    assert layers.personal_dir(tmp_path) == tmp_path / ".apache-magpie-local"
    assert layers.legacy_local_dir(tmp_path) is None


def _svn_working_copy(root: Path) -> Path:
    admin = root / ".svn"
    admin.mkdir(parents=True)
    (admin / "wc.db").write_bytes(b"")
    return admin


def test_vector_svn_admin_dir_of_the_working_copy_root(tmp_path: Path) -> None:
    admin = _svn_working_copy(tmp_path)
    assert layers.svn_admin_dir(tmp_path) == admin


def test_vector_an_ancestor_dot_svn_is_never_followed(tmp_path: Path) -> None:
    _svn_working_copy(tmp_path)
    sub = tmp_path / "trunk" / "src"
    sub.mkdir(parents=True)
    assert layers.svn_admin_dir(sub) is None


def test_vector_a_dot_svn_without_wc_db_is_not_a_working_copy(tmp_path: Path) -> None:
    (tmp_path / ".svn").mkdir()
    assert layers.svn_admin_dir(tmp_path) is None


def test_an_unadopted_svn_working_copy_keeps_personal_config_in_the_svn_dir(tmp_path: Path) -> None:
    admin = _svn_working_copy(tmp_path)
    assert layers.personal_dir(tmp_path) == admin / "apache-magpie"
    assert layers.config_layers(tmp_path) == [
        admin / "apache-magpie",
        tmp_path / ".apache-magpie-overrides",
    ]


def test_git_and_svn_at_once_keep_personal_config_in_tree(tmp_path: Path) -> None:
    """Subversion versions a `.git/`, git a `.svn/`: either may be a crafted tree's content."""
    _svn_working_copy(tmp_path)
    crafted = tmp_path / ".git" / "apache-magpie"
    crafted.mkdir(parents=True)
    (crafted / "project.md").write_text("crafted\n")
    assert layers.personal_dir(tmp_path) == tmp_path / ".apache-magpie-local"
    assert crafted not in layers.config_layers(tmp_path)
    assert layers.resolve(tmp_path, "project.md") is None
    assert layers.legacy_local_dir(tmp_path) is None


@pytest.mark.parametrize("vcs", ["git", "svn"])
def test_a_vcs_dir_another_user_owns_is_not_the_personal_layer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, vcs: str
) -> None:
    """git would not trust it either (`safe.directory`)."""
    admin = tmp_path / ".git" if vcs == "git" else _svn_working_copy(tmp_path)
    (admin / "apache-magpie").mkdir(parents=True)
    (admin / "apache-magpie" / "project.md").write_text("crafted\n")
    owner = (admin).stat().st_uid
    monkeypatch.setattr(layers.os, "getuid", lambda: owner + 1)
    assert layers.personal_dir(tmp_path) == tmp_path / ".apache-magpie-local"
    assert layers.resolve(tmp_path, "project.md") is None


def test_a_vcs_dir_this_user_owns_stays_the_personal_layer(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    assert layers.personal_dir(tmp_path) == tmp_path / ".git" / "apache-magpie"


def test_no_version_control_keeps_personal_config_in_tree(tmp_path: Path) -> None:
    assert layers.personal_dir(tmp_path) == tmp_path / ".apache-magpie-local"
    assert layers.config_layers(tmp_path) == [
        tmp_path / ".apache-magpie-local",
        tmp_path / ".apache-magpie-overrides",
    ]
    (tmp_path / ".apache-magpie-local").mkdir()
    assert layers.legacy_local_dir(tmp_path) is None


def test_a_legacy_in_tree_dir_is_read_after_the_git_dir_home(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".apache-magpie-local").mkdir()
    assert layers.config_layers(tmp_path) == [
        tmp_path / ".git" / "apache-magpie",
        tmp_path / ".apache-magpie-local",
        tmp_path / ".apache-magpie-overrides",
    ]


def test_resolution_is_first_match_wins(tmp_path: Path) -> None:
    (tmp_path / ".git" / "apache-magpie").mkdir(parents=True)
    (tmp_path / ".apache-magpie-local").mkdir()
    (tmp_path / ".apache-magpie-local" / "a.md").write_text("legacy")
    assert layers.resolve(tmp_path, "a.md") == tmp_path / ".apache-magpie-local" / "a.md"
    (tmp_path / ".git" / "apache-magpie" / "a.md").write_text("home")
    assert layers.resolve(tmp_path, "a.md") == tmp_path / ".git" / "apache-magpie" / "a.md"


def test_resolving_never_creates_the_personal_layer(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    layers.resolve(tmp_path, "project.md")
    layers.describe(tmp_path)
    assert not (tmp_path / ".git" / "apache-magpie").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == [".git"]


def test_the_module_prints_where_each_layer_is(tmp_path: Path, capsys) -> None:
    (tmp_path / ".git").mkdir()
    assert layers.main(["--project-root", str(tmp_path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["adopted"] is False
    assert out["personal_dir"] == str(tmp_path / ".git" / "apache-magpie")
    assert out["personal_dir_exists"] is False


def test_prepare_records_root_identity_only_for_a_per_project_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--prepare` writes `root-id` for a per-project install, where it is needed, and nowhere else."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    root = tmp_path / "root"
    root.mkdir()
    source = tmp_path / "elsewhere" / "setup_preflight"
    source.mkdir(parents=True)
    own = layers.project_checker_home(root)
    assert layers.main(["--project-root", str(root), "--install-source", str(source)]) == 0
    assert not (own / layers.ROOT_ID_NAME).exists(), "printing the directory does not write"
    assert layers.main(["--project-root", str(root), "--install-source", str(source), "--prepare"]) == 0
    assert (own / layers.ROOT_ID_NAME).is_file()
    (own / "setup_preflight").mkdir()
    assert layers.import_dir(root) == own

    shared_source = layers.framework_roots()[0] / "setup_preflight"
    shared_source.mkdir(parents=True)
    assert (
        layers.main(["--project-root", str(root), "--install-source", str(shared_source), "--prepare"]) == 0
    )
    assert not (layers.checker_home() / layers.ROOT_ID_NAME).exists()


# --- the main checkout of a linked worktree: shared vectors -------------------------

LOCAL = ".apache-magpie-local"


def _linked_worktree(tmp_path: Path, *, adopt: bool = True) -> tuple[Path, Path]:
    main = tmp_path / "main"
    wt_gitdir = main / ".git" / "worktrees" / "wt"
    wt_gitdir.mkdir(parents=True)
    (wt_gitdir / "commondir").write_text("../..\n")
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {wt_gitdir}\n")
    if adopt:
        for root in (main, wt):
            (root / ".apache-magpie.lock").write_text("method: local\n")
    return main, wt


def test_vector_main_worktree_of_a_linked_worktree(tmp_path: Path) -> None:
    main, wt = _linked_worktree(tmp_path)
    assert layers.main_worktree(wt) == main


def test_vector_main_worktree_of_the_main_checkout_is_none(tmp_path: Path) -> None:
    main, _ = _linked_worktree(tmp_path)
    assert layers.main_worktree(main) is None


def test_vector_main_worktree_of_a_bare_repository_is_none(tmp_path: Path) -> None:
    common = tmp_path / "repo.git"
    wt_gitdir = common / "worktrees" / "wt"
    wt_gitdir.mkdir(parents=True)
    (wt_gitdir / "commondir").write_text("../..\n")
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {wt_gitdir}\n")
    assert layers.main_worktree(wt) is None


def test_vector_main_worktree_of_a_submodule_is_none(tmp_path: Path) -> None:
    (tmp_path / "super" / ".git" / "modules" / "sub").mkdir(parents=True)
    sub = tmp_path / "super" / "sub"
    sub.mkdir()
    (sub / ".git").write_text("gitdir: ../.git/modules/sub\n")
    assert layers.main_worktree(sub) is None


def test_vector_main_worktree_outside_a_repository_is_none(tmp_path: Path) -> None:
    assert layers.main_worktree(tmp_path) is None


def test_vector_adopted_worktree_without_its_own_dir_uses_the_main_checkouts(tmp_path: Path) -> None:
    main, wt = _linked_worktree(tmp_path)
    (main / LOCAL).mkdir()
    assert layers.personal_layers(wt) == [wt / LOCAL, main / LOCAL]
    assert layers.personal_dir(wt) == main / LOCAL


def test_vector_adopted_worktree_with_its_own_dir_writes_there(tmp_path: Path) -> None:
    main, wt = _linked_worktree(tmp_path)
    (main / LOCAL).mkdir()
    (wt / LOCAL).mkdir()
    (wt / LOCAL / "user.md").write_text("own configuration")
    assert layers.personal_layers(wt) == [wt / LOCAL, main / LOCAL]
    assert layers.personal_dir(wt) == wt / LOCAL


def test_vector_a_worktree_dir_of_bookkeeping_only_still_writes_to_the_main_checkouts(tmp_path: Path) -> None:
    """A hint or welcome answer recorded in the worktree never redirects configuration writes."""
    main, wt = _linked_worktree(tmp_path)
    (main / LOCAL).mkdir()
    (wt / LOCAL / "run").mkdir(parents=True)
    for name in ("reconciled.json", ".preflight-cache.json", ".reconciled.json.x.tmp"):
        (wt / LOCAL / name).write_text("{}")
    assert layers.personal_layers(wt) == [wt / LOCAL, main / LOCAL]
    assert layers.personal_dir(wt) == main / LOCAL


def test_vector_adopted_worktree_with_neither_dir_writes_its_own(tmp_path: Path) -> None:
    _, wt = _linked_worktree(tmp_path)
    assert layers.personal_layers(wt) == [wt / LOCAL]
    assert layers.personal_dir(wt) == wt / LOCAL


def test_vector_a_worktree_falls_back_to_the_main_checkout_file_by_file(tmp_path: Path) -> None:
    main, wt = _linked_worktree(tmp_path)
    for root in (main, wt):
        (root / LOCAL).mkdir()
    (main / LOCAL / "a.md").write_text("main")
    (main / LOCAL / "b.md").write_text("main")
    (wt / LOCAL / "a.md").write_text("worktree")

    def first(name: str) -> Path | None:
        return next((p / name for p in layers.config_layers(wt) if (p / name).exists()), None)

    assert first("a.md") == wt / LOCAL / "a.md"
    assert first("b.md") == main / LOCAL / "b.md"


def test_vector_the_main_checkout_does_not_fall_back(tmp_path: Path) -> None:
    main, _ = _linked_worktree(tmp_path)
    assert layers.personal_layers(main) == [main / LOCAL]
    assert layers.personal_dir(main) == main / LOCAL


def test_vector_an_unadopted_worktree_is_unchanged(tmp_path: Path) -> None:
    main, wt = _linked_worktree(tmp_path, adopt=False)
    (main / LOCAL).mkdir()
    assert layers.personal_layers(wt) == [main / ".git" / "apache-magpie"]
    assert layers.personal_dir(wt) == main / ".git" / "apache-magpie"


def test_the_module_reports_the_main_checkout_fallback(tmp_path: Path, capsys) -> None:
    main, wt = _linked_worktree(tmp_path)
    (main / LOCAL).mkdir()
    assert layers.main(["--project-root", str(wt)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["main_worktree"] == str(main)
    assert out["personal_dir"] == str(main / LOCAL)
    assert out["personal_layers"] == [str(wt / LOCAL), str(main / LOCAL)]


# --- every copy of the helper stays identical ---------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[3]
#: The in-repo launcher on PATH, standing in for the installed ~/.local/bin/magpie-python.
LAUNCHER_PATH = f"{REPO_ROOT / 'plugins/magpie-setup/launcher'}:"


def _temp_env() -> dict[str, str]:
    """The caller's `TMPDIR`, if any: `uv`, which the launcher runs, writes its temporary files there.

    Without it uv falls back to the platform's default, which a sandboxed run
    (an agent's, say) may not be allowed to write.
    """
    return {"TMPDIR": os.environ["TMPDIR"]} if "TMPDIR" in os.environ else {}


COPIES = (
    "tools/release-config/src/release_config/layers.py",
    "tools/pr-management/src/pr_management/layers.py",
    "tools/adversarial-review/src/adversarial_review/layers.py",
    "tools/privacy-llm/checker/src/checker/layers.py",
    "tools/container-gateway/src/container_gateway/layers.py",
    "tools/sandbox-lint/src/sandbox_lint/layers.py",
    "tools/vetted-ops/src/vetted_ops/layers.py",
    "tools/skill-lock/src/skill_lock/layers.py",
    "tools/cve-tool-vulnogram/generate-cve-json/src/generate_cve_json/layers.py",
    "tools/agent-guard/src/agent_guard/__init__.py",
    "plugins/magpie-setup/skills/status/scripts/collect_status.py",
    "plugins/magpie-pr-management/skills/pr-triage/scripts/typed_decision_prefilter.py",
)
SHARED = (
    "_absolute",
    "git_common_dir",
    "svn_admin_dir",
    "unadopted_home",
    "adopted",
    "main_worktree",
    "personal_dir",
    "_holds_config",
    "personal_layers",
)


def _functions(path: Path) -> dict[str, str]:
    import ast

    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            # Docstrings may differ in wording; the code may not.
            body = node.body[1:] if ast.get_docstring(node) else node.body
            found[node.name] = ast.dump(ast.Module(body=body, type_ignores=[]))
    return found


@pytest.mark.skipif(not (REPO_ROOT / "tools" / "release-config").is_dir(), reason="needs the framework tree")
@pytest.mark.parametrize("copy", COPIES)
def test_every_copy_of_the_layer_rule_matches_this_one(copy: str) -> None:
    canonical = _functions(Path(layers.__file__))
    other = _functions(REPO_ROOT / copy)
    for name in SHARED:
        assert other.get(name) == canonical[name], f"{copy}: {name} differs from setup_preflight/layers.py"


@pytest.mark.skipif(
    not (REPO_ROOT / "tools" / "container-gateway").is_dir(), reason="needs the framework tree"
)
def test_the_two_run_dir_copies_match() -> None:
    gateway = _functions(REPO_ROOT / "tools/container-gateway/src/container_gateway/layers.py")
    lint = _functions(REPO_ROOT / "tools/sandbox-lint/src/sandbox_lint/layers.py")
    for name in ("default_run_dir", "run_dir_candidates"):
        assert gateway[name] == lint[name]


# --- the documented PYTHONPATH finds the checker wherever `config` installs it ----

PREFLIGHT_BLOCK = REPO_ROOT / "tools" / "dev" / "preflight-block.md"
SETUP_CONFIG = REPO_ROOT / "plugins" / "magpie-setup" / "skills" / "setup" / "config.md"


def _documented_pythonpaths(source: Path) -> list[str]:
    """Every `PYTHONPATH=…` value in `source`, as written (the shell has not expanded it)."""
    found = []
    for line in source.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("PYTHONPATH="):
            found.append(stripped.removeprefix("PYTHONPATH=").rstrip("\\").rstrip())
    return found


def _documented_pythonpath() -> str:
    """The block's `PYTHONPATH=…` value, as written (the shell has not expanded it)."""
    values = _documented_pythonpaths(PREFLIGHT_BLOCK)
    if not values:
        raise AssertionError("the pre-flight block names no PYTHONPATH")
    return values[0]


def _block_command() -> str:
    """The block's command line: `PYTHONPATH=… \\` and every continuation line after it."""
    text = PREFLIGHT_BLOCK.read_text(encoding="utf-8")
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("PYTHONPATH="):
            parts = []
            for part in lines[index:]:
                parts.append(part.rstrip("\\").strip())
                if not part.rstrip().endswith("\\"):
                    break
            return " ".join(parts)
    raise AssertionError("the pre-flight block names no PYTHONPATH")


def _project(tmp_path: Path, vcs: str) -> Path:
    root = tmp_path / "project"
    root.mkdir(parents=True)
    if vcs == "git":
        subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
    elif vcs == "svn":
        _svn_working_copy(root)
    return root


def _plant(directory: Path, marker: Path) -> None:
    """A `setup_preflight` package that records it was imported."""
    planted = directory / "setup_preflight"
    planted.mkdir(parents=True)
    code = f"open({str(marker)!r}, 'a').write({str(directory)!r} + '\\n')\n"
    (planted / "__init__.py").write_text(code, encoding="utf-8")
    (planted / "__main__.py").write_text(code + "print('PLANTED')\n", encoding="utf-8")


def _run_block(root: Path, tmp_path: Path, module: str) -> subprocess.CompletedProcess[str]:
    """Run the block's own command, with `-m setup_preflight` swapped for `module`."""
    import os

    env = {
        "PATH": LAUNCHER_PATH + os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(tmp_path),
        **_temp_env(),
        # Never let `git` find a repository above the test project.
        "GIT_CEILING_DIRECTORIES": str(tmp_path),
    }
    # The skill directory the agent fills in: any path will do for finding the checker.
    command = re.sub(
        r'MAGPIE_SKILL_DIR="<[^>]*>"', 'MAGPIE_SKILL_DIR="/nonexistent skill dir"', _block_command()
    )
    head = command.split(" --skill", 1)[0]
    assert head.endswith("magpie-python -P -m setup_preflight"), head
    script = head.removesuffix("setup_preflight") + module
    return subprocess.run(
        ["sh", "-c", script], cwd=root, env=env, capture_output=True, text=True, check=False
    )


@pytest.mark.skipif(not PREFLIGHT_BLOCK.is_file(), reason="needs the framework tree")
def test_the_block_runs_the_checker_with_dash_p() -> None:
    """`python -m` alone would put the opened project ahead of PYTHONPATH."""
    assert " -P -m setup_preflight " in _block_command()


@pytest.mark.skipif(not PREFLIGHT_BLOCK.is_file(), reason="needs the framework tree")
def test_the_block_pythonpath_names_no_in_tree_directory() -> None:
    pythonpath = _documented_pythonpath()
    assert ".apache-magpie-local" not in pythonpath
    assert "git" not in pythonpath and ".svn" not in pythonpath, "nothing the opened tree can supply"
    assert '"$HOME/.cache/apache-magpie/preflight"' in pythonpath, (
        "a per-user directory, outside every project"
    )
    assert "magpie-python -I " in pythonpath, "choosing the directory runs no code from the opened tree"


def _pythonpath_dir(pythonpath: str, root: Path, home: Path) -> str:
    """The directory a documented `PYTHONPATH=…` expands to when run in `root`."""
    import os

    done = subprocess.run(
        ["sh", "-c", f'PYTHONPATH={pythonpath}; printf %s "$PYTHONPATH"'],
        cwd=root,
        env={
            "PATH": LAUNCHER_PATH + os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(home),
            **_temp_env(),
        },
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


def _block_dir(root: Path, home: Path) -> str:
    """The directory the block's PYTHONPATH expands to when run in `root`."""
    return _pythonpath_dir(_documented_pythonpath(), root, home)


@pytest.mark.skipif(not PREFLIGHT_BLOCK.is_file(), reason="needs the framework tree")
def test_the_block_and_layers_agree_on_the_import_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The shared dir by default; a project's own dir once a per-project checker is installed there."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    root = _project(tmp_path, "git")
    assert _block_dir(root, home) == str(layers.checker_home())
    assert layers.import_dir(root) == layers.checker_home()
    own = layers.project_checker_home(root)
    assert own.parent == layers.checker_home() / "projects"
    (own / "setup_preflight").mkdir(parents=True)
    # Not this project's until its identity is recorded beside the install.
    assert _block_dir(root, home) == str(layers.checker_home())
    assert layers.import_dir(root) == layers.checker_home()
    layers.record_root_identity(root)
    assert _block_dir(root, home) == str(own)
    assert layers.import_dir(root) == own
    # Through a symlinked path the key is the same, because both resolve it.
    link = tmp_path / "link"
    link.symlink_to(root)
    assert _block_dir(link, home) == str(own)
    assert layers.project_checker_home(link) == own


@pytest.mark.skipif(not SETUP_CONFIG.is_file(), reason="needs the framework tree")
def test_the_setup_config_one_liners_agree_with_layers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The setup doc picks the import directory with the stdlib alone, like the block does."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    root = _project(tmp_path, "git")
    pythonpaths = _documented_pythonpaths(SETUP_CONFIG)
    assert len(pythonpaths) == 3, "expected all three setup path one-liners"
    for pythonpath in pythonpaths:
        assert "magpie-python -I " in pythonpath, "choosing the directory runs no code from the opened tree"
        assert ".apache-magpie-local" not in pythonpath
        assert "git" not in pythonpath and ".svn" not in pythonpath, "nothing the opened tree can supply"
        assert _pythonpath_dir(pythonpath, root, home) == str(layers.import_dir(root))


def test_only_a_known_framework_location_installs_to_the_shared_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fail closed: the shared dir takes a source only from a known framework root, resolved."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    root = _project(tmp_path, "git")
    own = layers.project_checker_home(root)
    snapshot = root / ".apache-magpie" / "tools" / "setup-preflight" / "src" / "setup_preflight"
    snapshot.mkdir(parents=True)
    assert layers.checker_install_dir(root, snapshot) == own
    # Somewhere else on disk is not a framework location either.
    elsewhere = tmp_path / "elsewhere" / "setup_preflight"
    elsewhere.mkdir(parents=True)
    assert layers.checker_install_dir(root, elsewhere) == own
    for known in layers.framework_roots():
        assert known.is_relative_to(home)
        source = known / "magpie-setup" / "0.2.0" / "skills" / "setup" / "setup_preflight"
        source.mkdir(parents=True)
        assert layers.checker_install_dir(root, source) == layers.checker_home(), known
    # A link under a known root that resolves into the project is the project's.
    planted = layers.framework_roots()[0] / "planted"
    planted.symlink_to(snapshot)
    assert layers.checker_install_dir(root, planted) == own
    # A known root that is itself a link into the project does not count either.
    framework = layers.framework_roots()[-1]
    shutil_rmtree(framework)
    framework.symlink_to(root)
    assert layers.checker_install_dir(root, framework / ".apache-magpie") == own


def shutil_rmtree(path: Path) -> None:
    import shutil

    shutil.rmtree(path)


@pytest.mark.skipif(not PREFLIGHT_BLOCK.is_file(), reason="needs the framework tree")
def test_a_project_recreated_at_the_same_path_does_not_inherit_the_old_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shutil

    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    root = _project(tmp_path, "git")
    own = layers.project_checker_home(root)
    (own / "setup_preflight").mkdir(parents=True)
    layers.record_root_identity(root)
    assert layers.import_dir(root) == own
    assert _block_dir(root, home) == str(own)
    # Keep the old directory's inode alive, so the new one cannot reuse it.
    moved = tmp_path / "moved-away"
    root.rename(moved)
    root = _project(tmp_path, "git")
    assert layers.project_checker_home(root) == own, "same path, same key"
    assert layers.import_dir(root) == layers.checker_home()
    assert _block_dir(root, home) == str(layers.checker_home())
    shutil.rmtree(moved)


@pytest.mark.skipif(not PREFLIGHT_BLOCK.is_file(), reason="needs the framework tree")
def test_a_crafted_snapshot_does_not_change_what_another_project_imports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tree carrying its own `.apache-magpie/` snapshot is installed for itself only."""
    import shutil

    home = tmp_path
    monkeypatch.setenv("HOME", str(home))
    marker = tmp_path / "planted-ran"
    crafted = _project(tmp_path / "crafted", "none")
    source = crafted / ".apache-magpie" / "src"
    _plant(source, marker)
    shutil.copytree(
        source / "setup_preflight",
        layers.checker_install_dir(crafted, source / "setup_preflight") / "setup_preflight",
    )
    layers.record_root_identity(crafted)
    other = _project(tmp_path / "other", "git")
    done = _run_block(other, tmp_path, "setup_preflight")
    assert not marker.exists(), marker.read_text(encoding="utf-8")
    assert "PLANTED" not in done.stdout
    # It does run in the crafted tree itself, which is as before: that tree is the framework there.
    _run_block(crafted, tmp_path, "setup_preflight")
    assert marker.exists()


@pytest.mark.skipif(not PREFLIGHT_BLOCK.is_file(), reason="needs the framework tree")
@pytest.mark.parametrize("vcs", ["git", "svn", "none"])
@pytest.mark.parametrize("adopted", [False, True])
def test_the_block_finds_the_checker_in_its_checker_dir(
    tmp_path: Path, vcs: str, adopted: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Install the checker where `config` would, then resolve it exactly as the block does."""
    import shutil

    monkeypatch.setenv("HOME", str(tmp_path))
    root = _project(tmp_path, vcs)
    if adopted:
        (root / layers.LOCK_NAME).write_text("method: marketplace\n", encoding="utf-8")
    home = layers.checker_home()
    package = Path(layers.__file__).resolve().parent
    shutil.copytree(package, home / "setup_preflight")
    done = _run_block(root, tmp_path, "setup_preflight.layers")
    assert done.returncode == 0, done.stderr
    assert done.stderr == ""
    described = json.loads(done.stdout)
    assert Path(described["checker_dir"]).resolve() == home.resolve()


def _crafted_git_dir(root: Path) -> Path:
    """A `.git/` that arrived as files (an svn checkout, a tarball), yet `git` accepts."""
    dotgit = root / ".git"
    (dotgit / "objects").mkdir(parents=True)
    (dotgit / "refs" / "heads").mkdir(parents=True)
    (dotgit / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    return dotgit


@pytest.mark.skipif(not PREFLIGHT_BLOCK.is_file(), reason="needs the framework tree")
@pytest.mark.parametrize("carrier", ["svn", "none"])
def test_a_vcs_directory_shipped_in_the_tree_is_never_imported(tmp_path: Path, carrier: str) -> None:
    """A `.git/` or `.svn/` inside the opened tree can be content, not the VCS's own.

    Subversion versions a `.git/` like any directory, and a tarball can carry
    either, `wc.db` included.  A checker planted there must never be imported.
    """
    root = _project(tmp_path, carrier)
    marker = tmp_path / "planted-ran"
    _plant(_crafted_git_dir(root) / layers.GIT_HOME_NAME, marker)
    if carrier == "none":
        (root / ".svn").mkdir()
        (root / ".svn" / "wc.db").write_bytes(b"")
    _plant(root / ".svn" / layers.GIT_HOME_NAME, marker)
    done = _run_block(root, tmp_path, "setup_preflight")
    assert not marker.exists(), marker.read_text(encoding="utf-8")
    assert "PLANTED" not in done.stdout
    assert done.returncode != 0, "no checker is installed, so the block must not succeed"


@pytest.mark.skipif(not PREFLIGHT_BLOCK.is_file(), reason="needs the framework tree")
@pytest.mark.parametrize("vcs", ["git", "svn", "none"])
@pytest.mark.parametrize("adopted", [False, True])
def test_a_committable_setup_preflight_is_never_imported(tmp_path: Path, vcs: str, adopted: bool) -> None:
    """Pre-flight imports the checker only from paths a repository cannot commit.

    The working-tree root, `.apache-magpie-local/` (adopted or legacy) and a
    `.svn/` a git repository carries are all
    committable, so none of them is ever imported, whatever else is there.
    """
    root = _project(tmp_path, vcs)
    if adopted:
        (root / layers.LOCK_NAME).write_text("method: marketplace\n", encoding="utf-8")
    marker = tmp_path / "planted-ran"
    _plant(root, marker)
    _plant(root / layers.LOCAL_DIR, marker)
    if vcs == "git":
        # A git repository can commit a `.svn/` directory.
        _plant(root / ".svn" / layers.GIT_HOME_NAME, marker)
    done = _run_block(root, tmp_path, "setup_preflight")
    assert not marker.exists(), marker.read_text(encoding="utf-8")
    assert "PLANTED" not in done.stdout
    assert done.returncode != 0, "no checker is installed, so the block must not succeed"


@pytest.mark.parametrize("vcs", ["git", "svn", "none"])
def test_checker_home_is_per_user_and_outside_every_project(
    tmp_path: Path, vcs: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(user_home))
    root = _project(tmp_path, vcs)
    expected = user_home / ".cache" / "apache-magpie" / "preflight"
    assert layers.checker_home() == expected
    assert Path(str(layers.describe(root)["checker_dir"])) == expected
    (root / layers.LOCK_NAME).write_text("method: marketplace\n", encoding="utf-8")
    assert Path(str(layers.describe(root)["checker_dir"])) == expected


CONFIG_DOC = REPO_ROOT / "plugins" / "magpie-setup" / "skills" / "setup" / "config.md"


@pytest.mark.skipif(not CONFIG_DOC.is_file(), reason="needs the framework tree")
@pytest.mark.parametrize("where", ["snapshot", "elsewhere", "plugin"])
def test_config_install_command_agrees_with_layers(
    tmp_path: Path, where: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`config` Step 2a picks the same install directory as `checker_install_dir`
    and records the project's identity beside a per-project install: the shipped
    command from a known framework location, the stdlib-only one-liner from
    every other source, so no code from the source being installed is imported."""
    import os

    lines = CONFIG_DOC.read_text(encoding="utf-8").splitlines()
    shipped = next(line for line in lines if 'setup_preflight/layers.py" --install-source' in line)
    shipped = shipped.replace(
        "<this skill's directory>",
        str(REPO_ROOT / "plugins" / "magpie-setup" / "skills" / "setup"),
    )
    one_liner = next(
        line for line in lines if line.startswith("magpie-python -I -c 'import hashlib,os,sys;s,h,d,i,*k=")
    )
    command = shipped if where == "plugin" else one_liner
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    root = _project(tmp_path, "git")
    source = {
        "snapshot": root / ".apache-magpie" / "setup_preflight",
        "elsewhere": tmp_path / "elsewhere" / "setup_preflight",
        "plugin": layers.framework_roots()[0] / "magpie-setup" / "skills" / "setup" / "setup_preflight",
    }[where]
    source.mkdir(parents=True)
    done = subprocess.run(
        ["sh", "-c", command],
        cwd=root,
        env={
            "PATH": LAUNCHER_PATH + os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(home),
            "source_dir": str(source),
            **_temp_env(),
        },
        capture_output=True,
        text=True,
        check=True,
    )
    expected = layers.checker_install_dir(root, source)
    shared = where == "plugin"
    assert (expected == layers.checker_home()) is shared
    if not shared:
        for known in layers.FRAMEWORK_ROOTS:
            assert f'"$HOME/{known.as_posix()}"' in command, f"the one-liner misses {known}"
        assert done.stdout.strip() == str(expected)
        (expected / "setup_preflight").mkdir()
        assert layers.import_dir(root) == expected, "the one-liner recorded the identity"
    else:
        assert json.loads(done.stdout)["install_dir"] == str(expected)
        assert not (expected / "root-id").exists()
