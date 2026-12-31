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

"""Tests for the file recipes of the hardening apply step, against the fixture repositories."""

import dataclasses
import json
import os
import re
from pathlib import Path

import pytest

from repo_hardening import ASF_WORDING, measures
from repo_hardening.apply_files import (
    ASF_RECIPES,
    CANCEL_WORKFLOW,
    EXIT_NEEDS,
    ORDER,
    RECIPES,
    Edit,
    Params,
    apply_edits,
    block_end,
    env_name,
    parse_ls_remote,
    plan,
    resolve_ref,
    run,
    safe_write,
    select,
)
from repo_hardening.checks_files import run_checks
from repo_hardening.selection import applicable

ALL = measures()
SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"
OTHER = "da24556b548a50705dd671f47852072ea4c105d9"
DIGEST = "sha256:" + "a" * 64
ACTIONS = (
    "actions/checkout",
    "actions/cache",
    "some-org/upload-action",
    "aws-actions/configure-aws-credentials",
)
#: Recipe measures whose file check also reads what no file recipe changes, and the one item left.
LEFT_BY_HAND = {
    "H-WF-02": "download without a checksum check",
    "H-WF-15": "unpinned pip install requests",
}


def selection(profile: str) -> dict:
    return {"profile": profile, "catalogue_version": "1", "measures": applicable(ALL, profile)}


def checked(repo: Path, profile: str) -> dict[str, dict]:
    return {r["id"]: r for r in run_checks(selection(profile), repo)["results"]}


def write_summary(path: Path, repo: Path, profile: str) -> Path:
    results = list(checked(repo, profile).values())
    path.write_text(json.dumps({"schema": 1, "profile": profile, "results": results}), encoding="utf-8")
    return path


def write_refs(directory: Path) -> Path:
    directory.mkdir(exist_ok=True)
    for name in ACTIONS:
        (directory / (name.replace("/", "__") + ".txt")).write_text(
            f"{SHA}\trefs/heads/main\n{SHA}\trefs/tags/v4\n{SHA}\trefs/tags/v4.2.2\n"
            f"{OTHER}\trefs/tags/v1\n{OTHER}\trefs/tags/v1.0.3\n",
            encoding="utf-8",
        )
    return directory


def params(profile: str, refs: Path | None = None, **extra) -> Params:
    base = Params(
        profile=profile,
        repository="example/project",
        contact="security@example.org",
        refs_dir=refs,
        image_digests={"python:3.14": DIGEST},
    )
    return dataclasses.replace(base, **extra)


def apply(repo: Path, chosen, prm: Params) -> dict[str, tuple]:
    tree, _outcomes = plan(repo, list(chosen), prm)
    changed = tree.changed()
    for rel, (_before, after) in changed.items():
        safe_write(repo, rel, after)
    return changed


def passes(result: dict) -> bool:
    return result["status"] == "PASS" or (
        result["status"] == "UNKNOWN" and result["evidence"].startswith("file part passes")
    )


# -- the weak fixture comes out passing ---------------------------------------------------


@pytest.fixture
def weak_applied(fixture_repo, tmp_path):
    repo = fixture_repo("weak")
    before = {p: p.read_text(encoding="utf-8") for p in repo.rglob("*") if p.is_file()}
    refs = write_refs(tmp_path / "refs")
    chosen = [m for m in ORDER if checked(repo, "asf").get(m, {}).get("status") == "GAP"]
    changed = apply(repo, chosen, params("asf", refs))
    return repo, refs, chosen, changed, before


def test_weak_fixture_has_a_gap_for_every_recipe(fixture_repo):
    results = checked(fixture_repo("weak"), "asf")
    assert {m for m in RECIPES if results[m]["status"] == "GAP"} == set(RECIPES)


@pytest.mark.parametrize("measure_id", sorted(RECIPES))
def test_weak_fixture_passes_the_matching_check_after_apply(weak_applied, measure_id):
    repo = weak_applied[0]
    result = checked(repo, "asf")[measure_id]
    if measure_id in LEFT_BY_HAND:
        assert result["status"] == "GAP"
        assert result["evidence"].endswith(LEFT_BY_HAND[measure_id]), result
    else:
        assert passes(result), result


def test_applying_twice_changes_nothing(weak_applied):
    repo, refs, chosen, changed, _before = weak_applied
    assert changed
    tree, _ = plan(repo, chosen, params("asf", refs))
    assert tree.changed() == {}


def test_unrelated_lines_are_kept(weak_applied):
    _repo, _refs, _chosen, changed, before = weak_applied
    removable = re.compile(
        r"uses: |container: |pull_request_target|contents: write|id-token: write|echo \"\$\{\{"
        r"|insecure-external-code-execution|bypass_teams"
    )
    for rel, (old, new) in changed.items():
        if old is None:
            continue
        kept = new.split("\n")
        position = 0
        for line in old.split("\n"):
            if line in kept[position:]:
                position = kept.index(line, position) + 1
            else:
                assert removable.search(line), f"{rel}: line dropped: {line!r}"
    assert before  # the fixture was read before the edits


def test_new_files_are_the_expected_ones(weak_applied):
    changed = weak_applied[3]
    created = sorted(rel for rel, (old, _new) in changed.items() if old is None)
    assert created == [CANCEL_WORKFLOW, ".pre-commit-config.yaml"]


def test_generated_workflow_never_uses_the_target_trigger(weak_applied):
    repo = weak_applied[0]
    for path in (repo / ".github" / "workflows").iterdir():
        assert "pull_request_target" not in path.read_text(encoding="utf-8")


def test_hardened_fixture_is_left_as_it_is(fixture_repo, tmp_path):
    repo = fixture_repo("hardened")
    tree, outcomes = plan(repo, list(ORDER), params("asf", write_refs(tmp_path / "refs")))
    assert tree.changed() == {}
    assert not [need for o in outcomes for need in o.needs]


# -- profiles ------------------------------------------------------------------------------


def test_asf_recipes_are_refused_outside_asf():
    summary = {"profile": "self-admin", "results": [{"id": m, "status": "GAP"} for m in RECIPES]}
    chosen, problems = select(summary, [])
    assert not set(chosen) & set(ASF_RECIPES)
    _, problems = select(summary, ["H-ASF-01"])
    assert problems == ["H-ASF-01: applies only under the asf profile"]
    _, problems = select(summary, ["H-BR-01"])
    assert problems == ["H-BR-01: no file recipe"]


def test_selection_takes_gaps_with_a_recipe_in_order():
    summary = {
        "profile": "asf",
        "results": [
            {"id": "H-BR-06", "status": "GAP"},
            {"id": "H-WF-04", "status": "GAP"},
            {"id": "H-WF-05", "status": "UNKNOWN"},
            {"id": "H-BR-01", "status": "GAP"},
        ],
    }
    assert select(summary, []) == (["H-WF-04", "H-BR-06"], [])
    assert select(summary, ["H-WF-05"]) == (["H-WF-05"], [])


def test_generic_profile_never_touches_asf_yaml(fixture_repo, tmp_path):
    repo = fixture_repo("generic")
    asf_before = (repo / ".asf.yaml").read_text(encoding="utf-8")
    chosen = [m for m in ORDER if m not in ASF_RECIPES]
    tree, outcomes = plan(
        repo, chosen, params("self-admin", write_refs(tmp_path / "refs"), owners=["@example/x"])
    )
    assert ".asf.yaml" not in tree.changed()
    text = json.dumps([o.__dict__ for o in outcomes])
    for term, pattern in ASF_WORDING:
        assert not pattern.search(text), term
    for rel, (_old, new) in tree.changed().items():
        if rel.endswith("CODEOWNERS"):
            assert ".asf.yaml" not in new
    assert (repo / ".asf.yaml").read_text(encoding="utf-8") == asf_before


# -- the command ------------------------------------------------------------------------------


def test_command_writes_diff_drafts_and_files(fixture_repo, tmp_path):
    repo = fixture_repo("weak")
    summary = write_summary(tmp_path / "summary.json", repo, "asf")
    refs = write_refs(tmp_path / "refs")
    argv = [
        "--summary", str(summary), "--repo", str(repo), "--repository", "example/project",
        "--refs-dir", str(refs), "--image-digest", f"python:3.14={DIGEST}",
        "--contact", "security@example.org", "--diff", str(tmp_path / "diff"),
        "--drafts-dir", str(tmp_path / "drafts"),
    ]  # fmt: skip
    result, code = run(argv)
    assert code == 0, result
    assert result["written"] is False
    assert result["asf_yaml_changed"] is True
    assert "oidc_subject" in (repo / ".asf.yaml").read_text(encoding="utf-8")
    diff = (tmp_path / "diff").read_text(encoding="utf-8")
    # github.oidc_subject is a working .asf.yaml setting; no recipe removes it.
    assert "oidc_subject" not in diff
    paths = (tmp_path / "drafts" / "paths.txt").read_text(encoding="utf-8").split()
    assert paths == result["files"]
    body = (tmp_path / "drafts" / "pr-body.md").read_text(encoding="utf-8")
    assert "Error while running github feature" in body
    assert "commits@" in body
    message = (tmp_path / "drafts" / "commit-message.txt").read_text(encoding="utf-8")
    assert message.splitlines()[0] == result["pr_title"]

    result, code = run([*argv, "--write"])
    assert code == 0 and result["written"] is True
    assert "oidc_subject" in (repo / ".asf.yaml").read_text(encoding="utf-8")
    result, code = run([*argv, "--write"])
    assert code == 0 and result["files"] == [] and result["written"] is False


def test_drafts_carry_no_asf_wording_outside_asf(fixture_repo, tmp_path):
    repo = fixture_repo("weak")
    (repo / ".asf.yaml").unlink()
    summary = write_summary(tmp_path / "summary.json", repo, "delegated")
    argv = ["--summary", str(summary), "--repo", str(repo), "--repository", "example/project",
            "--refs-dir", str(write_refs(tmp_path / "refs")), "--drafts-dir", str(tmp_path / "d")]  # fmt: skip
    _result, code = run(argv)
    assert code == 0
    body = (tmp_path / "d" / "pr-body.md").read_text(encoding="utf-8")
    for term, pattern in ASF_WORDING:
        assert not pattern.search(body), term


def test_command_names_the_refs_it_needs_and_writes_nothing(fixture_repo, tmp_path):
    repo = fixture_repo("weak")
    summary = write_summary(tmp_path / "summary.json", repo, "asf")
    before = (repo / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    result, code = run(["--summary", str(summary), "--repo", str(repo), "--repository", "example/project",
                        "--measure", "H-WF-02", "--refs-dir", str(tmp_path / "none"), "--write"])  # fmt: skip
    assert code == EXIT_NEEDS
    assert [n["repository"] for n in result["needs"]] == sorted(ACTIONS)
    need = result["needs"][0]
    assert need["save"] == "actions__cache.txt"
    assert need["command"] == [
        "git",
        "ls-remote",
        "--heads",
        "--tags",
        "https://github.com/actions/cache.git",
    ]
    assert (repo / ".github/workflows/ci.yml").read_text(encoding="utf-8") == before


def test_no_resolve_leaves_unresolved_refs_by_hand(fixture_repo, tmp_path):
    repo = fixture_repo("weak")
    summary = write_summary(tmp_path / "summary.json", repo, "asf")
    result, code = run(
        ["--summary", str(summary), "--repo", str(repo), "--measure", "H-WF-02", "--no-resolve"]
    )
    assert code == 0
    manual = result["measures"][0]["manual"]
    assert any("actions/checkout@v4 not resolved" in item for item in manual)
    assert any("python:3.14 needs a digest" in item for item in manual)


@pytest.mark.parametrize(
    ("argv", "error", "exit_code"),
    [
        (["--repository", "not a repo"], "--repository", 2),
        (["--repository", "apache/airflow\n"], "--repository", 2),
        (["--image-digest", "python:3.14=latest"], "--image-digest", 2),
        (["--owners", "maintainers"], "--owners", 2),
        (["--owners", "@ok @org/team/extra"], "--owners", 2),
        (["--owners", "user@localhost"], "--owners", 2),
        (["--owners", "@ok #comment"], "--owners", 2),
        (["--owners", "@\u00e9vil"], "--owners", 2),
        (["--response-days", "0"], "--response-days", 2),
        (["--measure", "H-ASF-01"], "asf profile", 1),
    ],
)
def test_command_refuses_bad_input(fixture_repo, tmp_path, argv, error, exit_code):
    repo = fixture_repo("weak")
    summary = write_summary(tmp_path / "summary.json", repo, "self-admin")
    result, code = run(["--summary", str(summary), "--repo", str(repo), *argv])
    assert code == exit_code and error in result["error"]


def test_command_refuses_an_unreadable_summary(tmp_path):
    (tmp_path / "s.json").write_text("{", encoding="utf-8")
    result, code = run(["--summary", str(tmp_path / "s.json"), "--repo", str(tmp_path)])
    assert code == 1 and "summary" in result["error"]


# -- single recipes on small checkouts -------------------------------------------------------


def make(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "repo"
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    root.mkdir(exist_ok=True)
    return root


def one(tmp_path: Path, files: dict[str, str], measure: str, **extra) -> tuple[dict[str, str], list, Path]:
    root = make(tmp_path, files)
    tree, outcomes = plan(root, [measure], params(extra.pop("profile", "self-admin"), **extra))
    return {rel: new for rel, (_old, new) in tree.changed().items()}, outcomes, root


WF = ".github/workflows/w.yml"


def test_crlf_files_get_the_same_edits_and_stay_crlf(fixture_repo, tmp_path):
    repo = fixture_repo("weak")
    refs = write_refs(tmp_path / "refs")
    lf = {p: p.read_bytes().replace(b"\r\n", b"\n") for p in repo.rglob("*") if p.is_file()}
    after = []
    for ending in (b"\n", b"\r\n"):
        for path, data in lf.items():
            path.write_bytes(data.replace(b"\n", ending))
        changed = apply(repo, ORDER, params("asf", refs))
        after.append({rel: (repo / rel).read_bytes() for rel in changed})
        for rel, (before, _new) in changed.items():
            if before is None:
                (repo / rel).unlink()
    expected = {
        rel: data.replace(b"\n", b"\r\n") if repo / rel in lf else data for rel, data in after[0].items()
    }
    assert after[1] == expected


def test_mixed_line_endings_are_kept(tmp_path):
    root = make(tmp_path, {WF: ""})
    (root / WF).write_bytes(b"on: push\r\njobs:\n  a:\r\n    runs-on: x\n")
    apply(root, ["H-WF-01"], params("self-admin"))
    assert (root / WF).read_bytes() == (
        b"on: push\r\npermissions:\n  contents: read\njobs:\n  a:\r\n    runs-on: x\n"
    )


def test_diff_file_has_the_line_endings_of_the_files(tmp_path):
    root = make(tmp_path, {WF: ""})
    (root / WF).write_bytes(b"on: push\r\njobs:\r\n  a:\r\n    runs-on: x\r\n")
    summary = write_summary(tmp_path / "s.json", root, "self-admin")
    _result, code = run(
        [
            "--summary",
            str(summary),
            "--repo",
            str(root),
            "--measure",
            "H-WF-01",
            "--diff",
            str(tmp_path / "d"),
        ]
    )
    assert code == 0
    assert (tmp_path / "d").read_bytes() == (
        f"--- a/{WF}\n+++ b/{WF}\n@@ -1,4 +1,6 @@\n on: push\r\n+permissions:\r\n+  contents: read\r\n"
        " jobs:\r\n   a:\r\n     runs-on: x\r\n"
    ).encode()


def test_permissions_keep_an_inline_value_per_job(tmp_path):
    text = "on: push\npermissions: write-all\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps: []\n"
    out, _, _ = one(tmp_path, {WF: text}, "H-WF-01")
    assert out[WF] == (
        "on: push\npermissions:\n  contents: read\njobs:\n  a:\n    permissions: write-all\n"
        "    runs-on: ubuntu-24.04\n    steps: []\n"
    )


def test_permissions_leave_a_job_with_its_own_block(tmp_path):
    text = (
        "on: push\npermissions:\n  contents: write\njobs:\n  a:\n    permissions:\n      contents: read\n"
        "    runs-on: x\n"
    )
    out, _, _ = one(tmp_path, {WF: text}, "H-WF-01")
    assert (
        out[WF]
        == "on: push\npermissions:\n  contents: read\njobs:\n  a:\n    permissions:\n      contents: read\n    runs-on: x\n"
    )


def test_target_trigger_alone_becomes_pull_request(tmp_path):
    for on, expected in (
        ("on: pull_request_target\n", "on: pull_request\n"),
        ("on: [push, pull_request_target]\n", "on: [push, pull_request]\n"),
        ("on: [pull_request, pull_request_target]\n", "on: [pull_request]\n"),
        ("on:\n  pull_request_target:\n    types: [opened]\n", "on:\n  pull_request:\n    types: [opened]\n"),
        ("on:\n  - push\n  - pull_request_target\n", "on:\n  - push\n  - pull_request\n"),
    ):
        text = on + "jobs:\n  a:\n    runs-on: x\n"
        out, _, _ = one(tmp_path / str(abs(hash(on))), {WF: text}, "H-WF-04")
        assert out[WF] == expected + "jobs:\n  a:\n    runs-on: x\n"


def test_event_values_move_to_env_per_shell(tmp_path):
    text = (
        "on: issues\njobs:\n  a:\n    runs-on: x\n    steps:\n"
        '      - run: |\n          echo "${{ github.event.issue.title }}"\n'
        '          echo "${{ github.event.issue.number }}"\n'
        "        env:\n          OTHER: one\n"
        '      - shell: pwsh\n        run: Write-Output "${{ github.head_ref }}"\n'
        "      - uses: actions/github-script@" + SHA + "  # v7\n        with:\n"
        '          script: console.log("${{ github.event.comment.body }}")\n'
        '      - shell: python\n        run: print("${{ github.event.issue.body }}")\n'
    )
    out, outcomes, _ = one(tmp_path, {WF: text}, "H-WF-04")
    new = out[WF]
    assert 'echo "${ISSUE_TITLE}"' in new
    assert "          ISSUE_TITLE: ${{ github.event.issue.title }}\n          OTHER: one" in new
    assert "${{ github.event.issue.number }}" in new  # a number is left in place
    assert 'Write-Output "$env:HEAD_REF"' in new
    assert 'console.log("process.env.COMMENT_BODY")' in new
    assert any("github.event.issue.body" in m for m in outcomes[0].manual)
    assert 'print("${{ github.event.issue.body }}")' in new


def test_fork_guard_joins_an_existing_condition(tmp_path):
    text = (
        "on: pull_request\njobs:\n  a:\n    if: ${{ always() }}\n    runs-on: x\n"
        "  b:\n    if: |\n      always()\n    runs-on: x\n"
    )
    out, outcomes, _ = one(tmp_path, {WF: text}, "H-WF-05")
    assert "    if: (always()) && github.repository == 'example/project' && (" in out[WF]
    assert any("job b" in m for m in outcomes[0].manual)
    assert CANCEL_WORKFLOW in out


def test_fork_guard_needs_the_repository(tmp_path):
    out, outcomes, _ = one(tmp_path, {WF: "on: pull_request\njobs: {}\n"}, "H-WF-05", repository="")
    assert out == {}
    assert outcomes[0].manual == ["fork guards need the repository as owner/name (--repository)"]


def test_pinning_skips_references_it_cannot_name(tmp_path):
    text = (
        "on: push\njobs:\n  a:\n    uses: org/repo/.github/workflows/x.yml@v1\n"
        '  b:\n    runs-on: x\n    steps:\n      - uses: "bad owner/x@v1"\n      - uses: ./local\n'
    )
    refs = tmp_path / "refs"
    refs.mkdir()
    (refs / "org__repo.txt").write_text(
        f"{OTHER}\trefs/tags/v1\n{SHA}\trefs/tags/v1.2.0\n{SHA}\trefs/tags/v1^{{}}\n"
    )
    out, outcomes, _ = one(tmp_path, {WF: text}, "H-WF-02", refs_dir=refs)
    assert f"    uses: org/repo/.github/workflows/x.yml@{SHA}  # v1.2.0\n" in out[WF]
    assert "uses: ./local" in out[WF]
    assert any("this recipe" in m for m in outcomes[0].manual)


def test_checkout_option_added_to_an_existing_with(tmp_path):
    text = (
        "on: push\njobs:\n  a:\n    runs-on: x\n    steps:\n"
        "      - uses: actions/checkout@v4\n        with:\n          persist-credentials: true\n"
        "      - uses: actions/checkout@v4\n        with: {fetch-depth: 0}\n"
    )
    out, outcomes, _ = one(tmp_path, {WF: text}, "H-WF-03")
    assert "          persist-credentials: false\n" in out[WF]
    assert "persist-credentials: true" not in out[WF]
    assert any("not a block mapping" in m for m in outcomes[0].manual)


def test_dependabot_created_when_missing(tmp_path):
    files = {
        WF: "on: push\njobs: {}\n",
        "web/package.json": "{}",
        "uv.lock": "",
        "pyproject.toml": "[project]\n",
    }
    out, _, root = one(tmp_path, files, "H-DP-01")
    text = out[".github/dependabot.yml"]
    assert "  - package-ecosystem: github-actions\n" in text
    assert "  - package-ecosystem: uv\n" in text
    assert '  - package-ecosystem: npm\n    directory: "/web"' in text
    safe_write(root, ".github/dependabot.yml", text)
    assert passes(checked(root, "self-admin")["H-DP-01"])


def test_dependabot_fixes_cooldown_and_adds_one_group_kind(tmp_path):
    text = (
        "version: 2\nupdates:\n- package-ecosystem: github-actions\n  directory: /\n"
        "  cooldown:\n    default-days: 1\n  groups:\n    all:\n      patterns: ['*']\n"
    )
    out, _, root = one(tmp_path, {".github/dependabot.yml": text, WF: "on: push\njobs: {}\n"}, "H-DP-01")
    new = out[".github/dependabot.yml"]
    assert "    default-days: 5\n" in new
    assert "    github-actions-security:\n      applies-to: security-updates\n" in new
    assert "github-actions-versions" not in new
    safe_write(root, ".github/dependabot.yml", new)
    assert passes(checked(root, "self-admin")["H-DP-01"])


def test_codeowners_needs_owners_when_none_are_known(tmp_path):
    out, outcomes, _ = one(tmp_path, {WF: "on: push\njobs: {}\n"}, "H-BR-06")
    assert out == {}
    assert outcomes[0].manual == ["CODEOWNERS needs the owners to assign (--owners)"]


def test_codeowners_created_with_release_scripts(tmp_path):
    files = {WF: "on: push\njobs: {}\n", "dev/release/sign.sh": ""}
    out, _, _ = one(tmp_path, files, "H-BR-06", owners=["@example/maintainers"])
    assert out[".github/CODEOWNERS"].splitlines()[1:] == [
        "/.github/ @example/maintainers",
        "/dev/release/sign.sh @example/maintainers",
    ]


def test_security_md_created_with_the_private_form(tmp_path):
    out, _, root = one(tmp_path, {}, "H-CC-01", contact="")
    text = out["SECURITY.md"]
    assert "https://github.com/example/project/security/advisories/new" in text
    safe_write(root, "SECURITY.md", text)
    assert passes(checked(root, "self-admin")["H-CC-01"])


def test_security_md_needs_a_contact(tmp_path):
    out, outcomes, _ = one(tmp_path, {"SECURITY.md": "# S\n"}, "H-CC-01", contact="", repository="")
    assert out == {}
    assert outcomes[0].manual


def test_team_actors_and_reviewers_removed(tmp_path):
    text = (
        "github:\n  rulesets:\n    - name: main\n      bypass_actors:\n        - actor_id: 7\n"
        "          actor_type: Team\n          bypass_mode: always\n        - actor_id: 4\n"
        "          actor_type: RepositoryRole\n          bypass_mode: always\n"
        "  environments:\n    release:\n      required_reviewers:\n        - type: Team\n          id: x\n"
        "        - type: User\n          id: someone\n"
    )
    files = {
        ".asf.yaml": text,
        ".pre-commit-config.yaml": "repos:\n- repo: https://x/y\n  rev: v1\n  hooks:\n  - id: z\n",
    }
    out, _, root = one(tmp_path, files, "H-ASF-01", profile="asf")
    new = out[".asf.yaml"]
    assert "Team" not in new
    assert "actor_type: RepositoryRole" in new and "id: someone" in new
    hooks = out[".pre-commit-config.yaml"]
    assert hooks.startswith("repos:\n- repo: https://x/y\n  rev: v1\n  hooks:\n  - id: z\n- repo: local\n")
    for rel, value in out.items():
        safe_write(root, rel, value)
    assert passes(checked(root, "asf")["H-ASF-01"])


# -- helpers ------------------------------------------------------------------------------------


def test_ls_remote_prefers_the_peeled_commit():
    refs = parse_ls_remote(f"{OTHER}\trefs/tags/v2\n{SHA}\trefs/tags/v2^{{}}\nnot a line\n")
    assert refs == {"refs/tags/v2": SHA}


def test_resolve_ref_picks_the_most_specific_tag():
    refs = {
        "refs/tags/v4": SHA,
        "refs/tags/v4.2.2": SHA,
        "refs/tags/v4.10.0": OTHER,
        "refs/heads/main": OTHER,
    }
    assert resolve_ref(refs, "v4") == (SHA, "v4.2.2")
    assert resolve_ref(refs, "main") == (OTHER, "v4.10.0")
    assert resolve_ref(refs, SHA) == (SHA, "v4.2.2")
    assert resolve_ref(refs, "v9") is None
    assert resolve_ref({}, SHA) is None


def test_env_names():
    assert env_name("github.event.pull_request.title") == "PR_TITLE"
    assert env_name("github.head_ref") == "HEAD_REF"
    assert env_name("github.event.issue.body") == "ISSUE_BODY"


def test_block_end_includes_a_sequence_at_the_key_column():
    lines = ["a:", "- x", "- y", "b: 1"]
    assert block_end(lines, 0, 0) == 3
    assert block_end(lines, 1, 0, item=True) == 2


def test_edits_at_one_index_keep_their_order():
    assert apply_edits("a\nb", [Edit(1, 0, ["x"]), Edit(1, 0, ["y"])]) == "a\nx\ny\nb"


def test_safe_write_refuses_a_link(tmp_path):
    (tmp_path / "outside").mkdir()
    (tmp_path / "repo").mkdir()
    os.symlink(tmp_path / "outside", tmp_path / "repo" / ".github")
    with pytest.raises(ValueError, match="not a directory"):
        safe_write(tmp_path / "repo", ".github/CODEOWNERS", "x")
    os.symlink(tmp_path / "outside" / "f", tmp_path / "repo" / "SECURITY.md")
    with pytest.raises(ValueError, match="not a regular file"):
        safe_write(tmp_path / "repo", "SECURITY.md", "x")
    with pytest.raises(ValueError):
        safe_write(tmp_path / "repo", "../x", "x")
    assert not (tmp_path / "outside" / "CODEOWNERS").exists()


def test_cancel_workflow_cancels_every_run_not_from_this_repository(tmp_path):
    out, _, root = one(
        tmp_path,
        {WF: "on: pull_request\npermissions: {}\njobs:\n  a:\n    runs-on: ubuntu-24.04\n"},
        "H-WF-05",
    )
    text = out[CANCEL_WORKFLOW]
    assert "gh run list" not in text
    for status in ("action_required", "requested", "pending", "waiting", "queued", "in_progress"):
        assert status in text
    assert '(.head_repository.full_name // "(deleted)") != "example/project"' in text
    assert "\npermissions: {}\n" in text
    assert "    permissions:\n      actions: write\n" in text
    assert "workflow_dispatch:" in text and "group: cancel-fork-runs" in text
    assert "pull_request" not in text
    for rel, value in out.items():
        safe_write(root, rel, value)
    results = checked(root, "self-admin")
    for measure_id in ("H-WF-01", "H-WF-02", "H-WF-03", "H-WF-04", "H-WF-05", "H-WF-08", "H-WF-09"):
        assert passes(results[measure_id]), results[measure_id]


@pytest.mark.parametrize(
    "name",
    ["scripts/release x @evil.sh", "release#.sh", "dev/release/a*b", "release\\x.sh", "scripts/release.sh\n"],
)
def test_codeowners_never_takes_a_name_that_is_not_a_plain_path(tmp_path, name):
    files = {WF: "on: push\njobs: {}\n", name: "", "scripts/release.sh": ""}
    out, outcomes, _ = one(tmp_path, files, "H-BR-06", owners=["@example/maintainers"])
    text = out[".github/CODEOWNERS"]
    assert "/scripts/release.sh @example/maintainers" in text
    assert "evil" not in text and "#.sh" not in text and "a*b" not in text and "\\" not in text
    assert outcomes[0].manual == [
        f"CODEOWNERS: add an owner for {name!r} by hand; the name is not a plain path"
    ]


def test_codeowners_refuses_owners_read_from_the_file_that_are_not_owners(tmp_path):
    files = {WF: "on: push\njobs: {}\n", ".github/CODEOWNERS": "/src/ @ok evil;rm\n"}
    out, outcomes, _ = one(tmp_path, files, "H-BR-06")
    assert out == {}
    assert outcomes[0].manual == ["CODEOWNERS needs the owners to assign (--owners)"]


# -- release branches and the ASF allowlist -----------------------------------------------------

ALLOW = Path(__file__).parent / "fixtures" / "asf-allowlist" / "actions.yml"
LISTED = "1111111111111111111111111111111111111111"
NEWEST = "9" * 40


def _allow_params(refs: Path, text: str, **extra) -> Params:
    from repo_hardening import asf_allowlist

    return params("asf", refs, allowlist=asf_allowlist.load_allowlist(text), **extra)


def _refs_for(directory: Path, repository: str, body: str) -> Path:
    directory.mkdir(exist_ok=True)
    (directory / (repository.replace("/", "__") + ".txt")).write_text(body, encoding="utf-8")
    return directory


def test_dependabot_adds_target_branch_block(tmp_path):
    text = (
        "version: 2\nupdates:\n- package-ecosystem: github-actions\n  directory: /\n"
        "  cooldown:\n    default-days: 5\n  groups:\n    github-actions-versions:\n"
        "      applies-to: version-updates\n      patterns: ['*']\n"
        "    github-actions-security:\n      applies-to: security-updates\n      patterns: ['*']\n"
    )
    out, _, root = one(
        tmp_path,
        {".github/dependabot.yml": text, WF: "on: push\njobs: {}\n"},
        "H-DP-01",
        release_branches=("v1-test",),
    )
    new = out[".github/dependabot.yml"]
    assert new.startswith(text)
    assert '  target-branch: "v1-test"\n' in new
    safe_write(root, ".github/dependabot.yml", new)
    ctx_ok = run_checks(selection("self-admin"), root, {"v1-test": root})
    assert passes({r["id"]: r for r in ctx_ok["results"]}["H-DP-01"])
    # a second run finds the branch covered and changes nothing
    tree, _ = plan(root, ["H-DP-01"], params("self-admin", release_branches=("v1-test",)))
    assert tree.changed() == {}


def test_dependabot_not_on_release_branch(tmp_path):
    text = "version: 2\nupdates:\n- package-ecosystem: github-actions\n  directory: /\n"
    out, _, _ = one(
        tmp_path,
        {".github/dependabot.yml": text, WF: "on: push\njobs: {}\n"},
        "H-DP-01",
        branch="v1-test",
        release_branches=("v1-test",),
    )
    assert out == {}


def test_dependabot_reports_renovate_uncovered_branches(tmp_path):
    out, outcomes, _ = one(
        tmp_path,
        {"renovate.json": '{"baseBranchPatterns": ["main"]}', WF: "on: push\njobs: {}\n"},
        "H-DP-01",
        release_branches=("v1-test",),
    )
    assert ".github/dependabot.yml" not in out or "target-branch" not in out[".github/dependabot.yml"]
    assert any("Renovate does not update v1-test" in m for m in outcomes[0].manual)


def _pin_files(action: str) -> dict[str, str]:
    return {WF: f"on: push\njobs:\n  a:\n    runs-on: x\n    steps:\n      - uses: {action}@v1\n"}


def test_asf_pin_uses_listed_commit(tmp_path):
    refs = _refs_for(tmp_path / "refs", "star/plus-commits", f"{NEWEST}\trefs/tags/v3.0.0\n")
    tree, _ = plan(
        make(tmp_path, _pin_files("star/plus-commits")), ["H-WF-02"], _allow_params(refs, ALL_TEXT())
    )
    text = next(iter(tree.changed().values()))[1]
    # the newest tag is v3.0.0, but the allowlist lists v1.2.0 (open-ended) and v1.3.0 (expiring)
    assert f"star/plus-commits@{LISTED}  # v1.2.0\n" in text
    assert NEWEST not in text


def ALL_TEXT() -> str:
    return ALLOW.read_text(encoding="utf-8")


def test_asf_pin_needs_infra(tmp_path):
    refs = _refs_for(tmp_path / "refs", "star/only-action", f"{NEWEST}\trefs/tags/v3.0.0\n")
    prm = _allow_params(refs, ALL_TEXT())
    tree, outcomes = plan(make(tmp_path, _pin_files("star/only-action")), ["H-WF-02"], prm)
    text = next(iter(tree.changed().values()))[1]
    assert f"star/only-action@{NEWEST}  # v3.0.0" in text
    from repo_hardening.apply_files import drafts

    body = drafts(outcomes, list(tree.changed()), "asf")["pr_body"]
    assert "For Infra to list" in body and f"star/only-action@{NEWEST}" in body


def test_asf_pin_ungated_and_unlisted_keep_newest_tag(tmp_path):
    files = {
        WF: "on: push\njobs:\n  a:\n    runs-on: x\n    steps:\n"
        "      - uses: actions/checkout@v4\n      - uses: other/unlisted@v1\n"
    }
    refs = tmp_path / "refs"
    for name in ("actions/checkout", "other/unlisted"):
        _refs_for(refs, name, f"{SHA}\trefs/tags/v4\n{SHA}\trefs/tags/v4.2.2\n{SHA}\trefs/tags/v1\n")
    tree, outcomes = plan(make(tmp_path, files), ["H-WF-02"], _allow_params(refs, ALL_TEXT()))
    text = next(iter(tree.changed().values()))[1]
    assert f"actions/checkout@{SHA}" in text and f"other/unlisted@{SHA}" in text
    assert any("other/unlisted has no entry" in n for n in outcomes[0].notes)


def test_release_title_and_base(fixture_repo, tmp_path):
    repo = fixture_repo("weak")
    summary = write_summary(tmp_path / "summary.json", repo, "asf")
    refs = write_refs(tmp_path / "refs")
    result, code = run(["--summary", str(summary), "--repo", str(repo), "--repository", "example/project",
                        "--refs-dir", str(refs), "--branch", "release/1.x", "--default-branch", "main"])  # fmt: skip
    assert code == 0
    assert result["pr_title"].endswith(" on release/1.x")
    assert result["base"] == "release/1.x"
    assert [m["id"] for m in result["measures"]] == ["H-WF-02"]
    default, code = run(["--summary", str(summary), "--repo", str(repo), "--repository", "example/project",
                         "--refs-dir", str(refs), "--branch", "main", "--default-branch", "main"])  # fmt: skip
    assert code == 0 and "base" not in default and not default["pr_title"].endswith("main")


def test_after_apply_checks_pass(tmp_path):
    from repo_hardening import asf_allowlist

    text = ALL_TEXT()
    files = {
        WF: "on: push\njobs:\n  a:\n    runs-on: x\n    steps:\n"
        "      - uses: star/plus-commits@v1\n      - uses: star/only-action@v1\n      - uses: actions/checkout@v4\n"
    }
    root = make(tmp_path, files)
    refs = tmp_path / "refs"
    _refs_for(refs, "star/plus-commits", f"{NEWEST}\trefs/tags/v3.0.0\n{NEWEST}\trefs/tags/v1\n")
    _refs_for(refs, "star/only-action", f"{NEWEST}\trefs/tags/v3.0.0\n{NEWEST}\trefs/tags/v1\n")
    _refs_for(refs, "actions/checkout", f"{SHA}\trefs/tags/v4\n{SHA}\trefs/tags/v4.2.2\n")
    apply(root, ["H-WF-02"], params("asf", refs, allowlist=asf_allowlist.load_allowlist(text)))
    results = {r["id"]: r for r in run_checks(selection("asf"), root, allowlist_text=text)["results"]}
    assert results["H-WF-02"]["status"] == "PASS"
    assert results["H-ASF-06"]["status"] == "PASS"


def test_asf_bare_unlisted_sha_is_not_repointed(tmp_path):
    other = "7" * 40
    files = _pin_files("star/plus-commits")
    files[WF] = files[WF].replace("@v1", f"@{other}")
    refs = _refs_for(
        tmp_path / "refs", "star/plus-commits", f"{other}\trefs/tags/v1.1.0\n{NEWEST}\trefs/tags/v3.0.0\n"
    )
    tree, _ = plan(make(tmp_path, files), ["H-WF-02"], _allow_params(refs, ALL_TEXT()))
    text = next(iter(tree.changed().values()))[1]
    assert f"star/plus-commits@{other}  # v1.1.0\n" in text
    assert LISTED not in text and NEWEST not in text


def test_asf_awaiting_infra_sha_is_noted(tmp_path):
    other = "7" * 40
    files = _pin_files("star/only-action")
    files[WF] = files[WF].replace("@v1", f"@{other}")
    refs = _refs_for(tmp_path / "refs", "star/only-action", f"{other}\trefs/tags/v1.1.0\n")
    tree, outcomes = plan(make(tmp_path, files), ["H-WF-02"], _allow_params(refs, ALL_TEXT()))
    assert f"star/only-action@{other}  # v1.1.0\n" in next(iter(tree.changed().values()))[1]
    assert any("awaiting Infra" in n for n in outcomes[0].notes)


def test_branch_requires_default_branch(fixture_repo, tmp_path):
    repo = fixture_repo("weak")
    summary = write_summary(tmp_path / "summary.json", repo, "asf")
    result, code = run(["--summary", str(summary), "--repo", str(repo), "--branch", "release/1.x"])
    assert code == 2 and "--default-branch" in result["error"]


def test_dropped_edit_leaves_no_infra_entry(tmp_path, monkeypatch):
    from repo_hardening import apply_files

    refs = _refs_for(tmp_path / "refs", "star/only-action", f"{NEWEST}\trefs/tags/v3.0.0\n")
    monkeypatch.setattr(apply_files, "_commit", lambda *a, **k: None)
    tree, outcomes = plan(
        make(tmp_path, _pin_files("star/only-action")), ["H-WF-02"], _allow_params(refs, ALL_TEXT())
    )
    assert tree.changed() == {} and outcomes[0].infra == []


# -- pins on release branches bring the update bot in -------------------------------------------


def _pins_and_bot(tmp_path, files, **extra):
    refs = _refs_for(tmp_path / "refs", "some/action", f"{SHA}\trefs/tags/v1\n{SHA}\trefs/tags/v1.2.0\n")
    files = {**_pin_files("some/action"), **files}
    return plan(make(tmp_path, files), ["H-WF-02"], params("self-admin", refs, **extra))


def test_pins_with_release_branches_plan_dependabot_blocks(tmp_path):
    text = "version: 2\nupdates:\n- package-ecosystem: github-actions\n  directory: /\n"
    tree, outcomes = _pins_and_bot(tmp_path, {".github/dependabot.yml": text}, release_branches=("v1-test",))
    assert [o.id for o in outcomes] == ["H-WF-02", "H-DP-01"]
    assert '  target-branch: "v1-test"\n' in tree.changed()[".github/dependabot.yml"][1]
    assert any("planned with H-WF-02" in n for n in outcomes[1].notes)


def test_pins_with_release_branches_under_renovate_report_the_uncovered_branches(tmp_path):
    tree, outcomes = _pins_and_bot(
        tmp_path, {"renovate.json": '{"baseBranchPatterns": ["main"]}'}, release_branches=("v1-test",)
    )
    assert [o.id for o in outcomes] == ["H-WF-02", "H-DP-01"]
    assert ".github/dependabot.yml" not in tree.changed()
    assert "renovate.json" not in tree.changed()
    assert any("Renovate does not update v1-test" in m for m in outcomes[1].manual)
    from repo_hardening.apply_files import drafts

    body = drafts(outcomes, list(tree.changed()), "self-admin")["pr_body"]
    assert "Renovate does not update v1-test" in body


def test_pins_without_release_branches_leave_the_bot_alone(tmp_path):
    _, outcomes = _pins_and_bot(tmp_path, {})
    assert [o.id for o in outcomes] == ["H-WF-02"]


def test_pins_on_a_release_branch_never_plan_the_bot(tmp_path):
    _, outcomes = _pins_and_bot(tmp_path, {}, branch="v1-test", release_branches=("v1-test",))
    assert [o.id for o in outcomes] == ["H-WF-02"]


def test_requested_pins_bring_the_bot_through_the_command(fixture_repo, tmp_path):
    repo = fixture_repo("weak")
    summary = write_summary(tmp_path / "summary.json", repo, "self-admin")
    data = json.loads(summary.read_text(encoding="utf-8"))
    data["release_branches"] = ["v1-test"]
    summary.write_text(json.dumps(data), encoding="utf-8")
    refs = write_refs(tmp_path / "refs")
    result, code = run(["--summary", str(summary), "--repo", str(repo), "--repository", "example/project",
                        "--refs-dir", str(refs), "--measure", "H-WF-02", "--default-branch", "main"])  # fmt: skip
    assert code == 0, result
    assert [m["id"] for m in result["measures"]] == ["H-WF-02", "H-DP-01"]
