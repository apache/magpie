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

"""Tests for the file checks of the hardening audit, against fixture repositories."""

import json
import os
from pathlib import Path

import pytest

from repo_hardening import ASF_WORDING, measures
from repo_hardening.checks_files import (
    CHECKS,
    OWNER_OVERRIDES,
    SOURCE,
    Context,
    codeowners_rules,
    job_check_names,
    main,
    owned,
    owner,
    record,
    required_contexts,
    run,
    run_checks,
    summarize,
    unpinned_installs,
    unsafe_expressions,
)
from repo_hardening.repo_files import Repo
from repo_hardening.selection import applicable

ALL = measures()
FILE_MEASURES = [m for m in ALL if owner(m) == SOURCE]
FILE_IDS = [str(m["id"]) for m in FILE_MEASURES]
ALL_PROFILE_IDS = [i for i in FILE_IDS if not i.startswith("H-ASF-")]
ASF_IDS = [i for i in FILE_IDS if i.startswith("H-ASF-")]
#: Measures that need a saved read the fixture runs do not supply; tested in test_asf_allowlist.py.
NEEDS_SAVED_READ = {"H-ASF-06"}
DECIDED_IDS = [i for i in FILE_IDS if i not in NEEDS_SAVED_READ]
KINDS = {str(m["id"]): list(m["check_kind"]) for m in ALL}


def selection(profile: str) -> dict:
    return {"profile": profile, "catalogue_version": "1", "measures": applicable(ALL, profile)}


def results_for(repo: Path, profile: str) -> dict[str, dict[str, str]]:
    document = run_checks(selection(profile), repo)
    assert document["schema"] == 1
    assert document["source"] == "files"
    assert document["profile"] == profile
    return {r["id"]: r for r in document["results"]}


# -- ownership ---------------------------------------------------------------------


def test_every_file_measure_has_a_check():
    assert set(CHECKS) == set(FILE_IDS)


def test_owner_is_the_first_check_kind_unless_overridden():
    assert owner({"id": "H-X-01", "check_kind": ["R", "A"]}) == "files"
    assert owner({"id": "H-X-01", "check_kind": ["A", "R"]}) == "api"
    assert owner({"id": "H-X-01", "check_kind": ["E", "R"]}) == "external"
    assert owner({"id": "H-X-01", "check_kind": []}) == "external"
    assert OWNER_OVERRIDES == {"H-ASF-03": "api"}
    assert owner({"id": "H-ASF-03", "check_kind": ["R", "A"]}) == "api"


def test_emitted_measures_are_exactly_the_files_owned_ones(fixture_repo):
    for profile in ("asf", "self-admin"):
        results = results_for(fixture_repo("hardened") if profile == "asf" else fixture_repo("weak"), profile)
        expected = {str(m["id"]) for m in applicable(ALL, profile) if owner(m) == "files"}
        assert set(results) == expected
        assert "H-ASF-03" not in results


def test_only_owned_measures_are_emitted(fixture_repo):
    results = results_for(fixture_repo("hardened"), "self-admin")
    assert set(results) == set(ALL_PROFILE_IDS)
    assert all(KINDS[i][0] == "R" for i in results)
    assert not [i for i in results if i in OWNER_OVERRIDES]


# -- the fixture that passes ---------------------------------------------------------


@pytest.fixture(scope="module")
def hardened(shared_repo):
    repo = shared_repo("hardened")
    return {profile: results_for(repo, profile) for profile in ("self-admin", "delegated", "asf")}


@pytest.mark.parametrize("measure_id", DECIDED_IDS)
def test_hardened_fixture_passes_each_file_measure(hardened, measure_id):
    profile = "asf" if measure_id.startswith("H-ASF-") else "self-admin"
    result = hardened[profile][measure_id]
    if KINDS[measure_id] == ["R"]:
        assert result["status"] == "PASS", result
        assert "confirm" not in result
    else:
        # The API or external part is left to confirm; the file part passed.
        assert result["status"] in ("PASS", "UNKNOWN"), result
        if result["status"] == "UNKNOWN":
            assert result["evidence"].startswith("file part passes"), result
            assert result["confirm"]


def test_allowlist_measure_is_unknown_without_the_saved_read(hardened):
    result = hardened["asf"]["H-ASF-06"]
    assert result["status"] == "UNKNOWN"
    assert "--allowlist" in result["confirm"]


def test_hardened_results_do_not_depend_on_a_non_asf_profile(hardened):
    assert hardened["self-admin"] == hardened["delegated"]


# -- the fixture that fails -------------------------------------------------------------


@pytest.fixture(scope="module")
def weak(shared_repo):
    repo = shared_repo("weak")
    return {profile: results_for(repo, profile) for profile in ("self-admin", "asf")}


@pytest.mark.parametrize("measure_id", DECIDED_IDS)
def test_weak_fixture_fails_each_file_measure(weak, measure_id):
    profile = "asf" if measure_id.startswith("H-ASF-") else "self-admin"
    result = weak[profile][measure_id]
    assert result["status"] == "GAP", result
    assert "confirm" not in result
    assert result["evidence"]


@pytest.mark.parametrize(
    ("measure_id", "expected"),
    [
        ("H-WF-01", ".github/workflows/ci.yml: no top-level permissions block"),
        ("H-WF-02", "actions/checkout is not pinned to a commit SHA"),
        ("H-WF-03", "checkout keeps credentials"),
        ("H-WF-04", "pull_request_target trigger"),
        ("H-WF-06", "non-hosted runner"),
        ("H-WF-07", "builds and publishes in one job"),
        ("H-WF-09", "runs a script fetched at run time"),
        ("H-WF-12", "some-org/upload-action"),
        ("H-SC-03", "id-token: write at workflow level"),
        ("H-CL-10", "apply does not use a saved plan file"),
        ("H-RL-04", "crane copy"),
        ("H-RL-06", "pushes generated content directly"),
        ("H-ASF-01", "bypass_teams"),
        ("H-ASF-05", "build-and-test"),
    ],
)
def test_weak_evidence_names_the_place(weak, measure_id, expected):
    assert expected in weak["asf"][measure_id]["evidence"]


def test_evidence_is_one_line_and_names_no_secret(weak):
    text = json.dumps(weak)
    for name in ("UPLOAD_TOKEN", "UPLOAD_KEY", "PYPI_TOKEN", "AWS_SECRET_ACCESS_KEY"):
        assert name not in text
    for profile in weak.values():
        for result in profile.values():
            assert "\n" not in result["evidence"]


# -- the generic fixture: an .asf.yaml outside the asf profile -------------------------


@pytest.mark.parametrize("profile", ["self-admin", "delegated"])
def test_generic_fixture_yields_no_asf_output(fixture_repo, monkeypatch, profile):
    repo = fixture_repo("generic")
    assert (repo / ".asf.yaml").is_file()
    opened: list[str] = []
    original = Repo.read

    def tracking(self, rel):
        opened.append(rel)
        return original(self, rel)

    monkeypatch.setattr(Repo, "read", tracking)
    document = run_checks(selection(profile), repo)
    assert ".asf.yaml" not in opened
    assert not [r for r in document["results"] if r["id"].startswith("H-ASF-")]
    text = json.dumps(document)
    assert "asf" not in text.lower()
    for label, pattern in ASF_WORDING:
        assert not pattern.search(text), label


def test_generic_fixture_under_asf_reads_the_file(fixture_repo):
    results = results_for(fixture_repo("generic"), "asf")
    assert results["H-ASF-01"]["status"] == "GAP"
    # github.oidc_subject is a working .asf.yaml setting: no measure flags it.
    assert "H-ASF-02" not in results
    assert ".asf.yaml" in results["H-BR-06"]["evidence"]


def test_asf_yaml_refused_outside_the_asf_profile(fixture_repo):
    ctx = Context.load(fixture_repo("generic"), "self-admin")
    with pytest.raises(RuntimeError):
        ctx.asf_yaml()


def test_asf_measures_skipped_when_profile_is_not_asf(fixture_repo):
    sel = selection("self-admin")
    sel["measures"] += [m for m in applicable(ALL, "asf") if m["id"].startswith("H-ASF-")]
    document = run_checks(sel, fixture_repo("generic"))
    assert not [r for r in document["results"] if r["id"].startswith("H-ASF-")]


# -- reading the checkout safely ------------------------------------------------------------


def test_symlinks_and_special_files_are_not_read(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "SECURITY.md").write_text("security@example.org within 2 days\n")
    repo = tmp_path / "repo"
    (repo / ".github").mkdir(parents=True)
    (repo / "SECURITY.md").symlink_to(outside / "SECURITY.md")
    (repo / ".github" / "workflows").symlink_to(outside, target_is_directory=True)
    os.mkfifo(repo / "CODEOWNERS")
    reader = Repo(repo)
    assert reader.read("SECURITY.md") is None
    assert reader.read("CODEOWNERS") is None
    assert reader.read("../outside/SECURITY.md") is None
    assert reader.listdir(".github/workflows") == []
    results = results_for(repo, "self-admin")
    assert results["H-CC-01"]["status"] == "GAP"
    assert results["H-BR-06"]["status"] == "GAP"


def test_large_files_are_not_read(tmp_path, monkeypatch):
    monkeypatch.setattr("repo_hardening.repo_files.MAX_BYTES", 10)
    (tmp_path / "SECURITY.md").write_text("x" * 50)
    assert Repo(tmp_path).read("SECURITY.md") is None


def test_unparsable_workflow_makes_workflow_measures_unknown(tmp_path):
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text("on: push\njobs:\n\tbuild: {}\n")
    results = results_for(tmp_path, "self-admin")
    assert results["H-WF-01"]["status"] == "UNKNOWN"
    assert "could not read .github/workflows/ci.yml" in results["H-WF-01"]["evidence"]
    assert results["H-WF-01"]["confirm"]


# -- command line --------------------------------------------------------------------------------


def test_cli_writes_the_result_document(fixture_repo, tmp_path, capsys):
    sel = tmp_path / "selection.json"
    sel.write_text(json.dumps(selection("delegated")))
    out = tmp_path / "files.json"
    assert main(["--selection", str(sel), "--repo", str(fixture_repo("weak")), "--out", str(out)]) == 0
    summary = json.loads(capsys.readouterr().out)
    document = json.loads(out.read_text())
    assert summary["ok"] is True
    assert summary["source"] == "files"
    assert summary["counts"]["GAP"] == len(ALL_PROFILE_IDS)
    assert document["profile"] == "delegated"
    for result in document["results"]:
        assert set(result) <= {"id", "status", "evidence", "confirm"}


def test_cli_refuses_bad_input(tmp_path):
    sel = tmp_path / "selection.json"
    sel.write_text("{}")
    summary, code = run(["--selection", str(sel), "--repo", str(tmp_path), "--out", str(tmp_path / "o.json")])
    assert code == 1
    assert "measures" in summary["error"]
    sel.write_text(json.dumps(selection("delegated")))
    summary, code = run(
        ["--selection", str(sel), "--repo", str(tmp_path / "nope"), "--out", str(tmp_path / "o")]
    )
    assert code == 1


# -- detectors ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        ("pip install requests", ["pip install requests"]),
        ("pip install requests==2.32.4", []),
        ("python -m pip install -r requirements.txt", []),
        ("pip install --require-hashes -r requirements.txt .", []),
        ("uv tool install prek", ["pip install prek"]),
        ("uv tool install prek==0.3.0", []),
        ("npm install", ["npm install without the lock file (npm ci)"]),
        ("npm ci", []),
        ("npm install -g markdownlint-cli2@0.18.1", []),
        ("npx prettier --check .", ["npx prettier"]),
        (
            "go install golang.org/x/tools/cmd/goimports@latest",
            ["go install golang.org/x/tools/cmd/goimports@latest"],
        ),
        ("go install golang.org/x/tools/cmd/goimports@v0.30.0", []),
        ("cargo install cargo-deny --version 0.18.0", []),
        ("uvx zizmor .", ["uvx zizmor"]),
        ("uvx zizmor@1.33.1 .", []),
    ],
)
def test_unpinned_installs(script, expected):
    assert unpinned_installs(script) == expected


def test_unsafe_expressions():
    assert unsafe_expressions('echo "${{ github.event.pull_request.title }}"') == [
        "github.event.pull_request.title"
    ]
    assert unsafe_expressions("echo ${{ github.event.pull_request.number }}") == []
    assert unsafe_expressions("echo ${{ github.head_ref }}") == ["github.head_ref"]
    assert unsafe_expressions('echo "$TITLE"') == []


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("/.github/ @a", ".github/workflows/ci.yml", True),
        (".github/ @a", "sub/.github/x.yml", True),
        ("* @a", ".github/workflows/ci.yml", True),
        ("/src/ @a", ".github/workflows/ci.yml", False),
        ("*.yml @a", ".github/workflows/ci.yml", True),
        ("/.github/workflows/*.yml @a", ".github/workflows/ci.yml", True),
        ("/.github/**/ci.yml @a", ".github/workflows/ci.yml", True),
        ("docs/ @a", "docs/index.md", True),
    ],
)
def test_codeowners_matching(pattern, path, expected):
    assert owned(codeowners_rules(pattern), path) is expected


def test_codeowners_last_rule_wins_and_empty_owners_unown():
    rules = codeowners_rules("* @a\n/.github/\n")
    assert owned(rules, "src/x.py")
    assert not owned(rules, ".github/workflows/ci.yml")


def test_required_contexts_from_rules_and_branches():
    data = {
        "github": {
            "protected_branches": {
                "main": {"required_status_checks": {"contexts": ["gate"], "checks": [{"context": "lint"}]}}
            },
            "rulesets": [
                {
                    "rules": [
                        {
                            "type": "required_status_checks",
                            "parameters": {"required_status_checks": [{"context": "build (3.14)"}]},
                        }
                    ]
                }
            ],
        }
    }
    assert required_contexts(data) == ["gate", "lint", "build (3.14)"]


def test_job_check_names_cover_matrix_and_expressions(tmp_path):
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text(
        "on: push\njobs:\n  build:\n    name: Build ${{ matrix.python }}\n    runs-on: ubuntu-24.04\n"
        "  lint:\n    runs-on: ubuntu-24.04\n"
    )
    patterns = job_check_names(Context.load(tmp_path, "asf"))
    for name in ("Build 3.14", "lint", "lint (ubuntu)", "CI / lint"):
        assert any(p.match(name) for p in patterns), name
    assert not any(p.match("test") for p in patterns)


def test_summarize_keeps_one_short_line():
    text = summarize([f"item {i}\nsecond line" for i in range(10)])
    assert "\n" not in text
    assert text.endswith("(+6 more)")


def test_record_shape():
    assert record("H-WF-01", "PASS", "ok") == {"id": "H-WF-01", "status": "PASS", "evidence": "ok"}
    assert record("H-WF-01", "UNKNOWN", "x", "check y")["confirm"] == "check y"
    with pytest.raises(ValueError):
        record("H-WF-01", "OPTED-OUT", "x")


# -- release branches ------------------------------------------------------------------


_SHA = "a" * 40
_PINNED = f"on: push\njobs:\n  b:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: x/y@{_SHA} # v1\n"
_UNPINNED = "on: push\njobs:\n  b:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: x/y@v1\n"
_BLOCK = (
    "  - package-ecosystem: github-actions\n    directory: /\n{target}    schedule:\n      interval: weekly\n"
    "{cooldown}    groups:\n      all:\n        applies-to: version-updates\n        patterns: ['*']\n"
    "      sec:\n        applies-to: security-updates\n        patterns: ['*']\n"
)


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _dependabot(*, branch_cooldown: bool = True, with_branch: bool = True) -> str:
    cooldown = "    cooldown:\n      default-days: 5\n"
    text = "version: 2\nupdates:\n" + _BLOCK.format(target="", cooldown=cooldown)
    if with_branch:
        text += _BLOCK.format(
            target="    target-branch: v1-test\n", cooldown=cooldown if branch_cooldown else ""
        )
    return text


def _branch_run(tmp_path: Path, workflow: str, config: dict[str, str], branch: str = "v1-test") -> dict:
    default, release = tmp_path / "default", tmp_path / "release"
    _write(default, ".github/workflows/ci.yml", _PINNED)
    _write(release, ".github/workflows/ci.yml", workflow)
    for rel, text in config.items():
        _write(default, rel, text)
    document = run_checks(selection("self-admin"), default, {branch: release})
    return {r["id"]: r for r in document["results"]}


def test_pinning_checks_each_branch_root(tmp_path):
    results = _branch_run(tmp_path, _UNPINNED, {".github/dependabot.yml": _dependabot()})
    result = results["H-WF-02"]
    assert result["status"] == "GAP"
    assert "v1-test: " in result["evidence"]


def test_pinning_passes_all_branches(tmp_path):
    results = _branch_run(tmp_path, _PINNED, {".github/dependabot.yml": _dependabot()})
    assert results["H-WF-02"]["status"] == "PASS", results["H-WF-02"]
    assert "v1-test" in results["H-WF-02"]["evidence"]


def test_dependabot_missing_target_branch(tmp_path):
    results = _branch_run(tmp_path, _PINNED, {".github/dependabot.yml": _dependabot(with_branch=False)})
    assert "no github-actions updates for v1-test" in results["H-DP-01"]["evidence"]


def test_dependabot_target_block_needs_cooldown(tmp_path):
    results = _branch_run(tmp_path, _PINNED, {".github/dependabot.yml": _dependabot(branch_cooldown=False)})
    assert results["H-DP-01"]["status"] == "GAP"
    assert "no cooldown" in results["H-DP-01"]["evidence"]
    assert "v1-test" in results["H-DP-01"]["evidence"]


def test_renovate_base_branch_patterns(tmp_path):
    config = {"renovate.json": json.dumps({"baseBranchPatterns": ["main", "v1-test"]})}
    results = _branch_run(tmp_path, _PINNED, config)
    assert results["H-DP-01"]["status"] == "UNKNOWN"
    assert "does not update" not in results["H-DP-01"]["evidence"]
    assert results["H-WF-02"]["status"] == "PASS", results["H-WF-02"]


def test_renovate_regex_pattern(tmp_path):
    config = {"renovate.json": json.dumps({"baseBranchPatterns": ["/^v\\d-test$/"]})}
    assert _branch_run(tmp_path, _PINNED, config)["H-WF-02"]["status"] == "PASS"


def test_renovate_legacy_base_branches(tmp_path):
    config = {"renovate.json": json.dumps({"baseBranches": ["v1-test"]})}
    assert _branch_run(tmp_path, _PINNED, config)["H-WF-02"]["status"] == "PASS"


def test_renovate_branch_not_listed(tmp_path):
    config = {"renovate.json": json.dumps({"baseBranchPatterns": ["main"]})}
    results = _branch_run(tmp_path, _PINNED, config)
    assert results["H-DP-01"]["status"] == "GAP"
    assert results["H-WF-02"]["status"] == "GAP"


def test_renovate_actions_disabled(tmp_path):
    config = {
        "renovate.json": json.dumps({"baseBranches": ["v1-test"], "enabledManagers": ["pip_requirements"]})
    }
    assert _branch_run(tmp_path, _PINNED, config)["H-DP-01"]["status"] == "GAP"


def test_renovate_json5_is_undecided(tmp_path):
    results = _branch_run(tmp_path, _PINNED, {"renovate.json5": "{ baseBranches: ['main'] }"})
    assert results["H-DP-01"]["status"] == "UNKNOWN"
    assert results["H-WF-02"]["status"] == "PASS"


def test_wf02_names_missing_bot(tmp_path):
    results = _branch_run(tmp_path, _PINNED, {".github/dependabot.yml": _dependabot(with_branch=False)})
    assert results["H-WF-02"]["status"] == "GAP"
    assert "H-DP-01" in results["H-WF-02"]["evidence"]


def test_branch_root_with_slash(tmp_path):
    default, release = tmp_path / "default", tmp_path / "release"
    _write(default, ".github/workflows/ci.yml", _PINNED)
    _write(release, ".github/workflows/ci.yml", _PINNED)
    selection_file, out = tmp_path / "sel.json", tmp_path / "out.json"
    selection_file.write_text(json.dumps(selection("self-admin")), encoding="utf-8")
    base = ["--selection", str(selection_file), "--repo", str(default), "--out", str(out)]
    summary, code = run([*base, "--branch-root", f"release/1.x={release}"])
    assert code == 0, summary
    _, code = run([*base, "--branch-root", "release/1.x"])
    assert code == 1


def test_target_branch_on_default_branch_keeps_default_coverage(tmp_path):
    default = tmp_path / "default"
    _write(default, ".github/workflows/ci.yml", _PINNED)
    _write(default, "requirements.txt", "x\n")
    cooldown = "    cooldown:\n      default-days: 5\n"
    text = "version: 2\nupdates:\n" + _BLOCK.format(target="", cooldown=cooldown)
    block = _BLOCK.format(target="    target-branch: main\n", cooldown=cooldown)
    text += block.replace("github-actions", "pip")
    _write(default, ".github/dependabot.yml", text)
    document = run_checks(selection("self-admin"), default)
    result = {r["id"]: r for r in document["results"]}["H-DP-01"]
    assert "no pip updates" not in result["evidence"]


def test_renovate_extends_without_match_is_undecided(tmp_path):
    config = {"renovate.json": json.dumps({"extends": ["config:recommended"], "baseBranches": ["main"]})}
    results = _branch_run(tmp_path, _PINNED, config)
    assert results["H-DP-01"]["status"] == "UNKNOWN"
    assert results["H-WF-02"]["status"] == "PASS"
    assert "update-bot coverage undecided, see H-DP-01" in results["H-WF-02"]["evidence"]


def test_renovate_extends_with_match_is_covered(tmp_path):
    config = {"renovate.json": json.dumps({"extends": ["config:recommended"], "baseBranches": ["v1-test"]})}
    results = _branch_run(tmp_path, _PINNED, config)
    assert "undecided" not in results["H-WF-02"]["evidence"]


def test_renovate_negated_pattern_is_undecided(tmp_path):
    config = {"renovate.json": json.dumps({"baseBranchPatterns": ["v1-test", "!v1-test"]})}
    results = _branch_run(tmp_path, _PINNED, config)
    assert results["H-WF-02"]["status"] == "PASS"
    assert "update-bot coverage undecided, see H-DP-01" in results["H-WF-02"]["evidence"]
    assert "does not update" not in results["H-DP-01"]["evidence"]


def test_wf02_json5_names_undecided_branch(tmp_path):
    results = _branch_run(tmp_path, _PINNED, {"renovate.json5": "{}"})
    assert "v1-test: update-bot coverage undecided, see H-DP-01" in results["H-WF-02"]["evidence"]


def test_wf02_unreadable_dependabot_is_undecided(tmp_path):
    results = _branch_run(tmp_path, _PINNED, {".github/dependabot.yml": "a: [unclosed\n"})
    assert results["H-WF-02"]["status"] == "PASS"
    assert "update-bot coverage undecided" in results["H-WF-02"]["evidence"]
