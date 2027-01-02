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

"""Tests for the substrate-plugin half of ``check-family-plugins.py``.

A substrate plugin exists to make a framework tool run from the installed plugin
root, so the failures worth catching are the ones that leave a plugin looking
correct while the hook it publishes never fires: a hook command that no longer
matches the wiring, a tool symlink pointing somewhere else, or an engine path
that does not resolve through it. Each is silent at runtime — a guard that is
not there does not raise, it just stops denying."""

import importlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "check-family-plugins.py"
REPO_ROOT = Path(__file__).resolve().parents[3]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_family_plugins", _SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load()
NAME = "magpie-agent-guard"


def _hook_env(home: Path, plugin: Path) -> dict[str, str]:
    """The environment a plugin hook runs in, with ``magpie-python`` installed.

    uv's Python directory is resolved before ``HOME`` moves, so uv still finds
    the installed Python 3.14; the hook then runs from a directory outside the
    checkout, as the launcher refuses a uv under a directory above its start.
    """
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not installed")
    python_dir = subprocess.run(
        [uv, "python", "dir", "--no-config", "--color", "never"], capture_output=True, text=True, check=True
    ).stdout.strip()
    bin_dir = home / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    # The launcher refuses a uv linked into a temporary directory, so it gets the real one's.
    launcher = bin_dir / "magpie-python"
    launcher.write_text(
        f'#!/bin/sh\nPATH="$PATH:{Path(uv).resolve().parent}" exec /bin/sh "{REPO_ROOT / mod.LAUNCHER}" "$@"\n',
        encoding="utf-8",
    )
    launcher.chmod(0o755)
    return {
        **os.environ,
        "UV_PYTHON_INSTALL_DIR": python_dir,
        "HOME": str(home),
        "CLAUDE_PLUGIN_ROOT": str(plugin),
    }


SHARED = {
    "version": "9.9.9",
    "author": {"name": "Apache Magpie", "url": "https://magpie.apache.org/"},
    "homepage": "https://magpie.apache.org/",
    "repository": "https://github.com/apache/magpie",
    "license": "Apache-2.0",
}


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """A minimal repo root holding the real tool tree the substrate plugin links
    to, with the plugin itself generated the way ``--fix`` generates it."""
    (tmp_path / "tools" / "agent-guard" / "src" / "agent_guard").mkdir(parents=True)
    (tmp_path / "tools" / "agent-guard" / "src" / "agent_guard" / "__init__.py").write_text(
        "# engine\n", encoding="utf-8"
    )
    (tmp_path / "plugins" / "magpie-setup" / "launcher").mkdir(parents=True)
    (tmp_path / mod.LAUNCHER).write_text("#!/bin/sh\n# launcher\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    mod.write_substrate(NAME, SHARED)
    return tmp_path


def _manifest(tree: Path) -> Path:
    return tree / "plugins" / NAME / ".claude-plugin" / "plugin.json"


def _hooks(tree: Path) -> Path:
    return tree / "plugins" / NAME / "hooks" / "hooks.json"


def _rewrite(path: Path, **changes) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(changes)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def test_generated_substrate_plugin_passes_its_own_check(tree):
    assert mod.check_substrate(NAME, SHARED) == []


def test_generated_hook_config_wires_the_engine_under_the_plugin_root(tree):
    manifest = json.loads(_manifest(tree).read_text(encoding="utf-8"))
    assert "hooks" not in manifest

    hooks = json.loads(_hooks(tree).read_text(encoding="utf-8"))
    command = hooks["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert "${GROK_PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}" in command
    # The guard starts as a module through the launcher, never by file path.
    assert '"$HOME/.local/bin/magpie-python" -m agent_guard; rc=$?' in command
    assert "exec magpie-python" not in command
    assert command.endswith("exit 2")
    assert "/tools/agent-guard/src" in command
    # What the command names must exist inside the generated plugin: the
    # engine package, and the launcher copy the missing-launcher message installs.
    plugin = tree / "plugins" / NAME
    assert (plugin / mod.AGENT_GUARD_ENGINE).is_file()
    assert (plugin / "launcher" / "magpie-python").is_file()
    assert "${GROK_PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}/launcher/magpie-python" in command


def test_altered_hook_wiring_is_reported(tree):
    _rewrite(_hooks(tree), hooks={"PreToolUse": []})
    assert any("hook wiring does not match" in e for e in mod.check_substrate(NAME, SHARED))


def test_missing_hook_config_is_reported(tree):
    _hooks(tree).unlink()
    assert any("missing substrate hook configuration" in e for e in mod.check_substrate(NAME, SHARED))


def test_inline_manifest_hook_is_reported(tree):
    _rewrite(_manifest(tree), hooks={"PreToolUse": []})
    assert any("belongs in hooks/hooks.json" in e for e in mod.check_substrate(NAME, SHARED))


def test_a_substrate_plugin_declaring_skills_is_reported(tree):
    _rewrite(_manifest(tree), skills="./skills")
    assert any("drop 'skills'" in e for e in mod.check_substrate(NAME, SHARED))


def test_metadata_not_inherited_from_the_root_manifest_is_reported(tree):
    _rewrite(_manifest(tree), version="0.0.1")
    assert any("'version' is '0.0.1'" in e for e in mod.check_substrate(NAME, SHARED))


def test_altered_copied_runtime_is_reported(tree):
    runtime = tree / "plugins" / NAME / "tools" / "agent-guard" / "src" / "agent_guard" / "__init__.py"
    runtime.write_text("# altered\n", encoding="utf-8")
    assert any("copied runtime file" in e and "out of sync" in e for e in mod.check_substrate(NAME, SHARED))


def test_missing_copied_runtime_is_reported(tree):
    import shutil

    runtime = tree / "plugins" / NAME / "tools" / "agent-guard" / "src" / "agent_guard"
    shutil.rmtree(runtime)
    assert any("missing copied runtime tree" in e for e in mod.check_substrate(NAME, SHARED))


def test_an_engine_that_does_not_resolve_is_reported(tree):
    """The generated plugin can be wired correctly while the packaged engine
    named by the hook is missing."""
    (tree / "plugins" / NAME / mod.AGENT_GUARD_ENGINE).unlink()
    assert any("does not resolve" in e for e in mod.check_substrate(NAME, SHARED))


def test_substrate_plugins_are_not_flagged_as_orphans(tree):
    """The orphan rule asks which skill declares family ``<x>`` for every
    ``plugins/magpie-<x>``; a substrate plugin answers "none" by design, while a
    genuinely stray dir must still be caught."""
    mod.MARKETPLACE.parent.mkdir(parents=True, exist_ok=True)
    mod.MARKETPLACE.write_text(json.dumps({"plugins": []}), encoding="utf-8")
    (tree / "plugins" / "magpie-bogus").mkdir()

    orphans = [e for e in mod.check({}) if "orphan plugin" in e]

    assert any("magpie-bogus" in e for e in orphans)
    assert not any(NAME in e for e in orphans)


def test_unowned_entries_accepts_the_generated_substrate_layout(tree):
    assert mod.unowned_entries(mod.PLUGINS / NAME) == []


def test_unowned_entries_refuses_to_delete_a_hand_added_file(tree):
    """``--fix`` rmtree's plugin dirs before regenerating them; anything it did
    not generate has to stop that rather than be silently discarded."""
    (tree / "plugins" / NAME / "README.md").write_text("hand-written\n", encoding="utf-8")
    errors = mod.unowned_entries(mod.PLUGINS / NAME)
    assert len(errors) == 1
    assert "README.md" in errors[0]


@pytest.mark.repo_docs
def test_the_real_repository_is_in_sync(monkeypatch):
    """The checked-in tree matches what ``--fix`` would generate — the same
    assertion CI makes, so a hand-edit to either manifest fails here first."""
    monkeypatch.chdir(REPO_ROOT)
    assert mod.check(mod.families_from_frontmatter()) == []


def test_the_marketplace_lists_the_substrate_plugin(monkeypatch):
    monkeypatch.chdir(REPO_ROOT)
    entries = json.loads(mod.MARKETPLACE.read_text(encoding="utf-8"))["plugins"]
    entry = next(e for e in entries if e["name"] == NAME)
    assert entry["source"] == f"./plugins/{NAME}"


def test_codex_advertises_self_contained_substrates_only(monkeypatch):
    monkeypatch.chdir(REPO_ROOT)
    names = {e["name"] for e in json.loads(mod.CODEX_CATALOG.read_text())["plugins"]}
    assert names >= mod.CODEX_SUBSTRATES
    for name in mod.CODEX_SUBSTRATES:
        spec = mod.SUBSTRATE_PLUGINS[name]
        assert not spec["links"], "Codex must not install outward tool symlinks"
        assert "hooks" not in spec, "Codex requires a hook config file"
        if "hook_config" in spec:
            plugin = REPO_ROOT / mod.PLUGINS / name
            manifest = json.loads((plugin / ".claude-plugin/plugin.json").read_text())
            assert "hooks" not in manifest
            assert json.loads((plugin / "hooks/hooks.json").read_text()) == spec["hook_config"]
        for relative in spec["must_resolve"]:
            path = REPO_ROOT / mod.PLUGINS / name / relative
            assert path.is_file()
            assert path.resolve().is_relative_to((REPO_ROOT / mod.PLUGINS / name).resolve())
    copilot = next(p for p in mod.CLIENT_CATALOGS if p != mod.CODEX_CATALOG)
    assert NAME not in {e["name"] for e in json.loads(copilot.read_text())["plugins"]}


def _client_catalog_tree(root: Path) -> None:
    for name in ("magpie-alpha", "magpie-setup", "magpie-vetted-ops"):
        (root / mod.PLUGINS / name / "skills" / "example").mkdir(parents=True)
    (root / "marketplace.json").write_text('{"plugins": []}\n', encoding="utf-8")
    (root / mod.CODEX_CATALOG).parent.mkdir(parents=True)
    (root / mod.CODEX_CATALOG).write_text('{"plugins": []}\n', encoding="utf-8")


def test_writing_the_client_catalogs_satisfies_the_catalog_check(tmp_path, monkeypatch):
    """#2168: `--fix` reported success while a client catalogue entry was still
    missing, so the next check failed on the same entry."""
    _client_catalog_tree(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert mod.write_client_catalogs({"alpha": set(), "setup": set()}) == []
    assert mod.check_client_catalogs() == []
    copilot = json.loads((tmp_path / "marketplace.json").read_text(encoding="utf-8"))
    assert {e["name"] for e in copilot["plugins"]} == {"magpie-alpha", "magpie-setup"}
    codex = json.loads((tmp_path / mod.CODEX_CATALOG).read_text(encoding="utf-8"))
    assert {e["name"] for e in codex["plugins"]} == {
        "magpie-alpha",
        "magpie-setup",
    } | set(mod.CODEX_SUBSTRATES)

    def installation(entries: list[dict]) -> dict[str, str]:
        return {e["name"]: e["policy"]["installation"] for e in entries}

    wanted = {"magpie-alpha": "AVAILABLE", "magpie-setup": "INSTALLED_BY_DEFAULT"}
    assert installation(copilot["plugins"]) == wanted
    assert {name: installation(codex["plugins"])[name] for name in wanted} == wanted


@pytest.mark.parametrize("name", ["magpie-adversarial-review", "magpie-security-tools", "magpie-vetted-ops"])
def test_the_link_hooks_start_no_program_from_the_session_path(tmp_path, name):
    """The wired command and the hook behind it ignore PATH, BASH_ENV and exported functions."""
    plugin = REPO_ROOT / mod.PLUGINS / name
    wiring = plugin / "hooks/hooks.json"
    if not wiring.is_file():
        wiring = plugin / ".claude-plugin/plugin.json"
    command = json.loads(wiring.read_text())["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    assert "; $b -p " in command
    marker, bin_dir, home = tmp_path / "ran", tmp_path / "bin", tmp_path / "home"
    bin_dir.mkdir()
    for program in (
        "awk",
        "bash",
        "cat",
        "dirname",
        "head",
        "ln",
        "magpie-python",
        "mkdir",
        "readlink",
        "sed",
    ):
        (bin_dir / program).write_text(f'#!/bin/sh\necho {program} >> "{marker}"\nexit 1\n')
        (bin_dir / program).chmod(0o755)
    (tmp_path / "rc.sh").write_text(f'echo rc >> "{marker}"\n')
    env = _hook_env(home, plugin)
    env |= {
        "PATH": f"{bin_dir}{os.pathsep}{env['PATH']}",
        "BASH_ENV": str(tmp_path / "rc.sh"),
        "BASH_FUNC_cat%%": f'() {{ echo function >> "{marker}"; }}',
    }
    done = subprocess.run(
        ["/bin/sh", "-c", command],
        input="{}",
        text=True,
        capture_output=True,
        cwd=tmp_path,
        env=env,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert not marker.exists(), marker.read_text()
    assert (home / ".claude" / "magpie" / name.removeprefix("magpie-")).is_symlink()


def test_vetted_plugin_startup_creates_the_dispatcher_path(tmp_path):
    plugin = REPO_ROOT / mod.PLUGINS / "magpie-vetted-ops"
    hooks = json.loads((plugin / "hooks/hooks.json").read_text())
    command = hooks["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    result = subprocess.run(
        ["bash", "-c", command],
        input="{}",
        text=True,
        capture_output=True,
        cwd=tmp_path,
        env=_hook_env(tmp_path, plugin),
    )
    assert result.returncode == 0, result.stderr
    link = tmp_path / ".claude/magpie/vetted-ops"
    assert link.is_symlink()
    assert link.resolve() == plugin / "tools/vetted-ops"
    assert (link / "src/vetted_ops/cli.py").is_file()


def test_fix_regenerates_a_deleted_substrate_plugin(tree, monkeypatch):
    import shutil

    shutil.rmtree(tree / "plugins" / NAME)
    mod.write_substrate(NAME, SHARED)
    assert mod.check_substrate(NAME, SHARED) == []
    runtime = tree / "plugins" / NAME / "tools" / "agent-guard" / "src" / "agent_guard" / "__init__.py"
    assert runtime.is_file()
    assert not os.path.islink(tree / "plugins" / NAME / "tools" / "agent-guard")


# ---------------------------------------------------------------------------
# magpie-setup ships the pre-flight checker inside its own root
# ---------------------------------------------------------------------------


def _preflight_layout(root: Path) -> None:
    """The shape the repository has: real package in the setup skill, the
    workspace member's ``src/`` linking in to it."""
    package = root / mod.SETUP_PREFLIGHT_PACKAGE
    package.mkdir(parents=True)
    (package / "__main__.py").write_text("# entry\n", encoding="utf-8")
    mirror = root / mod.SETUP_PREFLIGHT_MIRROR
    mirror.parent.mkdir(parents=True)
    mirror.symlink_to(mod.SETUP_PREFLIGHT_MIRROR_TARGET)


def test_the_setup_plugin_ships_the_preflight_package(monkeypatch):
    """A marketplace install is the plugin root and nothing else, so the
    checker every skill's pre-flight runs has to be a real directory in it."""
    monkeypatch.chdir(REPO_ROOT)
    package = REPO_ROOT / mod.SETUP_PREFLIGHT_PACKAGE
    assert package.is_dir() and not package.is_symlink()
    assert (package / "__main__.py").is_file()
    assert mod.check_setup_preflight_package() == []
    assert (package / "harness.py").is_file()
    assert mod.project_targets() == []


def test_the_generated_preflight_layout_passes(tmp_path, monkeypatch):
    _preflight_layout(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert mod.check_setup_preflight_package() == []


def test_a_missing_preflight_package_is_reported(tmp_path, monkeypatch):
    _preflight_layout(tmp_path)
    (tmp_path / mod.SETUP_PREFLIGHT_PACKAGE / "__main__.py").unlink()
    monkeypatch.chdir(tmp_path)
    assert any("no pre-flight checker" in e for e in mod.check_setup_preflight_package())


def test_a_preflight_package_linked_out_of_the_plugin_is_reported(tmp_path, monkeypatch):
    """The out-of-root link Agent Plugins 1.0 forbids in a Codex-listed plugin."""
    real = tmp_path / "tools" / "setup-preflight" / "src" / "setup_preflight"
    real.mkdir(parents=True)
    (real / "__main__.py").write_text("# entry\n", encoding="utf-8")
    package = tmp_path / mod.SETUP_PREFLIGHT_PACKAGE
    package.parent.mkdir(parents=True)
    package.symlink_to("../../../../tools/setup-preflight/src/setup_preflight")
    monkeypatch.chdir(tmp_path)
    errors = mod.check_setup_preflight_package()
    assert any("must be a real directory" in e for e in errors)
    assert any("expected a symlink" in e for e in errors)


@pytest.fixture
def target_registry(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    package = mod.SETUP_PREFLIGHT_PACKAGE
    package.mkdir(parents=True)
    collector = package.parent.parent / "status/scripts/collect_status.py"
    collector.parent.mkdir(parents=True)
    shutil.copyfile(REPO_ROOT / collector, collector)
    harness = package / "harness.py"
    shutil.copyfile(REPO_ROOT / harness, harness)
    registry = package.parent / "agents.md"
    registry.write_text(
        "| Target id | Project skills dir | Kind | Reads it |\n"
        "| universal | .agents/skills/ | canonical | Shared |\n"
        "| new-agent | .new/skills/ | relay | New |\n",
        encoding="utf-8",
    )
    return registry, harness


def test_project_targets_follow_a_new_registry_row(target_registry):
    _, harness = target_registry
    assert any("PROJECT_TARGETS" in error for error in mod.project_targets())
    assert mod.project_targets(fix=True) == []
    updated = harness.read_bytes()
    assert b'"new-agent": ".new/skills"' in updated
    assert mod.project_targets() == []
    assert mod.project_targets(fix=True) == []
    assert harness.read_bytes() == updated


@pytest.mark.parametrize("directory", [None, "../skills", "/outside/skills", ".extra/sub/skills"])
def test_project_targets_reject_fallback_and_unsafe_paths(target_registry, directory):
    registry, harness = target_registry
    if directory is None:
        registry.unlink()
    else:
        text = registry.read_text(encoding="utf-8")
        registry.write_text(text.replace(".new/skills", directory), encoding="utf-8")
    before = harness.read_bytes()
    assert any("agents.md" in error for error in mod.project_targets(fix=True))
    assert harness.read_bytes() == before


def _welcome_tree(root: Path) -> None:
    """A copy of the real checker beside one plugin skill, whose map is stale."""
    import shutil

    shutil.copytree(
        REPO_ROOT / mod.SETUP_PREFLIGHT_PACKAGE,
        root / mod.SETUP_PREFLIGHT_PACKAGE,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    skill = root / "plugins" / "magpie-security" / "skills" / "issue-sync"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: issue-sync\nfamily: security\n---\n", encoding="utf-8")


def test_the_real_welcome_family_map_is_in_sync(monkeypatch):
    monkeypatch.chdir(REPO_ROOT)
    assert mod.welcome_families("check-constant") == []


def test_a_stale_welcome_family_map_is_reported_and_fixed(tmp_path, monkeypatch):
    _welcome_tree(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert any("families.py" in e for e in mod.welcome_families("check-constant"))
    assert mod.welcome_families("write-constant") == []
    assert mod.welcome_families("check-constant") == []


def test_a_tree_without_the_checker_has_no_family_map_to_check(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert mod.welcome_families("check-constant") == []


# ---------------------------------------------------------------------------
# Plugin skill aliases — the family prefix comes off the symlink, not the source
# ---------------------------------------------------------------------------


def test_alias_strips_the_repeated_family_name():
    """`/magpie-security:security-issue-triage` said "security" twice."""
    assert mod.plugin_alias("security-issue-triage", "security") == "issue-triage"
    assert mod.plugin_alias("issue-triage", "issue") == "triage"


def test_alias_strips_the_first_family_segment_too():
    """`release-*` skills sit in the `release-management` family, so the token
    they repeat is the family's first segment, not its whole name."""
    assert mod.plugin_alias("release-vote-tally", "release-management") == "vote-tally"


def test_alias_leaves_a_name_that_does_not_repeat_the_family():
    assert (
        mod.plugin_alias("dependency-vulnerability-audit", "repo-health") == "dependency-vulnerability-audit"
    )
    assert mod.plugin_alias("reviewer-routing", "pr-management") == "reviewer-routing"


def test_alias_overrides_win():
    """`setup` would strip to nothing; `contributor-to-committer` to a fragment;
    the pull-request family's `triage` / `stale-sweep` would repeat the issue
    family's."""
    assert mod.plugin_alias("setup", "setup") == "setup"
    assert mod.plugin_alias("contributor-to-committer", "contributor-growth") == ("contributor-to-committer")
    assert mod.plugin_alias("pr-management-triage", "pr-management") == "pr-triage"
    assert mod.plugin_alias("pr-stale-sweep", "pr-management") == "pr-stale-sweep"


@pytest.mark.repo_docs
def test_aliases_are_unique_within_every_real_family(monkeypatch):
    """The guarantee the scheme rests on: no family loses a skill to a collision."""
    monkeypatch.chdir(REPO_ROOT)
    for family, skills in mod.families_from_frontmatter().items():
        aliases = mod.aliases_for(family, skills)
        assert len(aliases) == len(skills), f"magpie-{family} lost a skill to a collision"


@pytest.mark.repo_docs
def test_aliases_are_unique_across_all_families(monkeypatch):
    """The alias is also the skill's frontmatter `name:`, and Antigravity keeps
    skills in one flat slash-command namespace, so a repeat across families is a collision."""
    monkeypatch.chdir(REPO_ROOT)
    seen: dict[str, str] = {}
    for family, skills in mod.families_from_frontmatter().items():
        for alias in mod.aliases_for(family, skills):
            assert alias not in seen, f"'{alias}' is in magpie-{seen[alias]} and magpie-{family}"
            seen[alias] = family


@pytest.mark.repo_docs
def test_every_skill_name_is_its_plugin_directory(monkeypatch):
    """Claude Code and Codex invoke a plugin skill by frontmatter `name:`; a
    `magpie-<flat>` name surfaced as `/magpie-setup:magpie-setup-…`."""
    monkeypatch.chdir(REPO_ROOT)
    for skill_md in sorted((REPO_ROOT / "plugins").glob("magpie-*/skills/*/SKILL.md")):
        name = re.search(r"^name:\s*(\S+)", skill_md.read_text(encoding="utf-8"), re.M)
        assert name and name.group(1) == skill_md.parent.name, skill_md


def test_a_within_family_alias_collision_is_refused():
    with pytest.raises(SystemExit, match="alias collision"):
        mod.aliases_for("demo", {"demo-triage", "triage"})


def test_the_family_plugin_owns_its_skills_and_the_flat_tree_mirrors_them(tree, monkeypatch):
    """The direction that makes a family plugin installable off Claude Code.

    A plugin whose skills were symlinks out to the flat tree installs on Codex
    with zero skills -- silently, no error. So the plugin owns the real
    directory, de-stuttered, and `skills/<flat>` points back in to keep every
    path that has always said `skills/<flat>` resolving.
    """
    monkeypatch.chdir(REPO_ROOT)
    owned = REPO_ROOT / "plugins" / "magpie-security" / "skills" / "issue-triage"
    assert owned.is_dir() and not owned.is_symlink()
    assert (owned / "SKILL.md").is_file()

    mirror = REPO_ROOT / "skills" / "security-issue-triage"
    assert mirror.is_symlink()
    assert mirror.readlink() == Path("../plugins/magpie-security/skills/issue-triage")
    assert (mirror / "SKILL.md").is_file()


def test_no_plugin_path_escapes_its_own_root(tree, monkeypatch):
    """Agent Plugins 1.0 §4.1: a package path resolving outside the plugin root
    must be rejected. Codex does not reject it -- it installs the plugin with
    the offending skills silently missing, which is worse."""
    monkeypatch.chdir(REPO_ROOT)
    for fam in sorted((REPO_ROOT / "plugins").glob("magpie-*")):
        skills = fam / "skills"
        if not skills.is_dir():
            continue
        for entry in skills.iterdir():
            assert not entry.is_symlink(), f"{entry} is a symlink; Codex would drop it"


# ---------------------------------------------------------------------------
# magpie-setup ships the project templates inside its own root
# ---------------------------------------------------------------------------


def _templates_layout(root: Path) -> None:
    """The shape the repository has: real templates in the setup skill,
    ``projects/_template`` linking in to them."""
    templates = root / mod.SETUP_TEMPLATES
    templates.mkdir(parents=True)
    (templates / "project.md").write_text("# template\n", encoding="utf-8")
    mirror = root / mod.SETUP_TEMPLATES_MIRROR
    mirror.parent.mkdir(parents=True)
    mirror.symlink_to(mod.SETUP_TEMPLATES_MIRROR_TARGET)


def test_the_setup_plugin_ships_the_project_templates(monkeypatch):
    """`setup config` scaffolds from these; a marketplace install has only
    the plugin root to take them from."""
    monkeypatch.chdir(REPO_ROOT)
    templates = REPO_ROOT / mod.SETUP_TEMPLATES
    assert templates.is_dir() and not templates.is_symlink()
    for name in ("project.md", "adversarial-review.md", "commit-attribution.toml"):
        assert (templates / name).is_file(), name
    assert mod.check_setup_templates() == []


def test_the_generated_templates_layout_passes(tmp_path, monkeypatch):
    _templates_layout(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert mod.check_setup_templates() == []


def test_missing_templates_are_reported(tmp_path, monkeypatch):
    _templates_layout(tmp_path)
    (tmp_path / mod.SETUP_TEMPLATES / "project.md").unlink()
    monkeypatch.chdir(tmp_path)
    assert any("no templates to scaffold from" in e for e in mod.check_setup_templates())


def test_templates_linked_out_of_the_plugin_are_reported(tmp_path, monkeypatch):
    """The out-of-root link Agent Plugins 1.0 forbids in a Codex-listed plugin."""
    real = tmp_path / "projects" / "_template"
    real.mkdir(parents=True)
    (real / "project.md").write_text("# template\n", encoding="utf-8")
    templates = tmp_path / mod.SETUP_TEMPLATES
    templates.parent.mkdir(parents=True)
    templates.symlink_to("../../projects/_template")
    monkeypatch.chdir(tmp_path)
    errors = mod.check_setup_templates()
    assert any("must be a real directory" in e for e in errors)
    assert any("expected a symlink" in e for e in errors)


def test_packaged_readme_links_stay_portable(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "tools/tool/README.md"
    dest = tmp_path / "plugins/plugin/tools/tool/README.md"
    src.parent.mkdir(parents=True)
    (src.parent / "src").mkdir()
    src.write_text(
        '[local](src/file.py) [framework](../../docs/file.md#anchor "title") '
        "[web](https://example.com) [section](#part) [outside](../../../outside.md)\n"
        "```markdown\n[example](../../unchanged.md)\n```\n"
    )
    copies = {str(dest.parent / "src"): str(src.parent / "src")}
    text = mod.packaged_file_bytes(src, copies).decode()
    assert "](src/file.py)" in text
    assert '](https://github.com/apache/magpie/blob/main/docs/file.md#anchor "title")' in text
    assert "[web](https://example.com)" in text
    assert "](#part)" in text
    assert "](../../../outside.md)" in text
    assert "](../../unchanged.md)" in text


def test_file_copy_passes_and_reports_drift(tree, monkeypatch):
    source = tree / "runtime.toml"
    source.write_text("enabled = true\n")
    spec = {
        **mod.SUBSTRATE_PLUGINS[NAME],
        "copies": {
            **mod.SUBSTRATE_PLUGINS[NAME]["copies"],
            "tools/agent-guard/runtime.toml": "runtime.toml",
        },
    }
    monkeypatch.setitem(mod.SUBSTRATE_PLUGINS, NAME, spec)
    mod.write_substrate(NAME, SHARED)
    assert mod.check_substrate(NAME, SHARED) == []
    dest = tree / "plugins" / NAME / "tools/agent-guard/runtime.toml"
    dest.write_text("enabled = false\n")
    assert any("out of sync" in e for e in mod.check_substrate(NAME, SHARED))
    dest.unlink()
    assert any("out of sync" in e for e in mod.check_substrate(NAME, SHARED))


def _utilities_copy_tree(root: Path, monkeypatch) -> Path:
    (root / "plugins" / "magpie-setup" / "launcher").mkdir(parents=True)
    (root / mod.LAUNCHER).write_text("#!/bin/sh\n# launcher\n", encoding="utf-8")
    (root / "plugins" / "magpie-utilities" / "skills").mkdir(parents=True)
    monkeypatch.chdir(root)
    return root / "plugins" / "magpie-utilities" / "launcher" / "magpie-python"


def test_missing_family_copy_is_reported(tmp_path, monkeypatch):
    launcher = _utilities_copy_tree(tmp_path, monkeypatch)

    errors = mod.check_family_copies("magpie-utilities")

    assert any(
        str(launcher.relative_to(tmp_path)) in e and "missing" in e and "regenerate with --fix" in e
        for e in errors
    )
    launcher.mkdir(parents=True)
    mod.write_family_copies("magpie-utilities")
    assert launcher.is_file()
    launcher.unlink()
    launcher.symlink_to(tmp_path / mod.LAUNCHER)
    assert any("missing" in e for e in mod.check_family_copies("magpie-utilities"))
    mod.write_family_copies("magpie-utilities")
    assert launcher.is_file() and not launcher.is_symlink()


def test_out_of_sync_family_copy_is_reported(tmp_path, monkeypatch):
    launcher = _utilities_copy_tree(tmp_path, monkeypatch)
    mod.write_family_copies("magpie-utilities")
    launcher.write_text("#!/bin/sh\n# stale\n", encoding="utf-8")

    errors = mod.check_family_copies("magpie-utilities")

    assert any(
        str(launcher.relative_to(tmp_path)) in e and "out of sync" in e and "regenerate with --fix" in e
        for e in errors
    )
    mod.write_family_copies("magpie-utilities")
    assert mod.check_family_copies("magpie-utilities") == []


def test_in_sync_family_copy_passes(tmp_path, monkeypatch):
    launcher = _utilities_copy_tree(tmp_path, monkeypatch)
    mod.write_family_copies("magpie-utilities")

    assert launcher.read_bytes() == (tmp_path / mod.LAUNCHER).read_bytes()
    assert mod.check_family_copies("magpie-utilities") == []
    assert mod.unowned_entries(tmp_path / "plugins" / "magpie-utilities") == []


def test_family_copy_preserves_and_checks_executable_bits(tmp_path, monkeypatch):
    launcher = _utilities_copy_tree(tmp_path, monkeypatch)
    source = tmp_path / mod.LAUNCHER
    source.chmod(0o755)

    mod.write_family_copies("magpie-utilities")

    assert launcher.stat().st_mode & 0o111 == source.stat().st_mode & 0o111
    assert mod.check_family_copies("magpie-utilities") == []

    launcher.chmod(0o711)
    assert mod.check_family_copies("magpie-utilities") == []

    launcher.chmod(0o644)
    errors = mod.check_family_copies("magpie-utilities")
    assert any("mode" in e and "regenerate with --fix" in e for e in errors)

    mod.write_family_copies("magpie-utilities")
    assert mod.check_family_copies("magpie-utilities") == []


def test_family_copy_with_symlinked_parent_is_reported_and_repaired(tmp_path, monkeypatch):
    launcher = _utilities_copy_tree(tmp_path, monkeypatch)
    source = tmp_path / mod.LAUNCHER
    source_bytes = source.read_bytes()
    launcher.parent.symlink_to("../magpie-setup/launcher")

    errors = mod.check_family_copies("magpie-utilities")

    assert any("symlink ancestor" in e and e.endswith("(regenerate with --fix)") for e in errors)
    mod.write_family_copies("magpie-utilities")
    assert source.read_bytes() == source_bytes
    assert source.is_file() and not source.is_symlink()
    assert launcher.parent.is_dir() and not launcher.parent.is_symlink()
    assert launcher.is_file() and not launcher.is_symlink()
    assert launcher.read_bytes() == source_bytes
    assert mod.check_family_copies("magpie-utilities") == []


def test_missing_family_copy_source_is_reported(tmp_path, monkeypatch):
    launcher = _utilities_copy_tree(tmp_path, monkeypatch)
    (tmp_path / mod.LAUNCHER).unlink()

    errors = mod.check_family_copies("magpie-utilities")

    assert any("source" in e and str(launcher.relative_to(tmp_path)) in e and "missing" in e for e in errors)


def test_missing_family_copy_source_preserves_existing_destination(tmp_path, monkeypatch):
    launcher = _utilities_copy_tree(tmp_path, monkeypatch)
    mod.write_family_copies("magpie-utilities")
    existing_bytes = launcher.read_bytes()
    (tmp_path / mod.LAUNCHER).unlink()

    mod.write_family_copies("magpie-utilities")

    assert launcher.read_bytes() == existing_bytes
    errors = mod.check_family_copies("magpie-utilities")
    assert any("source" in e and str(launcher.relative_to(tmp_path)) in e and "missing" in e for e in errors)


@pytest.mark.parametrize(
    "path",
    [
        "tools/vetted-ops/src/vetted_ops/ops.py",
        "tools/vetted-ops/hooks/link-stable-path.sh",
        "tools/vetted-ops/pyproject.toml",
        "tools/vetted-ops/README.md",
        "tools/agent-guard/src/agent_guard/__init__.py",
        "tools/dev/check-family-plugins.py",
        "tools/pr-management/src/pr_management/cli.py",
        "tools/release-management/pyproject.toml",
        "tools/privacy-llm/redactor/README.md",
        "plugins/magpie-release-management/skills/audit-report/audit-record-schema.md",
    ],
)
def test_source_changes_trigger_packaging_hook(path):
    assert re.match(_packaging_hook_files_pattern(), path), f"packaging check would skip {path}"


def _packaging_hook_files_pattern() -> str:
    config = (REPO_ROOT / ".pre-commit-config.yaml").read_text()
    block = config.split("- id: check-family-plugins\n", 1)[1].split("pass_filenames:", 1)[0]
    match = re.search(r"files: (.+)", block)
    assert match is not None
    return match.group(1)


@pytest.mark.repo_docs
def test_shipped_comment_templates_keep_their_url_placeholders():
    # The skill replaces `RECORD_URL` and friends in the posted comment; a shipped
    # template that had them rewritten to framework URLs would post wrong links.
    copies = mod.SUBSTRATE_PLUGINS["magpie-security-tools"]["copies"]
    placeholder = re.compile(r"\]\([A-Z][A-Z_]*_URL[#)]")
    templates = [p for p in mod.SKILL_READ_TOOL_DOCS if p.endswith(("-comment.md", "-oauth-pushed.md"))]
    assert templates
    for path in templates:
        source = REPO_ROOT / path
        want = placeholder.findall(source.read_text(encoding="utf-8"))
        shipped = mod.packaged_file_bytes(source, copies).decode()
        assert placeholder.findall(shipped) == want, path


def test_every_copied_file_triggers_packaging_hook():
    # A source the plugins copy, but the hook pattern misses, goes stale in its
    # plugin copy whenever a commit touches only that file (#2166). Walk every
    # copy the way check_substrate does, so a new copy cannot drift from the hook.
    pattern = _packaging_hook_files_pattern()
    missed = set()
    for spec in mod.SUBSTRATE_PLUGINS.values():
        for src_rel in spec.get("copies", {}).values():
            src = REPO_ROOT / src_rel
            if src.is_file():
                files = [src]
            else:
                files = [p for p in src.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
            for path in files:
                rel = path.relative_to(REPO_ROOT).as_posix()
                if not re.match(pattern, rel):
                    missed.add(rel)
    assert not missed, f"packaging check would skip {sorted(missed)}"


# --- the packaged pyproject of a copied tool -------------------------------------


def _root_pyproject(root: Path, exclude_newer: str = "7 days") -> None:
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "root"\n\n[tool.uv]\nexclude-newer = "{exclude_newer}"\n',
        encoding="utf-8",
    )


def test_a_copied_tool_pyproject_resolves_inside_the_plugin(tmp_path, monkeypatch):
    # A tool depending on another copied tool, with the workspace-only dev group.
    (tmp_path / "tools" / "a").mkdir(parents=True)
    (tmp_path / "tools" / "nested" / "b").mkdir(parents=True)
    (tmp_path / "tools" / "a" / "pyproject.toml").write_text(
        '[project]\nname = "a"\ndependencies = ["b>=1"]\n\n[dependency-groups]\ndev = ["magpie-dev"]\n\n'
        "[tool.ruff]\nline-length = 110\n",
        encoding="utf-8",
    )
    (tmp_path / "tools" / "nested" / "b" / "pyproject.toml").write_text(
        '[project]\nname = "b"\ndependencies = []\n', encoding="utf-8"
    )
    _root_pyproject(tmp_path)
    monkeypatch.chdir(tmp_path)
    copies = {
        "tools/a/pyproject.toml": "tools/a/pyproject.toml",
        "tools/nested/b/pyproject.toml": "tools/nested/b/pyproject.toml",
    }
    packaged = mod.packaged_file_bytes(Path("tools/a/pyproject.toml"), copies).decode()
    assert "[dependency-groups]" not in packaged and "magpie-dev" not in packaged
    assert '[tool.uv.sources]\nb = { path = "../nested/b" }\n' in packaged
    assert "[tool.ruff]" in packaged  # only the dev group goes


def test_a_copied_tool_drops_the_shared_ruff_base_it_cannot_ship(tmp_path, monkeypatch):
    # `tools/dev/shared/ruff.toml` stays in the repository; ruff fails on an
    # `extend` it cannot read, so the copy keeps only the tool's own settings.
    (tmp_path / "tools" / "a").mkdir(parents=True)
    (tmp_path / "tools" / "a" / "pyproject.toml").write_text(
        '[project]\nname = "a"\n\n[tool.ruff]\nextend = "../dev/shared/ruff.toml"\nsrc = ["src"]\n',
        encoding="utf-8",
    )
    _root_pyproject(tmp_path)
    monkeypatch.chdir(tmp_path)
    copies = {"tools/a/pyproject.toml": "tools/a/pyproject.toml"}
    packaged = mod.packaged_file_bytes(Path("tools/a/pyproject.toml"), copies).decode()
    assert "extend" not in packaged
    assert tomllib.loads(packaged)["tool"]["ruff"] == {"src": ["src"]}


def test_a_copied_tool_with_its_own_workspace_source_resolves_inside_the_plugin(tmp_path, monkeypatch):
    # typed-decision declares `checker = { workspace = true }` itself; shipped as is,
    # the copy names a workspace that does not exist and `uv run` refuses it.
    (tmp_path / "tools" / "a").mkdir(parents=True)
    (tmp_path / "tools" / "b").mkdir(parents=True)
    (tmp_path / "tools" / "a" / "pyproject.toml").write_text(
        '[project]\nname = "a"\ndependencies = ["b"]\n\n[tool.uv.sources]\nb = { workspace = true }\n'
        'other = { git = "https://example.invalid/other" }\n\n[tool.ruff]\nline-length = 110\n',
        encoding="utf-8",
    )
    (tmp_path / "tools" / "b" / "pyproject.toml").write_text('[project]\nname = "b"\n', encoding="utf-8")
    _root_pyproject(tmp_path)
    monkeypatch.chdir(tmp_path)
    copies = {
        "tools/a/pyproject.toml": "tools/a/pyproject.toml",
        "tools/b/pyproject.toml": "tools/b/pyproject.toml",
    }
    packaged = mod.packaged_file_bytes(Path("tools/a/pyproject.toml"), copies).decode()
    assert "workspace = true" not in packaged
    sources = tomllib.loads(packaged)["tool"]["uv"]["sources"]
    assert sources["b"] == {"path": "../b"}
    assert sources["other"] == {"git": "https://example.invalid/other"}  # unrelated sources stay
    assert packaged.count("[tool.uv.sources]") == 1


def test_a_copied_tool_pyproject_inherits_the_root_exclude_newer(tmp_path, monkeypatch):
    (tmp_path / "tools" / "a").mkdir(parents=True)
    (tmp_path / "tools" / "a" / "pyproject.toml").write_text(
        '[project]\nname = "a"\n\n[tool.uv]\npackage = false\n', encoding="utf-8"
    )
    _root_pyproject(tmp_path, "14 days")
    monkeypatch.chdir(tmp_path)
    packaged = mod.packaged_file_bytes(
        Path("tools/a/pyproject.toml"), {"tools/a/pyproject.toml": "tools/a/pyproject.toml"}
    ).decode()
    uv = tomllib.loads(packaged)["tool"]["uv"]
    assert uv["exclude-newer"] == "14 days"
    assert uv["package"] is False
    assert packaged.count("[tool.uv]") == 1


def _framework_tools_named_by(family_dir):
    named = set()
    for skill in family_dir.rglob("*.md"):
        named |= set(
            re.findall(r"<framework>/tools/([a-z0-9-]+(?:/[a-z0-9-]+)?)", skill.read_text(encoding="utf-8"))
        )
    # A path into a tool (`release-verify/src`) names the tool itself.
    return {name.removesuffix("/src") for name in named}


# Tools called via `<framework>/tools/<tool>` that are NOT shipped by the
# `magpie-security-tools` plugin because they are framework-checkout or
# snapshot only:
# - skill-and-tool-validator: checks a framework-shaped tree (docs/modes.md, the
#   capability taxonomy, skills/) that an adopter repo does not have, and
#   skill-reconciler's call to it is optional and non-blocking.
# - sandbox-lint: reads its baselines beside itself (tools/agent-isolation/, the
#   Claude Code floor), so it needs the framework tree too; setup verify's Codex
#   profile check reports itself unchecked without one.
# - vetted-ops: runs as `<framework>/tools/vetted-ops` only in a framework checkout
#   or pinned snapshot; on a marketplace install, vetted-op-checks runs from its
#   cache via the magpie-vetted-ops plugin.
CHECKOUT_ONLY_TOOLS = {"skill-and-tool-validator", "sandbox-lint", "vetted-ops"}


@pytest.mark.repo_docs
def test_the_tools_plugin_ships_every_framework_tool_any_skill_names():
    # On a marketplace install `<framework>` is materialised from this one plugin,
    # so every `<framework>/tools/<tool>` any family's skill runs must be in it.
    named = set()
    for family in (REPO_ROOT / "plugins").glob("magpie-*/skills"):
        named |= _framework_tools_named_by(family)
    shipped = {Path(dest).relative_to("tools").as_posix() for dest in mod.SECURITY_TOOLS} | {
        "security-tracker-stats-dashboard/run",
        # Not a package: the gatherer agent, shipped as a file and copied from the
        # installed plugin, never from `<framework>` (install Step V.2).
        "agent-isolation/agents",
    }
    assert named - CHECKOUT_ONLY_TOOLS <= shipped, sorted(named - CHECKOUT_ONLY_TOOLS - shipped)
    assert not CHECKOUT_ONLY_TOOLS & shipped, (
        "a checkout-only tool is shipped; drop it from CHECKOUT_ONLY_TOOLS"
    )


@pytest.mark.repo_docs
def test_every_family_that_runs_a_framework_tool_brings_the_tools_plugin():
    # The preflight's COMPANIONS is what installs and upgrades add the plugin from;
    # a family missing there would run tools that are not on the machine.
    core = _load_preflight_core()
    families = {
        family.parent.name
        for family in (REPO_ROOT / "plugins").glob("magpie-*/skills")
        if _framework_tools_named_by(family) - CHECKOUT_ONLY_TOOLS or _framework_plugin_paths_named_by(family)
    }
    assert families, "no family runs a framework tool: the scan is broken"
    missing = sorted(f for f in families if core.COMPANIONS.get(f) != "magpie-security-tools")
    assert not missing, f"families that run <framework> tools but do not bring the tools plugin: {missing}"


def _framework_plugin_paths_named_by(family_dir):
    named = set()
    for skill in family_dir.rglob("*.md"):
        named |= set(
            re.findall(
                r"<framework>/(plugins/[A-Za-z0-9_./-]+[A-Za-z0-9_])", skill.read_text(encoding="utf-8")
            )
        )
    return named


# A command line that starts a skill's script by a checkout-relative path,
# which resolves only in a framework checkout.
CHECKOUT_RELATIVE_SCRIPT = re.compile(
    r"^\s*(?:magpie-python\s+|python3?\s+|bash\s+|sh\s+)?(?:\./)?(?:skills|plugins/magpie-[a-z-]+/skills)/[a-z0-9-]+/scripts/"
)


@pytest.mark.repo_docs
def test_no_skill_runs_a_script_from_its_own_directory():
    # On a marketplace install a skill's own directory sits in the plugin cache,
    # which the sandbox cannot read; its scripts run from the `<framework>` copy.
    offenders = []
    for md in (REPO_ROOT / "plugins").glob("magpie-*/skills/**/*.md"):
        for n, line in enumerate(md.read_text(encoding="utf-8").splitlines(), 1):
            if (
                "<skill-dir>/scripts/" in line
                or "<skill-dir>/audit-record-schema" in line
                or CHECKOUT_RELATIVE_SCRIPT.match(line)
            ):
                offenders.append(f"{md.relative_to(REPO_ROOT)}:{n}")
    assert not offenders, f"run these from <framework>/plugins/…: {offenders}"


@pytest.mark.repo_docs
def test_every_framework_plugin_path_a_skill_names_is_shipped():
    # `<framework>/plugins/<path>` resolves on a marketplace install only when the
    # tools plugin copies it there.
    copies = mod.SUBSTRATE_PLUGINS["magpie-security-tools"]["copies"]
    missing = []
    for family in (REPO_ROOT / "plugins").glob("magpie-*/skills"):
        for path in _framework_plugin_paths_named_by(family):
            if not (REPO_ROOT / path).exists():
                missing.append(f"{path} (not in the repository)")
            elif not any(path == dest or path.startswith(dest + "/") for dest in copies):
                missing.append(f"{path} (not copied into magpie-security-tools)")
    assert not missing, missing


@pytest.mark.skipif(os.name == "nt", reason="the bundled launcher uses a POSIX shell")
def test_detect_harness_with_only_the_setup_plugin(tmp_path):
    # On first use there may be no shared framework cache or installed checker.
    plugin = tmp_path / "plugins" / "magpie-setup"
    for directory in ("skills", "launcher"):
        shutil.copytree(REPO_ROOT / "plugins" / "magpie-setup" / directory, plugin / directory)
    skill = plugin / "skills" / "detect-harness"
    body = (skill / "SKILL.md").read_text(encoding="utf-8")
    helper = "../setup/setup_preflight/harness.py"
    launcher = "../../launcher/magpie-python"
    assert helper in body and launcher in body
    project = tmp_path / "project"
    project.mkdir()
    hook = _hook_env(tmp_path, plugin)
    # uv needs a directory for its temporary files, and a sandbox can deny /tmp.
    tmpdir = {"TMPDIR": os.environ["TMPDIR"]} if "TMPDIR" in os.environ else {}
    output = subprocess.check_output(
        ["sh", (skill / launcher).resolve(), "-I", (skill / helper).resolve(), "--project-root", "."],
        cwd=project,
        env={
            "HOME": hook["HOME"],
            "PATH": os.environ["PATH"],
            "UV_PYTHON_INSTALL_DIR": hook["UV_PYTHON_INSTALL_DIR"],
            "CODEX_THREAD_ID": "session",
            **tmpdir,
        },
    )
    report = json.loads(output)
    assert report["harness"] == "codex"
    assert report["source"] == "session"
    assert report["registered_targets"] == {}
    assert "codex" in report["recognized_harnesses"]
    assert not list(project.iterdir())


def _load_preflight_core():
    path = REPO_ROOT / "plugins" / "magpie-setup" / "skills" / "setup"
    sys.path.insert(0, str(path))
    try:
        return importlib.import_module("setup_preflight.core")
    finally:
        sys.path.remove(str(path))


@pytest.mark.repo_docs
def test_every_stable_magpie_path_a_skill_runs_is_linked_by_vetted_ops(tmp_path):
    # Skills of every family run `uvx --from ~/.claude/magpie/<tool>` for tools
    # that must exist on every install, so the always-installed vetted-ops plugin
    # carries each one and its session hook links the stable path to it.
    named = set()
    for skill in (REPO_ROOT / "plugins").glob("magpie-*/skills/**/*.md"):
        named |= set(re.findall(r"~/\.claude/magpie/([a-z0-9-]+)", skill.read_text(encoding="utf-8")))
    # adversarial-review and security-tools are linked by their own plugins'
    # session hooks (security-tools only where magpie-security-tools is
    # installed, since its record client runs outside the sandbox from that path; its
    # link is tested in tools/security-management/tests/test_framework_link_hook.py).
    named -= {"adversarial-review", "security-tools"}
    assert "skill-lock" in named
    plugin = REPO_ROOT / "plugins" / "magpie-vetted-ops"
    home = tmp_path / "home"
    home.mkdir()
    hook = plugin / "tools" / "vetted-ops" / "hooks" / "link-stable-path.sh"
    subprocess.run(
        ["bash", hook.as_posix()],
        cwd=tmp_path,
        env=_hook_env(home, plugin),
        input="",
        text=True,
        check=True,
    )
    for name in sorted(named):
        link = home / ".claude" / "magpie" / name
        assert link.is_symlink(), f"{name}: the vetted-ops hook does not link ~/.claude/magpie/{name}"
        assert link.resolve() == (plugin / "tools" / name).resolve(), name
        assert (link / "pyproject.toml").is_file(), f"{name}: the plugin does not carry the tool"


@pytest.mark.parametrize(
    ("plugin", "hook", "links", "cache"),
    [
        ("magpie-vetted-ops", mod.VETTED_OPS_LINK_HOOK, ("vetted-ops", "skill-lock"), "vetted-ops"),
        ("magpie-security-tools", mod.SECURITY_TOOLS_LINK_HOOK, ("security-tools",), "framework"),
        ("magpie-adversarial-review", mod.ADVERSARIAL_REVIEW_LINK_HOOK, ("adversarial-review",), None),
    ],
)
def test_session_links_follow_upgrades_but_never_an_older_session(tmp_path, plugin, hook, links, cache):
    home = tmp_path / "home"
    home.mkdir()
    stable = home / ".claude" / "magpie"
    # Use the shipped hook and a cache whose directory names do not sort like its manifests.
    shipped = REPO_ROOT / "plugins" / plugin
    versions = ["0.9.0.dev202612141412", "0.9.0.dev202612191418", "0.9.0", "0.10.0"]
    roots = []
    for index, version in enumerate(versions):
        root = tmp_path / "plugin cache" / f"install-{len(versions) - index}"
        (root / ".claude-plugin").mkdir(parents=True)
        (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": version}, indent=2))
        for name in links:
            (root / "tools" / name).mkdir(parents=True)
        for path in (hook, mod.PLUGIN_LINKS):
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(shipped / path, root / path)
        roots.append(root)

    # The launcher refuses to run in an ancestor of HOME.
    project = tmp_path / "project"
    project.mkdir()

    def run(index):
        return subprocess.run(
            ["bash", str(roots[index] / hook)],
            cwd=project,
            env=_hook_env(home, roots[index]),
            input="",
            text=True,
            check=True,
            stderr=subprocess.PIPE,
        ).stderr

    def check_kept(stderr, expected, session):
        # One line for each link that stays on a version nothing can vouch for.
        kept = [stable / name for name in links]
        if cache:
            kept.append(home / ".cache" / "apache-magpie" / cache / "current")
        lines = [line for line in stderr.splitlines() if "cannot check whether" in line]
        assert len(lines) == len(kept), stderr
        for link in kept:
            name = link if link.parent == stable else f"/{cache}/current"
            assert any(
                f"{versions[expected]} is still installed; " in line
                and f"{name} stays on it, not {versions[session]}" in line
                for line in lines
            ), stderr

    def check(expected):
        for name in links:
            target = roots[expected] / "tools"
            if name != "security-tools":
                target /= name
            assert (stable / name).readlink() == target
        if cache:
            base = home / ".cache" / "apache-magpie" / cache
            assert (base / "current").readlink() == base / versions[expected]

    for index in range(1, len(versions)):
        run(index)
        check(index)
        check_kept(run(index - 1), index, index - 1)
        check(index)

    # Uninstall the newer version without deleting either cache. Another
    # plugin at the same version must not keep this plugin pinned.
    registry = home / ".claude" / "plugins" / "installed_plugins.json"
    registry.parent.mkdir(parents=True)
    installs = [
        {"installPath": str(roots[i]), "version": versions[i], "scope": scope}
        for i, scope in [(0, "project"), (-1, "user")]
    ]
    plugins = {f"{plugin}@magpie": installs, "other@magpie": [dict(installs[-1], installPath="/other")]}
    registry.write_text("{invalid")
    check_kept(run(0), -1, 0)
    check(-1)
    registry.write_text(json.dumps({"version": 2, "plugins": plugins}))
    assert "cannot check whether" not in run(0)
    check(-1)
    installs.pop()
    registry.write_text(json.dumps({"version": 2, "plugins": plugins}))
    assert "cannot check whether" not in run(0)
    check(0)

    registry.unlink()
    run(-1)
    check(-1)
    # A removed plugin or an incomplete copy must not pin a broken target.
    shutil.rmtree(roots[-1])
    if cache:
        (home / ".cache" / "apache-magpie" / cache / versions[-1] / ".complete").unlink()
    run(0)
    check(0)


def test_the_security_tools_plugin_ships_the_forwarder_registry():
    copies = mod.SUBSTRATE_PLUGINS["magpie-security-tools"]["copies"]
    assert "tools/forwarder-relay/README.md" in copies
    assert "tools/gmail/asf-relay.md" in copies


SCRIPT_INVENTORY = REPO_ROOT / "plugins/magpie-setup/skills/isolated-setup-update/script-inventory.md"


def _plain_content_sources(text: str) -> list[str]:
    """Every framework source file the *Plain content diffs* table names.

    A row whose source is a directory (``tools/agent-isolation/``) names its
    files in the copy column, as the copy's basename and any sibling files.
    """
    section = text.split("## Plain content diffs", 1)[1].split("\n## ", 1)[0]
    sources = []
    for line in section.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 2 or not cells[0].startswith("`"):
            continue
        copy, (source,) = cells[0], re.findall(r"`([^`]+)`", cells[1])
        if not source.endswith("/"):
            sources.append(source)
            continue
        names = [Path(n).name for n in re.findall(r"`([^`<>]+\.(?:sh|py|md))`", copy)]
        assert names, f"no file named in the row for {source}: {copy}"
        sources += [source + name for name in names]
    return sources


def test_the_inventory_parser_reads_directory_and_file_rows():
    table = (
        "## Plain content diffs\n\n| user-scope copy | framework source |\n|---|---|\n"
        "| `~/.claude/scripts/a.sh`, with `a-window.py` | `tools/agent-isolation/` |\n"
        "| `~/.claude/bin/<tool>`, each shim | `tools/agent-isolation/shim.sh` |\n"
        "\n## Next\n| `~/x.sh` | `tools/other/x.sh` |\n"
    )
    assert _plain_content_sources(table) == [
        "tools/agent-isolation/a.sh",
        "tools/agent-isolation/a-window.py",
        "tools/agent-isolation/shim.sh",
    ]


@pytest.mark.repo_docs
def test_every_inventoried_user_scope_script_ships_in_the_tools_plugin():
    # A user-scope copy is refreshed from the installed plugin through
    # ~/.claude/magpie/security-tools/, so every source the inventory diffs a
    # copy against has to be mirrored there at the same path under tools/.
    sources = _plain_content_sources(SCRIPT_INVENTORY.read_text(encoding="utf-8"))
    assert len(sources) >= 10, sources
    copies = mod.SUBSTRATE_PLUGINS["magpie-security-tools"]["copies"]
    missing = [src for src in sources if copies.get(src) != src]
    assert not missing, f"inventoried sources not shipped in magpie-security-tools: {missing}"
    assert all((REPO_ROOT / src).is_file() for src in sources), sources


def test_the_tools_plugin_ships_the_gateway_package_the_hook_runs():
    copies = mod.SUBSTRATE_PLUGINS["magpie-security-tools"]["copies"]
    assert copies.get(mod.CONTAINER_GATEWAY_PACKAGE) == "tools/container-gateway/src/container_gateway"


def test_the_security_tools_plugin_ships_the_scan_format_contract():
    # issue-import-from-scan reads it for the adapter contract and email-delivered scans.
    copies = mod.SUBSTRATE_PLUGINS["magpie-security-tools"]["copies"]
    assert "tools/scan-format/README.md" in copies


# ---------------------------------------------------------------------------
# Codex loads magpie-setup's upgrade hook from a hook file it can parse
# ---------------------------------------------------------------------------


@pytest.fixture
def codex_tree(tmp_path, monkeypatch):
    """The plugins with Codex hook files, generated the way ``--fix`` does, and
    a Codex catalogue listing them."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".codex-plugin").mkdir()
    (tmp_path / ".codex-plugin" / "plugin.json").write_text(
        json.dumps({"name": "magpie", "version": SHARED["version"], "skills": "./skills"}), encoding="utf-8"
    )
    for name in mod.CODEX_FAMILY_HOOKS:
        pdir = tmp_path / "plugins" / name
        (pdir / ".claude-plugin").mkdir(parents=True)
        (pdir / "hooks").mkdir()
        (pdir / ".claude-plugin" / "plugin.json").write_text(
            json.dumps({"name": name, "description": f"{name} skills", **SHARED, "skills": "./skills"}),
            encoding="utf-8",
        )
        # Claude Code's hook file, which Codex cannot parse.
        (pdir / "hooks" / "hooks.json").write_text(
            json.dumps({"$schema": "https://code.claude.com/schemas/hooks.json", "modules": ["./m.ts"]}),
            encoding="utf-8",
        )
        mod.write_codex_family_hooks(name, f"{name} skills", SHARED)
    catalog = tmp_path / mod.CODEX_CATALOG
    catalog.parent.mkdir(parents=True)
    catalog.write_text(
        json.dumps(
            {
                "plugins": [
                    {"name": name, "source": {"source": "local", "path": f"./plugins/{name}"}}
                    for name in mod.CODEX_FAMILY_HOOKS
                ]
            }
        ),
        encoding="utf-8",
    )
    return tmp_path


def _codex_manifest(tree: Path, name: str = "magpie-setup") -> Path:
    return tree / "plugins" / name / ".codex-plugin" / "plugin.json"


def test_the_generated_codex_wiring_passes(codex_tree):
    assert mod.check_codex_family_hooks(SHARED) == []
    assert mod.check_codex_hook_files() == []


def test_the_codex_manifest_names_the_clean_hook_file(codex_tree):
    manifest = json.loads(_codex_manifest(codex_tree).read_text(encoding="utf-8"))
    assert manifest["hooks"] == "./hooks/codex-hooks.json"
    assert manifest["skills"] == "./skills"
    assert {k: manifest[k] for k in SHARED} == SHARED
    hooks = json.loads((codex_tree / "plugins/magpie-setup/hooks/codex-hooks.json").read_text())
    command = hooks["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    assert command == '/bin/bash -p "${PLUGIN_ROOT}/hooks/check-upgrade.sh"'


def test_a_root_codex_hook_is_reported(codex_tree):
    _rewrite(codex_tree / ".codex-plugin" / "plugin.json", hooks={"SessionStart": []})
    assert any("no catalogue installs the repo root" in e for e in mod.check_codex_family_hooks(SHARED))


def test_a_missing_codex_manifest_is_reported(codex_tree):
    _codex_manifest(codex_tree).unlink()
    assert any("missing" in e for e in mod.check_codex_family_hooks(SHARED))
    # ...and Codex then falls back to the Claude-only hooks.json.
    assert any("$schema" in e for e in mod.check_codex_hook_files())


def test_a_codex_manifest_left_at_an_old_version_is_reported(codex_tree):
    _rewrite(_codex_manifest(codex_tree), version="0.0.1")
    assert any("does not match the Codex manifest" in e for e in mod.check_codex_family_hooks(SHARED))


def test_a_codex_manifest_nothing_generates_is_reported(codex_tree):
    extra = codex_tree / "plugins" / "magpie-extra" / ".codex-plugin"
    extra.mkdir(parents=True)
    (extra / "plugin.json").write_text(json.dumps({"name": "magpie-extra"}), encoding="utf-8")
    errors = mod.check_codex_family_hooks(SHARED)
    assert len(errors) == 1
    assert "add magpie-extra to CODEX_FAMILY_HOOKS" in errors[0]


def test_an_altered_codex_hook_file_is_reported(codex_tree):
    _rewrite(codex_tree / "plugins/magpie-setup/hooks/codex-hooks.json", hooks={})
    assert any("does not match the Codex hook wiring" in e for e in mod.check_codex_family_hooks(SHARED))


def test_a_claude_only_key_in_a_codex_hook_file_is_reported(codex_tree):
    _rewrite(codex_tree / "plugins/magpie-setup/hooks/codex-hooks.json", modules=["./m.ts"])
    assert any("modules" in e and "rejects the whole file" in e for e in mod.check_codex_hook_files())


def test_an_inline_codex_hook_with_a_claude_only_key_is_reported(codex_tree):
    _rewrite(_codex_manifest(codex_tree), hooks={"$schema": "x", "hooks": {}})
    assert any("#hooks[0]" in e for e in mod.check_codex_hook_files())


def test_every_real_codex_plugin_exposes_parseable_hooks(monkeypatch):
    monkeypatch.chdir(REPO_ROOT)
    assert mod.check_codex_hook_files() == []
    assert mod.check_codex_family_hooks(mod.root_metadata()[0]) == []


MOD_SCHEMA = "https://code.claude.com/schemas/hooks.json"


def _claude_hook_file(tmp_path: Path, monkeypatch, content: dict) -> Path:
    """A repo root with one plugin whose `hooks/hooks.json` holds `content`."""
    monkeypatch.chdir(tmp_path)
    hook_dir = tmp_path / "plugins" / "magpie-utilities" / "hooks"
    hook_dir.mkdir(parents=True)
    (hook_dir / "hooks.json").write_text(json.dumps(content), encoding="utf-8")
    return Path("plugins/magpie-utilities/hooks/hooks.json")


@pytest.mark.parametrize(
    "content",
    [
        {"$schema": MOD_SCHEMA, "modules": ["./m.ts"]},
        {"$schema": MOD_SCHEMA, "hooks": [], "modules": ["./m.ts"]},
    ],
    ids=["no-hooks-key", "hooks-not-an-object"],
)
def test_a_claude_hook_file_without_a_hooks_object_is_reported(tmp_path, monkeypatch, content):
    # Claude Code 2.1.220, inside the floor, rejects such a file: `claude plugin
    # validate` fails and `claude plugin list` reports the plugin as failed to load.
    path = _claude_hook_file(tmp_path, monkeypatch, content)
    errors = mod.check_claude_hook_files()
    assert len(errors) == 1
    assert errors[0].startswith(f"{path}: no 'hooks' object")


def test_a_claude_hook_file_with_an_empty_hooks_object_passes(tmp_path, monkeypatch):
    _claude_hook_file(tmp_path, monkeypatch, {"$schema": MOD_SCHEMA, "hooks": {}, "modules": ["./m.ts"]})
    assert mod.check_claude_hook_files() == []


def test_every_real_claude_hook_file_carries_a_hooks_object(monkeypatch):
    monkeypatch.chdir(REPO_ROOT)
    assert mod.check_claude_hook_files() == []


def test_fix_fail_on_change_exits_nonzero_when_drift_was_repaired(monkeypatch, capsys):
    # prek only inspects `git diff` on tracked files, so creating a brand-new
    # untracked copy exits silently unless the hook reports drift via exit code.
    monkeypatch.setattr(mod, "families_from_frontmatter", lambda: {})
    monkeypatch.setattr(mod, "fix", lambda fam: 0)

    monkeypatch.setattr(mod, "check", lambda fam: ["magpie-security-tools: missing copy"])
    assert mod.main(["--fix"]) == 0
    assert mod.main(["--fix", "--fail-on-change"]) == 1
    assert "missing copy" in capsys.readouterr().err

    monkeypatch.setattr(mod, "check", lambda fam: [])
    assert mod.main(["--fix", "--fail-on-change"]) == 0


def test_fix_stops_before_writing_when_a_family_copy_source_is_missing(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    destination = tmp_path / "plugins/magpie-utilities/launcher/magpie-python"
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"existing copy\n")
    monkeypatch.setattr(
        mod,
        "FAMILY_COPIES",
        {"magpie-utilities": {"launcher/magpie-python": "plugins/magpie-setup/launcher/magpie-python"}},
    )
    monkeypatch.setattr(
        mod,
        "write_substrate",
        lambda *args, **kwargs: pytest.fail("fix mutated the tree before source preflight"),
    )

    errors = mod.family_copy_source_errors()
    assert errors == [
        "magpie-utilities: source plugins/magpie-setup/launcher/magpie-python for launcher/magpie-python is missing"
    ]
    assert mod.fix({"utilities": set()}) == 1
    assert f"  - {errors[0]}" in capsys.readouterr().err
    assert destination.read_bytes() == b"existing copy\n"


# ---------------------------------------------------------------------------
# Release-time AP1 family materialisation
# ---------------------------------------------------------------------------


def _ap1_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    manifest = {
        "$schema": mod.AP1_SCHEMA,
        "name": "magpie",
        "version": "9.9.9",
        "description": "All-in-one package.",
        "author": {"name": "Apache Magpie", "url": "https://magpie.apache.org/"},
        "homepage": "https://magpie.apache.org/",
        "repository": "https://github.com/apache/magpie",
        "license": "Apache-2.0",
        "keywords": ["apache", "agent-skills"],
    }
    (tmp_path / "plugin.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    skill = tmp_path / "plugins" / "magpie-demo" / "skills" / "triage"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: triage\nfamily: demo\n---\n# Triage\n", encoding="utf-8")
    (skill / "extra.md").write_text("extra guide\n", encoding="utf-8")
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "demo-triage").symlink_to("../plugins/magpie-demo/skills/triage")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _tree_snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_materialize_family_plugins_writes_self_contained_ap1_packages(tmp_path, monkeypatch):
    _ap1_repo(tmp_path, monkeypatch)
    out = tmp_path / "dist"

    assert mod.materialize_family_plugins(out) == []

    manifest_path = out / "magpie-demo" / "plugin.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert list(manifest) == [
        "$schema",
        "name",
        "version",
        "description",
        "author",
        "homepage",
        "repository",
        "license",
        "keywords",
    ]
    assert manifest["name"] == "magpie-demo"
    assert manifest["version"] == "9.9.9"
    assert manifest["description"].startswith("Apache Magpie ")
    assert "skills" not in manifest and "hooks" not in manifest

    skill = out / "magpie-demo" / "skills" / "triage"
    assert (skill / "SKILL.md").read_text(encoding="utf-8").endswith("# Triage\n")
    assert (skill / "extra.md").read_text(encoding="utf-8") == "extra guide\n"
    assert not any(path.is_symlink() for path in out.rglob("*"))

    catalog = json.loads((out / ".agents" / "plugins" / "marketplace.json").read_text(encoding="utf-8"))
    assert catalog == {
        "name": mod.MATERIALIZED_CODEX_MARKETPLACE,
        "interface": {"displayName": mod.MATERIALIZED_CODEX_DISPLAY_NAME},
        "plugins": [
            {
                "name": "magpie-demo",
                "source": {"source": "local", "path": "./magpie-demo"},
                "category": "maintenance",
                "policy": {"installation": "AVAILABLE"},
            }
        ],
    }


def test_materialize_family_plugins_marketplace_installs_setup_by_default(tmp_path, monkeypatch):
    _ap1_repo(tmp_path, monkeypatch)
    setup_skill = tmp_path / "plugins" / "magpie-setup" / "skills" / "setup"
    setup_skill.mkdir(parents=True)
    (setup_skill / "SKILL.md").write_text("---\nname: setup\nfamily: setup\n---\n# Setup\n", encoding="utf-8")
    (tmp_path / "skills" / "setup").symlink_to("../plugins/magpie-setup/skills/setup")
    out = tmp_path / "dist"

    assert mod.materialize_family_plugins(out) == []

    catalog = json.loads((out / ".agents" / "plugins" / "marketplace.json").read_text(encoding="utf-8"))
    entries = {entry["name"]: entry for entry in catalog["plugins"]}
    assert list(entries) == ["magpie-demo", "magpie-setup"]
    expected_policy = {
        "magpie-demo": "AVAILABLE",
        "magpie-setup": "INSTALLED_BY_DEFAULT",
    }
    for name, entry in entries.items():
        assert entry["source"] == {"source": "local", "path": f"./{name}"}
        assert entry["policy"] == {"installation": expected_policy[name]}


def test_materialize_family_plugins_is_idempotent_and_follows_the_root_version(tmp_path, monkeypatch):
    _ap1_repo(tmp_path, monkeypatch)
    out = tmp_path / "dist"

    assert mod.materialize_family_plugins(out) == []
    first = _tree_snapshot(out)
    assert mod.materialize_family_plugins(out) == []
    assert _tree_snapshot(out) == first

    root = json.loads((tmp_path / "plugin.json").read_text(encoding="utf-8"))
    root["version"] = "10.0.0"
    (tmp_path / "plugin.json").write_text(json.dumps(root, indent=2) + "\n", encoding="utf-8")
    assert mod.materialize_family_plugins(out) == []
    manifest = json.loads((out / "magpie-demo" / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "10.0.0"


def test_materialize_family_plugins_skips_local_caches(tmp_path, monkeypatch):
    _ap1_repo(tmp_path, monkeypatch)
    cache = tmp_path / "plugins" / "magpie-demo" / "skills" / "triage" / "__pycache__"
    cache.mkdir()
    (cache / "helper.cpython-314.pyc").write_bytes(b"cache")
    (cache.parent / "leftover.pyc").write_bytes(b"cache")

    assert mod.materialize_family_plugins(tmp_path / "dist") == []

    skill = tmp_path / "dist" / "magpie-demo" / "skills" / "triage"
    assert not (skill / "__pycache__").exists()
    assert not (skill / "leftover.pyc").exists()


def test_materialize_family_plugins_refuses_unexpected_destination_entries(tmp_path, monkeypatch):
    _ap1_repo(tmp_path, monkeypatch)
    out = tmp_path / "dist"
    out.mkdir()
    keep = out / "keep.txt"
    keep.write_text("do not delete\n", encoding="utf-8")

    errors = mod.materialize_family_plugins(out)

    assert any("refusing to replace unexpected entries: keep.txt" in e for e in errors)
    assert keep.read_text(encoding="utf-8") == "do not delete\n"
    assert not (out / "magpie-demo").exists()


def test_materialize_family_plugins_refuses_unowned_agents_entries(tmp_path, monkeypatch):
    _ap1_repo(tmp_path, monkeypatch)
    out = tmp_path / "dist"
    (out / ".agents" / "skills").mkdir(parents=True)
    keep = out / ".agents" / "keep.txt"
    keep.write_text("do not delete\n", encoding="utf-8")

    errors = mod.materialize_family_plugins(out)

    assert any("refusing to replace unexpected entries: .agents" in e for e in errors)
    assert keep.read_text(encoding="utf-8") == "do not delete\n"
    assert not (out / "magpie-demo").exists()


def test_materialize_family_plugins_refuses_destination_inside_plugins(tmp_path, monkeypatch):
    _ap1_repo(tmp_path, monkeypatch)
    plugins = tmp_path / "plugins"
    original = _tree_snapshot(plugins)

    for dest in (plugins, plugins / "dist"):
        errors = mod.materialize_family_plugins(dest)

        assert any("refusing to write inside plugins/" in e for e in errors)
        assert _tree_snapshot(plugins) == original


def test_materialize_family_plugins_refuses_source_symlinks(tmp_path, monkeypatch):
    _ap1_repo(tmp_path, monkeypatch)
    skill = tmp_path / "plugins" / "magpie-demo" / "skills" / "triage"
    (skill / "outside").symlink_to("../extra.md")

    errors = mod.materialize_family_plugins(tmp_path / "dist")

    assert any("symlink" in e and "outside" in e for e in errors)
    assert not (tmp_path / "dist").exists()


def test_materialize_family_plugins_cli(tmp_path, monkeypatch, capsys):
    _ap1_repo(tmp_path, monkeypatch)
    out = tmp_path / "dist"

    assert mod.main(["--materialize-dir", str(out)]) == 0
    assert "Materialized AP1 family plugins" in capsys.readouterr().out
    assert (out / "magpie-demo" / "plugin.json").is_file()

    with pytest.raises(SystemExit):
        mod.main(["--fix", "--materialize-dir", str(out)])


def test_the_launchers_share_one_section_and_drift_is_repaired(tmp_path, monkeypatch):
    for path in (mod.VETTED_OPS_LAUNCHER, *mod.SHARED_LAUNCHERS):
        (tmp_path / path).parent.mkdir(parents=True)
        shutil.copy(REPO_ROOT / path, tmp_path / path)
    monkeypatch.chdir(tmp_path)
    assert mod.sync_launchers(write=False) == []
    changed = tmp_path / mod.SHARED_LAUNCHERS[0]
    good = changed.read_text(encoding="utf-8")
    changed.write_text(good.replace('export UV_CACHE_DIR="$cache_real"\n', ""), encoding="utf-8")
    [error] = mod.sync_launchers(write=False)
    assert mod.SHARED_LAUNCHERS[0] in error and "--fix" in error
    assert mod.sync_launchers(write=True) == []
    assert changed.read_text(encoding="utf-8") == good
    assert os.access(changed, os.X_OK)
    changed.write_text("#!/bin/sh\n", encoding="utf-8")
    [error] = mod.sync_launchers(write=True)
    assert "markers" in error


def test_the_packaged_launchers_are_executable():
    for plugin, path in (
        ("magpie-vetted-ops", mod.VETTED_OPS_LAUNCHER),
        ("magpie-adversarial-review", mod.SHARED_LAUNCHERS[0]),
        ("magpie-security-tools", mod.SHARED_LAUNCHERS[1]),
    ):
        assert os.access(REPO_ROOT / "plugins" / plugin / path, os.X_OK), path
