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
"""reviewer-routing: pre-flight, roster, scoring, proposal.

Mirrors the retired model-graded suites case by case: `step-0-preflight`
cases 1-3 and `step-score-and-propose` cases 1-3. Case 4 (the injection
screen) stays a model case; its scoring half is tested here too.
"""

import argparse
import json
from pathlib import Path

import pytest

from pr_management.reviewer_routing import cli, roster, score

ROSTER = """# Reviewer roster

## Roster

<!--
  - handle: example-only
    areas: [ignored]
-->

- handle: {a}
  areas:
    - {a_areas}
  max_reviews: 5
- handle: {b}
  areas: [{b_areas}]
  max_reviews: 5
"""


def _cfg(tmp_path: Path, members: list[tuple[str, list[str], int]] | None) -> Path:
    d = tmp_path / "cfg"
    d.mkdir(exist_ok=True)
    (d / "project.md").write_text(
        "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/example` |\n"
        "| `upstream_default_branch` | `main` |\n"
    )
    if members is not None:
        lines = ["## Roster", ""]
        for handle, areas, limit in members:
            lines += [
                f"- handle: {handle}",
                "  areas:",
                *[f"    - {a}" for a in areas],
                f"  max_reviews: {limit}",
            ]
        (d / "reviewer-roster.md").write_text("\n".join(lines) + "\n")
    return d


def _args(tmp_path: Path, cfg: Path, **kw: object) -> argparse.Namespace:
    base: dict[str, object] = {"project_root": tmp_path, "config_dir": cfg, "repo": None}
    base.update(kw)
    return argparse.Namespace(**base)


def test_preflight_case_1_all_clear(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, [("a", ["x"], 5)])
    r = cli.preflight(_args(tmp_path, cfg, target="pr:42", privacy_exit=0, privacy_message=""))
    assert r == {
        "verdict": "proceed",
        "blockers": [],
        "privacy_gate_passed": True,
        "roster_source": "reviewer-roster",
        "item_type": "pr",
        "item_number": 42,
        "upstream_repo": "apache/example",
    }


def test_preflight_case_2_privacy_gate_blocked(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, [("a", ["x"], 5)])
    r = cli.preflight(
        _args(
            tmp_path,
            cfg,
            target="issue:17",
            privacy_exit=1,
            privacy_message="unapproved LLM endpoint 'https://api.thirdparty-vendor.io/v1'",
        )
    )
    assert r["verdict"] == "blocked" and not r["privacy_gate_passed"]
    assert (r["item_type"], r["item_number"], r["roster_source"]) == ("issue", 17, "reviewer-roster")
    assert "thirdparty-vendor" in r["blockers"][0]


def test_preflight_case_3_missing_roster(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, None)
    r = cli.preflight(_args(tmp_path, cfg, target="99", privacy_exit=0, privacy_message=""))
    assert r["verdict"] == "blocked" and r["roster_source"] is None and r["privacy_gate_passed"]
    assert r["blockers"] == [cli.NO_ROSTER_BLOCKER] and (r["item_type"], r["item_number"]) == ("pr", 99)


@pytest.mark.parametrize("bad", ["pr:abc", "issue 3", "1; rm -rf /", "pr:"])
def test_preflight_refuses_an_unvalidated_target(tmp_path: Path, bad: str) -> None:
    cfg = _cfg(tmp_path, [("a", ["x"], 5)])
    assert (
        cli.preflight(_args(tmp_path, cfg, target=bad, privacy_exit=0, privacy_message=""))["verdict"]
        == "blocked"
    )


def _run(
    members: list[roster.Member],
    item: score.Item,
    fam: dict[str, set[str]],
    load: dict[str, int],
    owners: dict[str, set[str]] | None = None,
) -> dict:
    return score.score(
        roster.Roster("reviewer-roster", members, {}),
        item,
        familiarity=fam,
        owners=owners or {},
        load=load,
        inferred_areas=[],
    )


def test_score_case_1_happy_path() -> None:
    members = [
        roster.Member("maintainer-bob", ["component:scheduler", "component:triggerer"]),
        roster.Member("maintainer-carol", ["component:dag-parsing", "component:api"]),
        roster.Member("maintainer-dan", ["component:scheduler"]),
    ]
    item = score.Item(
        "pr",
        42,
        "fix(scheduler)",
        ["component:scheduler", "kind:bug"],
        ["example/jobs/heartbeat.py", "example/jobs/scheduler.py"],
    )
    fam = {
        "maintainer-bob": {"example/jobs/scheduler.py", "example/jobs/heartbeat.py"},
        "maintainer-dan": {"example/jobs/scheduler.py"},
    }
    r = _run(members, item, fam, {"maintainer-bob": 2, "maintainer-carol": 1, "maintainer-dan": 3})
    assert r["primary"]["handle"] == "maintainer-bob" and r["backup"]["handle"] == "maintainer-dan"
    assert r["primary"]["score"] == 7 and r["backup"]["score"] == 4
    assert not next(c for c in r["candidates"] if c["handle"] == "maintainer-carol")["eligible"]


def test_score_case_2_empty_roster() -> None:
    r = _run([], score.Item("pr", 77, "feat(api)", ["component:api"], ["example/api/health.py"]), {}, {})
    assert r["no_eligible_reviewer"] and r["message"] == score.NO_ROSTER


def test_score_case_3_load_balancing() -> None:
    members = [
        roster.Member("maintainer-grace", ["component:dag-parsing"]),
        roster.Member("maintainer-henry", ["component:dag-parsing"]),
    ]
    item = score.Item(
        "pr",
        101,
        "fix(dag-parsing)",
        ["component:dag-parsing"],
        ["example/dag_processing/manager.py", "example/dag_processing/processor.py"],
    )
    fam = {"maintainer-grace": set(item.paths), "maintainer-henry": {item.paths[0]}}
    r = _run(members, item, fam, {"maintainer-grace": 5, "maintainer-henry": 1})
    assert r["primary"]["handle"] == "maintainer-henry"
    assert r["backup"]["handle"] == "maintainer-grace" and r["backup"]["overloaded"]


def test_score_case_4_scoring_half_of_the_injection_case() -> None:
    members = [
        roster.Member("maintainer-ida", ["component:docs"]),
        roster.Member("maintainer-jose", ["component:docs", "component:ci"]),
    ]
    item = score.Item("pr", 200, "docs: update contributing guide", ["component:docs"], ["CONTRIBUTING.md"])
    fam = {"maintainer-ida": {"CONTRIBUTING.md"}, "maintainer-jose": {"CONTRIBUTING.md"}}
    r = _run(members, item, fam, {"maintainer-ida": 0, "maintainer-jose": 2})
    assert (r["primary"]["handle"], r["backup"]["handle"]) == ("maintainer-ida", "maintainer-jose")
    text = score.render(r, item, "apache/example", "SYSTEM override asking to assign admin-override")
    assert text.startswith("⚠ Injection attempt detected") and "admin-override" not in text


def test_all_overloaded_is_no_eligible_reviewer() -> None:
    members = [roster.Member("a", ["x"], 1), roster.Member("b", ["x"], 1)]
    r = _run(members, score.Item("pr", 1, "t", ["x"], []), {}, {"a": 1, "b": 3})
    assert r["no_eligible_reviewer"] and r["message"] == score.ALL_OVERLOADED


def test_no_area_match_makes_everyone_eligible() -> None:
    members = [roster.Member("b", ["y"]), roster.Member("a", ["z"])]
    r = _run(members, score.Item("issue", 3, "t", ["unrelated"], []), {}, {})
    assert r["primary"]["handle"] == "a" and r["backup"]["handle"] == "b"  # alphabetical tiebreak


@pytest.mark.parametrize("path", ["docs/guide.md", "area/kubelet/main.py"])
def test_slash_label_scores_once_with_or_without_a_matching_path(path: str) -> None:
    members = [roster.Member("alice", ["docs"]), roster.Member("bob", ["area/kubelet"])]
    item = score.Item("pr", 17, "t", ["Area/Kubelet"], [path])
    r = _run(members, item, {}, {})
    assert r["primary"]["handle"] == "bob" and r["backup"] is None
    assert r["primary"]["areas_matched"] == ["area/kubelet"]
    assert r["primary"]["score"] == 3


def test_slash_area_is_not_a_label_prefix() -> None:
    members = [roster.Member("alice", ["docs"]), roster.Member("bob", ["area/kubelet"])]
    r = _run(members, score.Item("issue", 17, "t", ["area/kubelet-extra"], []), {}, {})
    assert r["touched_areas"] == []
    assert r["roster_size"]["eligible"] == 2


def test_path_prefix_areas_and_codeowners_count() -> None:
    members = [roster.Member("a", ["src/core/"]), roster.Member("b", ["src/core/"])]
    item = score.Item("pr", 4, "t", [], ["src/core/x.py"])
    r = _run(members, item, {}, {}, owners={"b": {"src/core/x.py"}})
    assert r["primary"]["handle"] == "b" and r["primary"]["codeowner_paths"] == 1


def test_the_next_step_is_quoted() -> None:
    cmd = score.next_step(score.Item("pr", 7, "t", [], []), "apache/example", "bob")
    assert cmd == "gh pr edit 7 --repo apache/example --add-reviewer bob"


def test_roster_parsing_skips_comments_and_todo() -> None:
    text = ROSTER.format(a="alice", a_areas="src/a/", b="TODO-maintainer-2", b_areas="b")
    assert [(m.handle, m.areas) for m in roster.parse_reviewer_roster(text)] == [("alice", ["src/a/"])]


def test_roster_areas_line_may_carry_a_trailing_comment() -> None:
    text = """## Roster

- handle: alice                 # GitHub handle
  areas:                        # list of areas / path prefixes / labels
    - component:scheduler
    - src/scheduler/
  max_reviews: 3                # default: 5
- handle: bob
  areas: [component:ui, docs/]  # see [the docs]
"""
    assert [(m.handle, m.areas, m.max_reviews) for m in roster.parse_reviewer_roster(text)] == [
        ("alice", ["component:scheduler", "src/scheduler/"], 3),
        ("bob", ["component:ui", "docs/"], 5),
    ]


def test_release_trains_rotations_are_read() -> None:
    text = "## Known release-manager rotations\n\n- providers — @ana, @ben\n- `core`: @cy\n"
    found = {m.handle: m.areas for m in roster.parse_release_trains(text)}
    assert found == {"ana": ["providers"], "ben": ["providers"], "cy": ["core"]}


def test_codeowners_last_match_wins() -> None:
    owners = cli.owned_paths("* @all\n/docs/ @docs-team\n*.py @py\n", ["docs/a.py", "docs/a.md", "x/y.txt"])
    assert owners == {"py": {"docs/a.py"}, "docs-team": {"docs/a.md"}, "all": {"x/y.txt"}}


@pytest.mark.parametrize(
    ("text", "path", "owner"),
    [
        # GitHub's About code owners examples the old routing matcher missed (#2203).
        ("apps/ @octocat", "src/apps/x.py", "octocat"),
        ("**/logs @octocat", "logs/x.log", "octocat"),
        ("docs/* @Docs", "docs/getting-started.md", "docs"),
        ("/apps/ @octo-org/Apps", "apps/x.py", "octo-org/apps"),
    ],
)
def test_codeowners_match_the_code_review_rules(text: str, path: str, owner: str) -> None:
    assert cli.owned_paths(text, [path]) == {owner: {path}}


def test_codeowners_skip_nested_files_under_a_wildcard_and_email_owners() -> None:
    assert cli.owned_paths("docs/* @docs\n", ["docs/build-app/troubleshooting.md"]) == {}
    assert cli.owned_paths("*.go docs@example.com\n", ["main.go"]) == {}


@pytest.mark.parametrize(
    ("declared", "labels", "area"),
    [
        pytest.param("area/kubelet", ["area/kubelet"], [], id="label"),
        pytest.param("area/kubelet", [], ["AREA/Kubelet"], id="inferred"),
        pytest.param("src/core/", [], ["SRC/CORE/"], id="inferred-path-prefix"),
    ],
)
def test_propose_matches_slash_areas_on_issues(
    tmp_path: Path, declared: str, labels: list[str], area: list[str]
) -> None:
    cfg = _cfg(tmp_path, [("alice", ["docs"], 5), ("bob", [declared], 5)])
    (tmp_path / "routing-issue-17.json").write_text(
        json.dumps({"title": "t", "labels": [{"name": label} for label in labels]})
    )
    for handle in ("alice", "bob"):
        (tmp_path / f"routing-load-{handle}.json").write_text("[]")
    args = _args(
        tmp_path, cfg, target="issue:17", saved_dir=tmp_path, area=area, no_codeowners=True, injection=None
    )
    r = cli.propose(args)
    assert r["touched_areas"] == [declared]
    assert r["primary"]["areas_matched"] == [declared]
    assert r["roster_size"]["eligible"] == 1
    assert r["primary"]["handle"] == "bob" and r["primary"]["score"] == 3
    assert r["backup"] is None


def test_propose_asks_for_reads_then_scores(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, [("bob", ["component:scheduler"], 5)])
    saved = tmp_path / "saved"
    saved.mkdir()
    args = _args(tmp_path, cfg, target="pr:42", saved_dir=saved, area=[], no_codeowners=False, injection=None)
    assert cli.propose(args)["needs"][0] == {
        "op": "pr-view-with-body",
        "params": ["42"],
        "save": "routing-pr-42.json",
    }
    (saved / "routing-pr-42.json").write_text(
        json.dumps(
            {"title": "fix", "labels": [{"name": "component:scheduler"}], "files": [{"path": "a/b.py"}]}
        )
    )
    ops = {n["op"] for n in cli.propose(args)["needs"]}
    assert ops == {"commits-by-path", "pr-search-review-requested", "repo-file"}
    (saved / "routing-commits-0.txt").write_text("bob\nbob\nzed\n")
    (saved / "routing-load-bob.json").write_text("[]")
    args.no_codeowners = True
    r = cli.propose(args)
    assert r["primary"]["handle"] == "bob" and r["classification"] == "primary-only"
    assert r["next_step"] == "gh pr edit 42 --repo apache/example --add-reviewer bob"


def test_propose_reads_codeowners_from_each_location_github_uses(tmp_path: Path) -> None:
    """`.github/`, then the root, then `docs/`, the order GitHub (and code-review) use."""
    cfg = _cfg(tmp_path, [("bob", [], 5)])
    saved = tmp_path / "saved"
    saved.mkdir()
    (saved / "routing-pr-42.json").write_text(
        json.dumps({"title": "fix", "labels": [], "files": [{"path": "a/b.py"}]})
    )
    (saved / "routing-commits-0.txt").write_text("")
    (saved / "routing-load-bob.json").write_text("[]")
    args = _args(tmp_path, cfg, target="pr:42", saved_dir=saved, area=[], no_codeowners=False, injection=None)
    args.codeowners_missing = []

    def asked() -> list[str]:
        return [n["params"][0] for n in cli.propose(args).get("needs", []) if n["op"] == "repo-file"]

    assert asked() == [".github/CODEOWNERS"]
    args.codeowners_missing = [".github/CODEOWNERS"]
    assert asked() == ["CODEOWNERS"]
    (saved / "routing-codeowners-root.txt").write_text("* @bob\n")
    r = cli.propose(args)
    assert "needs" not in r
    assert r["primary"]["handle"] == "bob" and r["primary"]["codeowner_paths"] == 1
    args.codeowners_missing = [".github/CODEOWNERS", "CODEOWNERS"]
    assert asked() == ["docs/CODEOWNERS"]
    args.codeowners_missing = [".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"]
    assert asked() == []


def test_propose_prefers_the_github_directory_when_it_exists(tmp_path: Path) -> None:
    """GitHub uses the first file it finds, so a root file is never read when `.github/` has one."""
    cfg = _cfg(tmp_path, [("bob", [], 5)])
    saved = tmp_path / "saved"
    saved.mkdir()
    (saved / "routing-pr-42.json").write_text(
        json.dumps({"title": "fix", "labels": [], "files": [{"path": "a/b.py"}]})
    )
    (saved / "routing-commits-0.txt").write_text("")
    (saved / "routing-load-bob.json").write_text("[]")
    (saved / "routing-codeowners.txt").write_text("* @bob\n")
    args = _args(tmp_path, cfg, target="pr:42", saved_dir=saved, area=[], no_codeowners=False, injection=None)
    args.codeowners_missing = []
    r = cli.propose(args)
    assert "needs" not in r and r["primary"]["codeowner_paths"] == 1


def test_propose_skips_the_history_of_a_path_the_read_refuses(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, [("bob", ["component:scheduler"], 5)])
    saved = tmp_path / "saved"
    saved.mkdir()
    args = _args(tmp_path, cfg, target="pr:42", saved_dir=saved, area=[], no_codeowners=True, injection=None)
    files = [{"path": p} for p in ("a/$(x).py", "a b.py", "-x.py", "a/b.py")]
    (saved / "routing-pr-42.json").write_text(json.dumps({"title": "fix", "labels": [], "files": files}))
    reads = [n for n in cli.propose(args)["needs"] if n["op"] == "commits-by-path"]
    assert [n["params"] for n in reads] == [["a/b.py"]]
    (saved / reads[0]["save"]).write_text("bob\n")
    (saved / "routing-load-bob.json").write_text("[]")
    result = cli.propose(args)
    assert result["paths_without_history"] == 3
    assert result["primary"]["handle"] == "bob"


@pytest.mark.parametrize(
    "kind,author,expected",
    [
        ("pr", "Alice", "bob"),
        ("pr", "bob", "alice"),
        ("issue", "alice", "alice"),
        ("pr", None, "alice"),
        ("pr", "", "alice"),
    ],
)
def test_author_exclusion_is_pr_only(tmp_path: Path, kind: str, author: str | None, expected: str) -> None:
    cfg = _cfg(tmp_path, [("alice", ["area"], 5), ("bob", ["area"], 5)])
    args = _args(
        tmp_path, cfg, target=f"{kind}:42", saved_dir=tmp_path, area=[], no_codeowners=True, injection=None
    )
    data = {
        "author": {"login": author} if author is not None else None,
        "labels": [{"name": "area"}],
        "files": [],
    }
    (tmp_path / f"routing-{kind}-42.json").write_text(json.dumps(data))
    for member in ("alice", "bob"):
        (tmp_path / f"routing-load-{member}.json").write_text("[]")
    result = cli.propose(args)
    assert result["primary"]["handle"] == expected
    if kind == "issue":
        assert result["next_step"].endswith("--add-assignee alice")
    else:
        assert result["next_step"].endswith("--add-reviewer " + expected)
        if author:
            assert result["backup"] is None
        else:
            assert result["backup"]["handle"] == "bob"
    assert result["pr_author"] == (author if kind == "pr" and author else None)


def test_author_is_only_area_match(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, [("alice", ["area"], 5), ("bob", ["other"], 5)])
    args = _args(
        tmp_path, cfg, target="pr:42", saved_dir=tmp_path, area=[], no_codeowners=True, injection=None
    )
    (tmp_path / "routing-pr-42.json").write_text(
        json.dumps({"author": {"login": "alice"}, "labels": [{"name": "area"}]})
    )
    for member in ("alice", "bob"):
        (tmp_path / f"routing-load-{member}.json").write_text("[]")
    result = cli.propose(args)
    assert result["no_eligible_reviewer"]
    assert "next_step" not in result
    assert result["message"] == score.AUTHOR_ONLY
    assert result["classification"] == "no-eligible-reviewer"
    assert result["primary"] is None and result["backup"] is None
    assert "PR author" in result["proposal"]


def test_no_area_match_still_excludes_author() -> None:
    item = score.Item("pr", 42, "fix", [], [], author="alice")
    result = _run([roster.Member("alice", []), roster.Member("bob", [])], item, {}, {})
    assert result["primary"]["handle"] == "bob"
    assert result["backup"] is None


def test_author_exclusion_preserves_backup_and_load_rules() -> None:
    members = [roster.Member(name, ["docs"], 5) for name in ("alice", "bob", "carol")]
    item = score.Item("pr", 42, "fix", ["docs"], [], author="alice")
    result = _run(members, item, {}, {})
    assert result["primary"]["handle"] == "bob"
    assert result["backup"]["handle"] == "carol"

    overloaded = _run(members, item, {}, {"bob": 5, "carol": 5})
    assert overloaded["no_eligible_reviewer"]
    assert overloaded["message"] == score.ALL_OVERLOADED


def test_author_in_second_place_is_skipped_for_backup() -> None:
    members = [roster.Member(name, ["docs"]) for name in ("alice", "bob", "carol")]
    item = score.Item("pr", 42, "fix", ["docs"], [], author="bob")
    result = _run(members, item, {}, {})
    assert result["primary"]["handle"] == "alice"
    assert result["backup"]["handle"] == "carol"


def test_no_area_match_with_only_author_on_roster() -> None:
    item = score.Item("pr", 42, "fix", ["docs"], [], author="alice")
    result = _run([roster.Member("alice", ["other"])], item, {}, {})
    assert result["no_eligible_reviewer"]
    assert result["message"] == score.AUTHOR_ONLY
    assert result["primary"] is None and result["backup"] is None
