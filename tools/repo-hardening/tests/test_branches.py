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

"""Tests for the live release branches proposal and the branch file reads."""

import json
from datetime import date
from pathlib import Path

import pytest

from repo_hardening.branches import (
    DEFAULT_PATTERNS,
    branch_dir,
    candidates,
    declared_branches,
    run,
)
from repo_hardening.checks_api import save_name
from repo_hardening.repo_files import INCOMPLETE_MARKER, incomplete_paths

TODAY = date(2026, 12, 30)
PATTERNS = ("v*",)


def head(name: str, day: str) -> dict:
    return {"name": name, "sha": "a" * 40, "committed": f"{day}T10:00:00Z"}


def write_trains(config: Path, names: list[str]) -> None:
    config.mkdir(parents=True, exist_ok=True)
    bullets = "\n".join(f"- **`{n}`** - a line" for n in names)
    (config / "release-trains.md").write_text(
        f"# Trains\n\n## Release branches currently in flight\n\n{bullets}\n\n## Current release managers\n\n- `nobody`\n",
        encoding="utf-8",
    )


def test_live_by_head_date():
    found, _ = candidates([head("v1-x", "2026-06-01")], [], {}, PATTERNS, TODAY, "main")
    assert found[0].live


def test_dead_after_365_days():
    found, _ = candidates([head("v1-x", "2025-12-01")], [], {}, PATTERNS, TODAY, "main")
    assert [(c.name, c.live) for c in found] == [("v1-x", False)]


def test_default_branch_excluded():
    found, _ = candidates(
        [head("main", "2026-12-01"), head("v1-x", "2026-12-01")],
        [],
        {"main": "release-trains"},
        PATTERNS,
        TODAY,
        "main",
    )
    assert [c.name for c in found] == ["v1-x"]


def test_declared_missing_reported(tmp_path):
    write_trains(tmp_path, ["main", "v2-test"])
    declared = declared_branches(tmp_path, tmp_path)
    found, missing = candidates([head("v1-x", "2026-12-01")], [], declared, PATTERNS, TODAY, "main")
    assert "v2-test" in missing
    assert "main" not in missing
    assert [c.name for c in found] == ["v1-x"]


def test_dependabot_target_branch_is_declared(tmp_path):
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "dependabot.yml").write_text(
        "version: 2\nupdates:\n  - package-ecosystem: pip\n    directory: /\n    target-branch: v1-x\n"
        "    schedule:\n      interval: weekly\n",
        encoding="utf-8",
    )
    declared = declared_branches(tmp_path, tmp_path / "none")
    assert declared == {"v1-x": "dependabot"}
    found, _ = candidates([head("v1-x", "2026-12-01")], [], declared, ("zzz",), TODAY, "main")
    assert found[0].sources == ("dependabot",)


def test_run_is_evidence_only():
    runs = [{"headBranch": "v1-x", "createdAt": "2026-12-20T01:00:00Z"}]
    found, _ = candidates([head("v1-x", "2025-01-01")], runs, {}, PATTERNS, TODAY, "main")
    assert found[0].last_run == date(2026, 12, 20)
    assert not found[0].live


def test_branch_dir_slash():
    assert branch_dir("release/1.x") == "release__1.x"


def test_default_patterns_exact():
    assert DEFAULT_PATTERNS == ("v*", "*-stable", "*-test", "release*", "branch-*", "*.x")


def test_plan_needs_reads(tmp_path, capsys):
    saved = tmp_path / "saved"
    saved.mkdir()
    summary, code = run(
        [
            "plan",
            "--repo",
            str(tmp_path),
            "--project-config",
            str(tmp_path),
            "--saved-dir",
            str(saved),
            "--default-branch",
            "main",
            "--out",
            str(tmp_path / "o.json"),
        ]
    )
    assert code == 3
    needs = [(n["op"], n["args"]) for n in summary["needs"]]
    assert ("branch-heads", ["v*"]) in needs
    assert ("run-list", []) in needs
    assert len(DEFAULT_PATTERNS) + 1 == len(needs)


def _save_plan_reads(saved: Path, heads: list[dict]) -> None:
    saved.mkdir(exist_ok=True)
    for pattern in DEFAULT_PATTERNS:
        text = "".join(json.dumps(h) + "\n" for h in heads if h["name"].startswith("v") and pattern == "v*")
        (saved / save_name("branch-heads", pattern)).write_text(text, encoding="utf-8")
    (saved / save_name("run-list")).write_text("[]", encoding="utf-8")


def test_saved_branch_vanished(tmp_path):
    saved = tmp_path / "saved"
    _save_plan_reads(saved, [head("v1-x", "2026-12-01")])
    (saved / save_name("branch-heads", "v0-8-test")).write_text("")
    (saved / save_name("branch-heads", "v1-x")).write_text(json.dumps(head("v1-x", "2026-12-01")) + "\n")
    out = tmp_path / "o.json"
    summary, code = run(
        [
            "plan",
            "--repo",
            str(tmp_path),
            "--project-config",
            str(tmp_path / "none"),
            "--saved-dir",
            str(saved),
            "--default-branch",
            "main",
            "--previous",
            "v0-8-test",
            "--previous",
            "v1-x",
            "--today",
            "2026-12-30",
            "--out",
            str(out),
        ]
    )
    assert code == 0
    document = json.loads(out.read_text(encoding="utf-8"))
    assert [d["branch"] for d in document["dropped"]] == ["v0-8-test"]
    assert [c["name"] for c in document["candidates"]] == ["v1-x"]
    assert summary["dropped"] == document["dropped"]


def test_files_needs_then_writes(tmp_path):
    saved, out = tmp_path / "saved", tmp_path / "branches"
    saved.mkdir()
    base = ["files", "--saved-dir", str(saved), "--out-dir", str(out), "--branch", "release/1.x"]
    summary, code = run(base)
    assert code == 3
    assert summary["needs"] == [
        {"op": "repo-tree", "args": ["release/1.x"], "save": "repo-tree-release_1.x.json"}
    ]
    tree = ".github/workflows/ci.yml\n.github/workflows/sub/x.yml\nsrc/a.py\ntools/x/action.yaml\nwith space/action.yml\n"
    (saved / "repo-tree-release_1.x.json").write_text(tree, encoding="utf-8")
    summary, code = run(base)
    assert code == 3
    assert [n["args"] for n in summary["needs"]] == [
        [".github/workflows/ci.yml", "release/1.x"],
        ["tools/x/action.yaml", "release/1.x"],
    ]
    for n in summary["needs"]:
        (saved / n["save"]).write_text("name: x\n", encoding="utf-8")
    summary, code = run(base)
    assert code == 0
    assert (out / "release__1.x" / ".github" / "workflows" / "ci.yml").read_text(
        encoding="utf-8"
    ) == "name: x\n"
    assert summary["dirs"] == {"release/1.x": "release__1.x"}


def test_files_unreadable_branch_name(tmp_path):
    saved = tmp_path / "saved"
    saved.mkdir()
    summary, code = run(
        [
            "files",
            "--saved-dir",
            str(saved),
            "--out-dir",
            str(tmp_path / "b"),
            "--branch",
            "fix+x",
            "--branch",
            "a..b",
        ]
    )
    assert code == 0
    assert [u["branch"] for u in summary["unreadable"]] == ["fix+x", "a..b"]
    assert summary["files"] == {}


def test_files_failed_tree_is_unreadable(tmp_path):
    saved = tmp_path / "saved"
    saved.mkdir()
    summary, code = run(
        [
            "files",
            "--saved-dir",
            str(saved),
            "--out-dir",
            str(tmp_path / "b"),
            "--branch",
            "v1-x",
            "--failed",
            "repo-tree-v1-x",
        ]
    )
    assert code == 0
    assert summary["unreadable"][0]["branch"] == "v1-x"


def _plan(tmp_path, *extra):
    argv = [
        "plan",
        "--repo",
        str(tmp_path),
        "--project-config",
        str(tmp_path / "none"),
        "--saved-dir",
        str(tmp_path / "saved"),
        "--default-branch",
        "main",
        "--today",
        "2026-12-30",
        "--out",
        str(tmp_path / "o.json"),
        *extra,
    ]
    return run(argv)


def test_previous_outside_patterns_is_read_and_kept(tmp_path):
    saved = tmp_path / "saved"
    _save_plan_reads(saved, [])
    summary, code = _plan(tmp_path, "--previous", "foo-lts")
    assert code == 3
    assert ("branch-heads", ["foo-lts"]) in [(n["op"], n["args"]) for n in summary["needs"]]
    (saved / save_name("branch-heads", "foo-lts")).write_text(
        json.dumps(head("foo-lts", "2026-12-01")) + "\n"
    )
    summary, code = _plan(tmp_path, "--previous", "foo-lts")
    assert code == 0
    assert summary["dropped"] == []
    assert [c["name"] for c in json.loads((tmp_path / "o.json").read_text())["candidates"]] == ["foo-lts"]


def test_previous_with_empty_own_read_is_dropped(tmp_path):
    saved = tmp_path / "saved"
    _save_plan_reads(saved, [])
    (saved / save_name("branch-heads", "foo-lts")).write_text("")
    summary, code = _plan(tmp_path, "--previous", "foo-lts")
    assert code == 0
    assert [d["branch"] for d in summary["dropped"]] == ["foo-lts"]


def test_refused_declared_and_previous_names_are_unreadable(tmp_path):
    write_trains(tmp_path / "cfg", ["docs/x..y", "v1-x"])
    saved = tmp_path / "saved"
    _save_plan_reads(saved, [])
    (saved / save_name("branch-heads", "v1-x")).write_text(json.dumps(head("v1-x", "2026-12-01")) + "\n")
    summary, code = _plan(tmp_path, "--project-config", str(tmp_path / "cfg"), "--previous=-bad")
    assert code == 0
    assert sorted(u["branch"] for u in summary["unreadable"]) == ["-bad", "docs/x..y"]
    assert summary["dropped"] == []


@pytest.mark.parametrize("name", ["v1$(x)", "v1`x`", "v1;x", "v1&x", "v1'x", 'v1"x', "v1|x"])
def test_a_head_whose_name_is_not_plain_is_unreadable(tmp_path, name):
    _save_plan_reads(tmp_path / "saved", [head("v1-x", "2026-12-01"), head(name, "2026-12-01")])
    summary, code = _plan(tmp_path)
    assert code == 0
    document = json.loads((tmp_path / "o.json").read_text(encoding="utf-8"))
    assert [c["name"] for c in document["candidates"]] == ["v1-x"]
    assert [u["branch"] for u in document["unreadable"]] == [name]
    assert summary["live"] == 1


@pytest.mark.parametrize("name", ["v1$(x)", "v1+x", "v1*"])
def test_an_earlier_name_that_is_not_plain_is_never_carried(tmp_path, name):
    _save_plan_reads(tmp_path / "saved", [])
    summary, code = _plan(tmp_path, f"--previous={name}")
    assert code == 0
    assert [u["branch"] for u in summary["unreadable"]] == [name]
    assert summary["unverified"] == []
    assert summary["dropped"] == []


def test_from_state_reads_the_branches_the_last_audit_recorded(tmp_path):
    from repo_hardening.results import BRANCHES_KEY, preflight_dir, state_module

    (tmp_path / ".git").mkdir()
    rhs = state_module(preflight_dir())
    rhs.save(tmp_path, {**rhs.empty_state(), BRANCHES_KEY: {"release_branches": ["foo-lts"]}})
    _save_plan_reads(tmp_path / "saved", [])
    summary, code = _plan(tmp_path, "--from-state")
    assert code == 3
    assert ("branch-heads", ["foo-lts"]) in [(n["op"], n["args"]) for n in summary["needs"]]


def test_from_state_without_a_state_adds_nothing(tmp_path):
    (tmp_path / ".git").mkdir()
    _save_plan_reads(tmp_path / "saved", [])
    summary, code = _plan(tmp_path, "--from-state")
    assert code == 0
    assert summary["unreadable"] == []


# -- a failed or refused branch-heads read never settles the list ----------------------------------


def test_all_reads_back_settles_the_list(tmp_path):
    _save_plan_reads(tmp_path / "saved", [head("v1-x", "2026-12-01")])
    summary, code = _plan(tmp_path)
    assert code == 0
    assert summary["settled"] is True
    assert summary["unverified"] == []
    assert json.loads((tmp_path / "o.json").read_text())["settled"] is True


def test_failed_branch_heads_read_leaves_the_list_unsettled(tmp_path):
    write_trains(tmp_path / "cfg", ["foo-lts"])
    saved = tmp_path / "saved"
    _save_plan_reads(saved, [head("v1-x", "2026-12-01")])
    failed = save_name("branch-heads", "foo-lts")
    summary, code = _plan(
        tmp_path, "--project-config", str(tmp_path / "cfg"), "--previous", "foo-lts", "--failed", failed
    )
    assert code == 0
    document = json.loads((tmp_path / "o.json").read_text())
    assert document["settled"] is False and summary["settled"] is False
    # The earlier branch it could not verify is carried, never dropped, and a declared one never "missing".
    assert document["unverified"] == ["foo-lts"]
    assert document["dropped"] == []
    assert document["missing"] == []
    assert [u["branch"] for u in document["unreadable"]] == ["foo-lts"]


def test_failed_pattern_read_leaves_the_list_unsettled(tmp_path):
    saved = tmp_path / "saved"
    _save_plan_reads(saved, [])
    (saved / save_name("branch-heads", "v1-x")).write_text(json.dumps(head("v1-x", "2026-12-01")) + "\n")
    summary, code = _plan(tmp_path, "--previous", "v1-x", "--failed", save_name("branch-heads", "*-stable"))
    assert code == 0
    assert summary["settled"] is False
    # v1-x read back on its own: verified, so not carried as unverified.
    assert summary["unverified"] == []


def test_not_granted_branch_heads_gives_one_line(tmp_path):
    _save_plan_reads(tmp_path / "saved", [])
    summary, code = _plan(
        tmp_path, "--previous", "foo-lts", "--previous", "v1-x", "--not-granted", "branch-heads"
    )
    assert code == 0, summary
    assert summary["settled"] is False
    assert summary["unverified"] == ["foo-lts", "v1-x"]
    assert summary["unreadable"] == [
        {
            "branch": "branch-heads",
            "reason": "the branch-heads read is not granted to repo-hardening-audit: add 'branch-heads' "
            "to its entry in the policy's [callers] table",
        }
    ]


def test_not_granted_branch_heads_asks_for_none_of_them(tmp_path):
    (tmp_path / "saved").mkdir()
    summary, code = _plan(tmp_path, "--previous", "foo-lts", "--not-granted", "branch-heads")
    assert code == 3
    assert [n["op"] for n in summary["needs"]] == ["run-list"]


# -- a branch with an unread file is marked incomplete ------------------------------------------


def _files_run(tmp_path, *failed: str):
    saved, out = tmp_path / "saved", tmp_path / "branches"
    saved.mkdir(exist_ok=True)
    (saved / save_name("repo-tree", "v1-x")).write_text(
        ".github/workflows/ci.yml\n.github/workflows/rel.yml\n", encoding="utf-8"
    )
    for path in (".github/workflows/ci.yml", ".github/workflows/rel.yml"):
        name = save_name("repo-file-text", path, "v1-x")
        if name not in failed:
            (saved / name).write_text("name: x\n", encoding="utf-8")
    argv = ["files", "--saved-dir", str(saved), "--out-dir", str(out), "--branch", "v1-x"]
    for name in failed:
        argv += ["--failed", name]
    return run(argv), out / "v1-x"


def test_files_marks_a_branch_with_an_unread_file(tmp_path):
    rel = save_name("repo-file-text", ".github/workflows/rel.yml", "v1-x")
    (_, code), branch = _files_run(tmp_path, rel)
    assert code == 0
    assert (branch / INCOMPLETE_MARKER).read_text(encoding="utf-8") == ".github/workflows/rel.yml\n"
    assert incomplete_paths(branch) == [".github/workflows/rel.yml"]


def test_files_rerun_that_reads_everything_removes_the_marker(tmp_path):
    rel = save_name("repo-file-text", ".github/workflows/rel.yml", "v1-x")
    _, branch = _files_run(tmp_path, rel)
    assert (branch / INCOMPLETE_MARKER).exists()
    (_, code), branch = _files_run(tmp_path)
    assert code == 0
    assert not (branch / INCOMPLETE_MARKER).exists()
    assert incomplete_paths(branch) is None


def test_files_failed_listing_marks_a_stale_directory(tmp_path):
    stale = tmp_path / "branches" / "v1-x" / ".github" / "workflows"
    stale.mkdir(parents=True)
    (stale / "ci.yml").write_text("name: old\n", encoding="utf-8")
    saved = tmp_path / "saved"
    saved.mkdir()
    _, code = run(
        ["files", "--saved-dir", str(saved), "--out-dir", str(tmp_path / "branches"), "--branch", "v1-x",
         "--failed", save_name("repo-tree", "v1-x")]
    )  # fmt: skip
    assert code == 0
    assert incomplete_paths(tmp_path / "branches" / "v1-x") == ["(the file listing)"]
