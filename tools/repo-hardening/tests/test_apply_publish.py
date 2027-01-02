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
"""Tests for ``repo-hardening-apply-publish`` and the publish templates it fills.

The rendered workflows are checked by the audit itself: written into a
checkout, they must pass the registry-upload measures they are drafted for,
and the environment and rulesets the settings drafts describe must pass the
API checks of H-RL-08 and H-RL-11.
"""

import json
import os
import re
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from repo_hardening import apply_publish, apply_settings, checks_api, checks_files, yaml_subset
from repo_hardening.apply_publish import PublishInputs
from repo_hardening.apply_settings import InputError
from repo_hardening.checks_api import Context, Reads, save_name

REPO_ROOT = Path(__file__).resolve().parents[3]
TEMPLATES = REPO_ROOT / "plugins/magpie-repo-health/skills/hardening-apply/templates/publish"
PINNED = re.compile(r"^\s*-?\s*uses:\s*([\w.-]+/[\w./-]+)@([0-9a-f]{40})\s+#\s*v\d", re.MULTILINE)
ANY_USES = re.compile(r"^\s*-?\s*uses:\s*(\S+)", re.MULTILINE)

INPUTS = PublishInputs(
    registry="pypi",
    keys_url="https://downloads.example.org/project/KEYS",
    build_command="uv build",
    tag_regex=r"^v[0-9]+\.[0-9]+\.[0-9]+(rc[0-9]+)?$",
    release_tags=("v*",),
    reviewers=("alice", "bob"),
    voted_url="https://downloads.example.org/project/{tag}",
)

UPLOAD_MEASURES = ("H-RL-09", "H-RL-10", "H-RL-12", "H-RL-13")
ALSO_PASSING = ("H-RL-02", "H-RL-03", "H-MN-03", "H-WF-02", "H-WF-03", "H-WF-04")


def _summary(profile: str = "self-admin", status: str = "GAP") -> dict[str, Any]:
    rows = [{"id": m, "status": status, "route": "Workflow PR"} for m in apply_publish.UPLOAD_MEASURES]
    rows.append({"id": "H-WF-01", "status": "GAP", "route": "Workflow PR"})
    return {"schema": 1, "profile": profile, "results": rows}


def _plan(profile: str = "self-admin", inputs: PublishInputs = INPUTS) -> apply_publish.PublishPlan:
    return apply_publish.plan_publish_drafts(_summary(profile), inputs, repository="example/project")


def _checkout(tmp_path: Path, plan: apply_publish.PublishPlan) -> Path:
    root = tmp_path / "repo"
    for draft in plan.workflows:
        target = root / draft.target
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(draft.content, encoding="utf-8")
    return root


def _status(root: Path, measure_id: str) -> tuple[str, str]:
    outcome = checks_files.CHECKS[measure_id](checks_files.Context.load(root, "self-admin"))
    result = checks_files.finish({"id": measure_id, "detect": ""}, outcome)
    return result["status"], result["evidence"]


# --- templates ---------------------------------------------------------------------------------


def test_every_template_placeholder_has_a_value():
    values = apply_publish._values(apply_publish.check_inputs(INPUTS))
    for path in sorted(TEMPLATES.rglob("*.yml")):
        names = set(re.findall(r"@@([A-Z_]+)@@", path.read_text(encoding="utf-8"))) - {
            "IF_VOTED",
            "END_VOTED",
        }
        assert names <= set(values), (path, names - set(values))


@pytest.mark.parametrize("path", sorted(TEMPLATES.rglob("*.yml")), ids=lambda p: p.name)
def test_every_action_is_pinned_with_a_version_comment(path):
    text = path.read_text(encoding="utf-8")
    uses = ANY_USES.findall(text)
    assert uses
    assert len(PINNED.findall(text)) == len(uses), path


@pytest.mark.parametrize("path", sorted(TEMPLATES.rglob("*.yml")), ids=lambda p: p.name)
def test_no_placeholder_starts_a_plain_yaml_value(path):
    # YAML reserves `@`, so `key: @@X@@` does not parse. The templates sit under
    # `.github/skills/`, where the ASF allowlist check parses every `*.yml` as it is.
    bare = re.compile(r"^\s*(?:- |[\w.-]+:\s+)@@")
    lines = [n for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1) if bare.match(line)]
    assert not lines, (path, lines)


@pytest.mark.parametrize("path", sorted(TEMPLATES.rglob("*.yml")), ids=lambda p: p.name)
def test_templates_carry_the_licence_header(path):
    assert path.read_text(encoding="utf-8").startswith("# Licensed to the Apache Software Foundation")


def test_recipes_name_existing_templates():
    recipes = apply_publish.load_recipes("pypi")
    assert [r.key for r in recipes] == ["start", "publish"]
    for recipe in recipes:
        assert (TEMPLATES / recipe.template).is_file()
        assert set(recipe.measures) <= set(apply_publish.UPLOAD_MEASURES + apply_publish.ALSO_SERVED)


# --- the rendered workflows pass the audit ----------------------------------------------------


@pytest.mark.parametrize("measure_id", UPLOAD_MEASURES + ALSO_PASSING)
def test_rendered_workflows_pass_the_file_measures(tmp_path, measure_id):
    root = _checkout(tmp_path, _plan())
    status, evidence = _status(root, measure_id)
    assert status == "PASS", evidence


STUB_GPG = """#!/bin/sh
# Accepts every key and every signature: only what the step itself checks is left.
# It reads what it is given, as gpg does: git writes the tag's payload to its
# stdin, and a stub that exits first makes that write fail (EPIPE), which git
# reports as a bad signature with no message, now and then on a busy runner.
case "$*" in
  *--verify*) cat >/dev/null; printf '\\n[GNUPG:] GOODSIG 0123456789ABCDEF Someone\\n' ;;
  *--import*) cat >/dev/null ;;
esac
"""


def _git(repo: Path, *args: str, stdin: str | None = None) -> str:
    identity = ("-c", "user.name=T", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false")
    done = subprocess.run(
        ["git", *identity, *args], cwd=repo, input=stdin, capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


@pytest.mark.skipif(os.name == "nt", reason="runs the step's POSIX shell script")
@pytest.mark.parametrize("workflow", ["start-pypi-publish.yml", "publish-pypi.yml"])
@pytest.mark.parametrize(
    ("pushed_as", "accepted"), [("v1.0.0", True), ("v2.0.0", False)], ids=["own-name", "other-name"]
)
def test_the_signed_tag_must_name_the_tag_it_is_pushed_as(tmp_path, workflow, pushed_as, accepted):
    root = _checkout(tmp_path, _plan())
    jobs = yaml_subset.loads((root / ".github/workflows" / workflow).read_text(encoding="utf-8"))["jobs"]
    runs = [step.get("run", "") for job in jobs.values() for step in job["steps"]]
    (script,) = [run for run in runs if "git verify-tag" in run]

    repo, stubs = tmp_path / "clone", tmp_path / "bin"
    repo.mkdir()
    stubs.mkdir()
    for name, text in (("gpg", STUB_GPG), ("curl", "#!/bin/sh\n")):
        (stubs / name).write_text(text, encoding="utf-8")
        (stubs / name).chmod(0o755)
    _git(repo, "init", "-q")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "release")
    signed = (
        f"object {_git(repo, 'rev-parse', 'HEAD')}\ntype commit\ntag v1.0.0\n"
        "tagger T <t@example.org> 1700000000 +0000\n\nv1.0.0\n"
        "-----BEGIN PGP SIGNATURE-----\n\nAAAA\n-----END PGP SIGNATURE-----\n"
    )
    _git(repo, "update-ref", f"refs/tags/{pushed_as}", _git(repo, "mktag", stdin=signed))

    done = subprocess.run(
        ["bash", "-e", "-c", script],
        cwd=repo,
        env={
            **os.environ,
            "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
            "RUNNER_TEMP": str(tmp_path),
            "TAG": pushed_as,
            "GITHUB_REF_NAME": pushed_as,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert (done.returncode == 0) is accepted, done.stdout + done.stderr
    if not accepted:
        assert "::error::the signed tag object is for 'v1.0.0', not 'v2.0.0'" in done.stdout


def test_without_a_voted_url_h_rl_13_stays_a_gap_and_the_plan_says_why(tmp_path):
    plan = _plan(inputs=replace(INPUTS, voted_url=None))
    root = _checkout(tmp_path, plan)
    assert _status(root, "H-RL-13")[0] == "GAP"
    assert _status(root, "H-RL-12")[0] == "PASS"
    assert any("opts out" in note for note in plan.notes)
    publish = next(d for d in plan.workflows if d.target.endswith("publish-pypi.yml"))
    assert "cmp " not in publish.content


def test_rendered_workflows_parse_and_name_each_other():
    plan = _plan(inputs=replace(INPUTS, name="pypi-main", environment="release"))
    by_target = {d.target: d.content for d in plan.workflows}
    start = by_target[".github/workflows/start-pypi-main-publish.yml"]
    publish = by_target[".github/workflows/publish-pypi-main.yml"]
    assert "gh workflow run publish-pypi-main.yml" in start
    assert ".github/workflows/start-pypi-main-publish.yml main workflow_dispatch" in publish
    jobs = yaml_subset.loads(publish)["jobs"]
    assert jobs["publish"]["environment"] == "release"
    assert jobs["publish"]["permissions"]["id-token"] == "write"
    assert "id-token" not in jobs["build"]["permissions"]
    assert "@@" not in start + publish


def test_api_checks_pass_with_the_settings_the_drafts_describe(tmp_path):
    plan = _plan()
    root = _checkout(tmp_path, plan)
    saved = tmp_path / "saved"
    saved.mkdir()

    def put(name: str, value: Any, lines: bool = False) -> None:
        text = "".join(json.dumps(v) + "\n" for v in value) if lines else json.dumps(value) + "\n"
        (saved / name).write_text(text, encoding="utf-8")

    environment = {
        "name": "pypi-publish",
        "protection_rules": [
            {
                "type": "required_reviewers",
                "prevent_self_review": True,
                "reviewers": [{"reviewer": {"login": "a"}}],
            }
        ],
        "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True},
    }
    checked = apply_publish.check_inputs(INPUTS)
    update = dict(apply_publish.update_ruleset(checked), id=1)
    creation = dict(apply_publish.creation_ruleset(checked, team_id="42"), id=2)
    put("repo-settings.json", {"default_branch": "main"})
    put("environment-list.json", [environment], lines=True)
    put(save_name("environment-branch-policies", "pypi-publish"), [{"name": "v*", "type": "tag"}], lines=True)
    put(
        "ruleset-list.json",
        [{k: r[k] for k in ("id", "name", "target", "enforcement")} for r in (update, creation)],
    )
    for ruleset in (update, creation):
        put(save_name("ruleset-get", str(ruleset["id"])), ruleset)
    ctx = Context(Reads(saved), "self-admin", root)
    for check in (checks_api.check_rl_08, checks_api.check_rl_11):
        result = check(ctx)
        assert result.status == "PASS", result


# --- inputs ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"build_command": "uv build\nrm -rf /"}, "one line"),
        ({"build_command": "echo ${{ github.event.inputs.x }}"}, "workflow expressions"),
        ({"keys_url": 'https://example.org/KEYS"; curl evil'}, "KEYS URL"),
        ({"keys_url": "http://example.org/KEYS"}, "KEYS URL"),
        ({"voted_url": "https://example.org/$(id)"}, "voted files URL"),
        ({"tag_regex": "v 1"}, "tag regex"),
        ({"rc_regex": "rc$(id)"}, "candidate regex"),
        ({"tag_regex": "v[0-9"}, "tag regex"),
        ({"reviewers": ("alice",)}, "two to 6"),
        ({"reviewers": tuple(f"u{n}" for n in range(7))}, "two to 6"),
        ({"reviewers": ("alice", "bad login")}, "reviewer"),
        ({"release_tags": ()}, "--release-tag"),
        ({"release_tags": ("v* ",)}, "release tag pattern"),
        ({"dist_dir": "../out"}, "dist directory"),
        ({"environment": "py pi"}, "environment"),
        ({"release_managers_team": "Release Managers"}, "team"),
    ],
)
def test_unusable_inputs_are_refused(change, message):
    with pytest.raises(InputError, match=re.escape(message)):
        apply_publish.check_inputs(replace(INPUTS, **change))


def test_defaults_are_filled():
    checked = apply_publish.check_inputs(INPUTS)
    assert checked.name == "pypi"
    assert checked.environment == "pypi-publish"


def test_a_summary_without_upload_gaps_is_refused():
    summary = _summary(status="PASS")
    with pytest.raises(InputError, match="no H-RL-08 to H-RL-13 GAP"):
        apply_publish.plan_publish_drafts(summary, INPUTS, repository="example/project")


# --- settings per profile -----------------------------------------------------------------


def test_asf_merges_an_environment_and_update_ruleset_without_a_team_and_tickets_the_rest():
    plan = _plan("asf")
    kinds = {d.target: d for d in plan.settings}
    assert set(kinds) == {".asf.yaml", "infra-ticket.md", "owner-steps.md", "infra-token-ticket.md"}
    kinds = {"asf-yaml-fragment": kinds[".asf.yaml"], "infra-ticket": kinds["infra-ticket.md"]}
    fragment = kinds["asf-yaml-fragment"].content
    assert not re.search(apply_settings_no_teams(), fragment)
    github = yaml_subset.loads(fragment)["github"]
    environment = github["environments"]["pypi-publish"]
    assert [r["id"] for r in environment["required_reviewers"]] == ["alice", "bob"]
    assert environment["prevent_self_review"] is True
    assert environment["deployment_branch_policy"]["policies"] == [{"name": "v*", "type": "tag"}]
    assert [r["type"] for r in github["rulesets"][0]["rules"]] == ["update", "deletion"]
    ticket = kinds["infra-ticket"].content
    assert ticket.startswith("Summary: example/project: tag-creation ruleset")
    assert '"actor_type": "Team"' in ticket
    assert "`alice`, `bob`" in ticket


def apply_settings_no_teams() -> str:
    from repo_hardening import apply_files

    return apply_files.NO_TEAMS_ENTRY.strip("'").replace("\\\\", "\\")


def test_asf_with_a_team_asks_infra_to_confirm_it_is_visible():
    plan = _plan("asf", replace(INPUTS, release_managers_team="project-release-managers"))
    ticket = next(d for d in plan.settings if d.kind == "infra-ticket").content
    assert "Confirm that `project-release-managers` is visible" in ticket


def test_self_admin_routes_the_update_ruleset_through_apply_settings():
    plan = _plan("self-admin")
    [draft] = [d for d in plan.settings if d.kind == "by-hand-steps"]
    assert draft.kind == "by-hand-steps"
    assert "--measure H-RL-08 --release-tag 'v*'" in draft.content
    assert '"type": "creation"' in draft.content


def test_delegated_drafts_one_request_with_both_rulesets():
    plan = _plan("delegated", replace(INPUTS, admin_contact="#repository-admins"))
    [draft] = [d for d in plan.settings if d.target == "admin-request.md"]
    assert draft.content.startswith("To: #repository-admins")
    assert '"type": "update"' in draft.content
    assert '"type": "creation"' in draft.content


def test_apply_settings_shares_the_release_tag_ruleset_and_lists_the_rest_by_hand():
    summary = {
        "schema": 1,
        "profile": "self-admin",
        "results": [
            {"id": "H-BR-07", "status": "GAP", "route": "Tag ruleset through the API"},
            {
                "id": "H-RL-08",
                "status": "GAP",
                "route": "Workflow PR; the tag-update ruleset through the API; the rest by hand",
            },
        ],
    }
    inputs = apply_settings.Inputs(release_tags=("v*",))
    plan = apply_settings.plan_self_admin(summary, inputs)
    assert len(plan.steps) == 1
    assert plan.steps[0].measures == ["H-BR-07", "H-RL-08"]
    assert [item["id"] for item in plan.by_hand] == ["H-RL-08"]


# --- package owners and the stored token ------------------------------------------------------


def _draft(plan, target):
    return next(d for d in plan.settings if d.target == target)


def test_owner_steps_name_the_publisher_packages_and_script():
    plan = _plan("asf", replace(INPUTS, packages=("example-cli", "example-core", "example-cli")))
    steps = _draft(plan, "owner-steps.md").content
    for line in ("- Owner: `example`", "- Repository: `project`", "- Workflow: `publish-pypi.yml`"):
        assert line in steps
    assert "https://pypi.org/manage/project/example-cli/settings/publishing/" in steps
    assert apply_publish.REGISTRATION_SCRIPT in steps
    assert (
        "--owner example --repository project --workflow publish-pypi.yml --environment pypi-publish" in steps
    )
    assert _draft(plan, "packages.txt").content == "example-cli\nexample-core\n"
    assert (REPO_ROOT / apply_publish.REGISTRATION_SCRIPT).is_file()


def test_without_packages_the_owner_steps_ask_for_them_and_no_list_is_written():
    plan = _plan("self-admin")
    assert "Name the PyPI projects" in _draft(plan, "owner-steps.md").content
    assert not any(d.target == "packages.txt" for d in plan.settings)


@pytest.mark.parametrize(
    ("profile", "token_draft", "owner_line"),
    [
        ("asf", "infra-token-ticket.md", "File `infra-token-ticket.md`"),
        ("delegated", "admin-token-request.md", "Send `admin-token-request.md`"),
        ("self-admin", None, "Delete `PYPI_API_TOKEN`"),
    ],
)
def test_the_stored_token_is_retired_after_the_first_trusted_upload(profile, token_draft, owner_line):
    plan = _plan(profile, replace(INPUTS, token_secrets=("PYPI_API_TOKEN",)))
    steps = _draft(plan, "owner-steps.md").content
    assert "## After the first trusted upload" in steps
    assert owner_line in steps
    token_drafts = [d.target for d in plan.settings if "token" in d.target]
    assert token_drafts == ([token_draft] if token_draft else [])
    if token_draft:
        assert "`PYPI_API_TOKEN`" in _draft(plan, token_draft).content


@pytest.mark.parametrize(
    ("change", "message"),
    [({"packages": ("example core",)}, "package"), ({"token_secrets": ("PYPI-TOKEN",)}, "token secret")],
)
def test_unusable_owner_inputs_are_refused(change, message):
    with pytest.raises(InputError, match=message):
        apply_publish.check_inputs(replace(INPUTS, **change))


# --- the command ---------------------------------------------------------------------------------


def test_command_writes_drafts_paths_and_texts(tmp_path):
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps(_summary("asf")), encoding="utf-8")
    drafts = tmp_path / "drafts"
    payload, code = apply_publish.run(
        [
            "plan",
            "--summary", str(summary),
            "--repository", "example/project",
            "--keys-url", INPUTS.keys_url,
            "--build-command", "uv build",
            "--tag-regex", INPUTS.tag_regex,
            "--release-tag", "v*",
            "--voted-url", "https://downloads.example.org/project/{tag}",
            "--reviewer", "alice",
            "--reviewer", "bob",
            "--package", "example-core",
            "--token-secret", "PYPI_API_TOKEN",
            "--drafts-dir", str(drafts),
            "--out", str(tmp_path / "plan.json"),
        ]
    )  # fmt: skip
    assert code == 0, payload
    assert (drafts / ".github/workflows/start-pypi-publish.yml").is_file()
    assert (drafts / "asf-yaml-fragment.yml").is_file()
    assert (drafts / "packages.txt").read_text(encoding="utf-8") == "example-core\n"
    assert "`PYPI_API_TOKEN`" in (drafts / "infra-token-ticket.md").read_text(encoding="utf-8")
    assert (drafts / "paths.txt").read_text(encoding="utf-8").splitlines() == [
        ".github/workflows/start-pypi-publish.yml",
        ".github/workflows/publish-pypi.yml",
        ".asf.yaml",
    ]
    body = (drafts / "pr-body.md").read_text(encoding="utf-8")
    assert "`dry_run` on" in body
    assert json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))["measures"] == list(
        apply_publish.UPLOAD_MEASURES
    )


def test_command_reports_an_input_error(tmp_path):
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps(_summary()), encoding="utf-8")
    payload, code = apply_publish.run(
        [
            "plan", "--summary", str(summary), "--repository", "example/project",
            "--keys-url", INPUTS.keys_url, "--build-command", "uv build", "--tag-regex", "^v",
            "--release-tag", "v*", "--reviewer", "alice", "--drafts-dir", str(tmp_path / "d"),
        ]
    )  # fmt: skip
    assert code == apply_publish.EXIT_INPUT
    assert "two to 6" in payload["error"]


@pytest.mark.skipif(shutil.which("zizmor") is None, reason="zizmor not installed")
def test_rendered_workflows_pass_zizmor_offline(tmp_path):
    root = _checkout(tmp_path, _plan())
    paths = sorted(str(p) for p in (root / ".github/workflows").glob("*.yml"))
    result = subprocess.run(
        ["zizmor", "--offline", "--persona", "regular", "--no-progress", *paths],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
