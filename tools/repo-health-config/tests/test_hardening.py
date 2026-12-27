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
"""Schema, defaults, validation, expiry and personal-layer precedence of the hardening block."""

import json
import textwrap
from datetime import date
from pathlib import Path

import pytest

from repo_health_config import cli
from repo_health_config.hardening import (
    DEFAULT_CHECK_INTERVAL_DAYS,
    CategoryOptOut,
    Confirmation,
    HardeningConfig,
    OptOut,
    load,
    load_files,
    policy_drift_warnings,
    read_block,
    validate,
)
from repo_health_config.yamlish import loads

REPO_ROOT = Path(__file__).resolve().parents[3]
TEMPLATE = REPO_ROOT / "plugins/magpie-setup/templates/repo-health-config.md"

FULL = """\
management_model: delegated
admin_contact: "#platform-team"
check_interval_days: 14
share_state: true
opt_out:
  H-BR-08:
    reason: "web-UI merges are common; revisit next year"
    until: 2027-06-30
  H-MN-01: {reason: no monitoring service}
opt_out_categories: [H-RL]
priority_overrides: {H-MN-02: 1, H-BR-03: 4}
cloud:
  iac:
    tool: opentofu
    repository: "example/infra"
    access_path: "cloud/access/"
    workload_path: "cloud/workload"
    environments: {plan: "cloud-plan", apply: "cloud-apply"}
  aws:
    accounts: ["123456789012"]
    sso_profile: "magpie-audit"
    identities: []
    storage: ["s3://example-docs-live"]
  gcp:
    projects: ["example-project"]
    impersonate: "magpie-audit@example-project.iam.gserviceaccount.com"
    identities: ["ci-publisher"]
    storage: ["gs://example-docs-live"]
  azure:
    subscriptions: ["00000000-0000-0000-0000-000000000000"]
    tenant: "00000000-0000-0000-0000-000000000000"
    identities: []
    storage: ["https://exampledocs.blob.core.windows.net/live"]
"""


def _config_md(hardening_yaml: str, other: str = "  ci_runner_audit:\n    extra_repos: []\n") -> str:
    """A repo-health-config.md whose fence holds `hardening_yaml` under repo_health.hardening."""
    block = textwrap.indent(hardening_yaml, "    ") if hardening_yaml.strip() else ""
    return f"# Repo-health audit configuration\n\nProse.\n\n```yaml\nrepo_health:\n{other}  hardening:\n{block}```\n"


def _check(hardening_yaml: str) -> tuple[HardeningConfig, list[str]]:
    return validate(loads(hardening_yaml), "cfg.md")


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# --------------------------------------------------------------------------- defaults


def test_absent_block_means_the_defaults() -> None:
    config, errors = validate(None)
    assert errors == []
    assert config == HardeningConfig()
    assert config.management_model is None
    assert config.admin_contact is None
    assert config.check_interval_days == DEFAULT_CHECK_INTERVAL_DAYS == 28
    assert config.share_state is False
    assert config.opt_out == {}
    assert config.opt_out_categories == []
    assert config.priority_overrides == {}
    assert config.cloud.as_dict() == {"iac": None, "aws": None, "gcp": None, "azure": None}


def test_null_values_take_the_defaults() -> None:
    config, errors = _check("check_interval_days: null\nshare_state: ~\nopt_out:\ncloud: {}\n")
    assert errors == []
    assert config == HardeningConfig()


def test_zero_interval_turns_the_suggestion_off() -> None:
    config, errors = _check("check_interval_days: 0")
    assert errors == []
    assert config.check_interval_days == 0


def test_full_block_is_read() -> None:
    config, errors = _check(FULL)
    assert errors == []
    assert config.management_model == "delegated"
    assert config.admin_contact == "#platform-team"
    assert config.check_interval_days == 14
    assert config.share_state is True
    assert config.opt_out == {
        "H-BR-08": OptOut("H-BR-08", "web-UI merges are common; revisit next year", date(2027, 6, 30)),
        "H-MN-01": OptOut("H-MN-01", "no monitoring service"),
    }
    assert config.opt_out_categories == [CategoryOptOut("H-RL")]
    assert config.priority_overrides == {"H-MN-02": 1, "H-BR-03": 4}
    iac = config.cloud.iac
    assert iac is not None
    assert (iac.tool, iac.repository, iac.access_path, iac.workload_path) == ("opentofu", "example/infra", "cloud/access", "cloud/workload")
    assert iac.environments == {"plan": "cloud-plan", "apply": "cloud-apply"}
    assert config.cloud.aws is not None and config.cloud.aws.accounts == ["123456789012"]
    assert config.cloud.gcp is not None and config.cloud.gcp.identities == ["ci-publisher"]
    assert config.cloud.azure is not None and config.cloud.azure.tenant == "00000000-0000-0000-0000-000000000000"


def test_a_provider_with_only_some_keys_gets_empty_defaults() -> None:
    config, errors = _check("cloud:\n  aws: {sso_profile: audit}\n")
    assert errors == []
    assert config.cloud.aws is not None
    assert (config.cloud.aws.accounts, config.cloud.aws.identities, config.cloud.aws.storage) == ([], [], [])
    assert config.cloud.gcp is None


def test_the_template_block_is_valid_and_all_defaults() -> None:
    block = read_block(TEMPLATE)
    assert block.present and block.errors == []
    config, errors = validate(block.raw)
    assert errors == []
    assert config == HardeningConfig()


def test_the_template_cloud_example_is_valid_once_uncommented() -> None:
    lines = TEMPLATE.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == "#   cloud:")
    example: list[str] = []
    for line in lines[start:]:
        if not line.strip().startswith("#"):
            break
        example.append(line.strip()[2:])
    config, errors = validate(loads("\n".join(example)))
    assert errors == []
    assert config.cloud.iac is not None and config.cloud.azure is not None


def test_the_template_publish_example_is_valid_once_uncommented() -> None:
    lines = TEMPLATE.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == "#   publish:")
    example: list[str] = []
    for line in lines[start:]:
        if not line.strip().startswith("#"):
            break
        example.append(line.strip()[2:])
    config, errors = validate(loads("\n".join(example)))
    assert errors == []
    assert config.publish is not None
    assert config.publish.reviewers == ["alice", "bob"]
    assert config.publish.release_tags == ["v*"]


# --------------------------------------------------------------------------- invalid values


@pytest.mark.parametrize(
    ("block", "key", "words"),
    [
        ("colour: blue", "colour", "unknown key"),
        ("publish:\n  reviewers: [alice]", "publish.reviewers", "cannot approve it"),
        ("publish:\n  reviewers: [a, b, c, d, e, f, g]", "publish.reviewers", "at most 6"),
        ("publish:\n  reviewers: [alice, 'bad login']", "publish.reviewers[1]", "GitHub login"),
        ("publish:\n  registry: npm", "publish.registry", "must be one of pypi"),
        ("publish:\n  release_tags: ['v* x']", "publish.release_tags[0]", "tag name pattern"),
        ("publish:\n  tag_regex: 'v[0-9'", "publish.tag_regex", "not a regular expression"),
        ("publish:\n  release_managers_team: 'Release Managers'", "publish.release_managers_team", "team slug"),
        ("publish:\n  token: x", "publish.token", "unknown key"),
        ("management_model: admin", "management_model", "must be one of asf, self-admin, delegated"),
        ("admin_contact: ''", "admin_contact", "non-empty string"),
        ("admin_contact: [a]", "admin_contact", "non-empty string"),
        ("check_interval_days: -1", "check_interval_days", "whole number of days"),
        ("check_interval_days: weekly", "check_interval_days", "whole number of days"),
        ("check_interval_days: true", "check_interval_days", "whole number of days"),
        ("share_state: yes", "share_state", "true or false"),
        ("opt_out: [H-BR-08]", "opt_out", "must be a mapping"),
        ("opt_out:\n  BR-08: {reason: x}", "opt_out.BR-08", "not a measure ID"),
        ("opt_out:\n  H-XX-01: {reason: x}", "opt_out.H-XX-01", "unknown category H-XX"),
        ("opt_out:\n  H-BR-08: {until: 2027-01-01}", "opt_out.H-BR-08.reason", "a reason is required"),
        ("opt_out:\n  H-BR-08: {reason: '  '}", "opt_out.H-BR-08.reason", "a reason is required"),
        ("opt_out:\n  H-BR-08: {reason: 7}", "opt_out.H-BR-08.reason", "a reason is required"),
        ("opt_out:\n  H-BR-08:", "opt_out.H-BR-08.reason", "a reason is required"),
        ("opt_out:\n  H-BR-08: because", "opt_out.H-BR-08", "must be a mapping"),
        ("opt_out:\n  H-BR-08: {reason: x, until: next year}", "opt_out.H-BR-08.until", "ISO date"),
        ("opt_out:\n  H-BR-08: {reason: x, until: 20270630}", "opt_out.H-BR-08.until", "ISO date"),
        ("opt_out:\n  H-BR-08: {reason: x, until: 2027-02-30}", "opt_out.H-BR-08.until", "not a valid date"),
        ("opt_out:\n  H-BR-08: {reason: x, by: me}", "opt_out.H-BR-08.by", "unknown key"),
        ("opt_out_categories: H-BR", "opt_out_categories", "must be a list"),
        ("opt_out_categories: [BR]", "opt_out_categories[0]", "unknown category"),
        ("opt_out_categories: [H-BR, H-BR]", "opt_out_categories[1]", "listed twice"),
        ("priority_overrides: {H-BR-01: 0}", "priority_overrides.H-BR-01", "1 to 5"),
        ("priority_overrides: {H-BR-01: 6}", "priority_overrides.H-BR-01", "1 to 5"),
        ("priority_overrides: {H-BR-01: high}", "priority_overrides.H-BR-01", "critical, essential"),
        ("project_type: library", "project_type", "quiet, active, publishing, infrastructure"),
        ("target_level: 0", "target_level", "1 to 5"),
        ("target_level: everything", "target_level", "critical, essential"),
        ("review_policy: lazy", "review_policy", "rtc, ctr"),
        ("priority_overrides: {first: 1}", "priority_overrides.first", "not a measure ID"),
        ("cloud: [aws]", "cloud", "must be a mapping"),
        ("cloud: {oracle: {}}", "cloud.oracle", "unknown key"),
        ("cloud: {iac: {repository: a/b}}", "cloud.iac.tool", "is required"),
        ("cloud: {iac: {tool: pulumi}}", "cloud.iac.tool", "terraform, opentofu"),
        ("cloud: {iac: {tool: terraform, repository: infra}}", "cloud.iac.repository", "owner/name"),
        ("cloud: {iac: {tool: terraform, access_path: /etc/cloud}}", "cloud.iac.access_path", "relative"),
        ("cloud: {iac: {tool: terraform, workload_path: ../other}}", "cloud.iac.workload_path", "relative"),
        ("cloud: {iac: {tool: terraform, access_path: c, workload_path: c/}}", "cloud.iac.workload_path", "must differ"),
        ("cloud: {iac: {tool: terraform, environments: {plan: p}}}", "cloud.iac.environments.apply", "is required"),
        ("cloud: {iac: {tool: terraform, environments: {plan: e, apply: e}}}", "cloud.iac.environments.apply", "must differ"),
        ("cloud: {iac: {tool: terraform, environments: {plan: p, apply: a, check: c}}}", "cloud.iac.environments.check", "unknown key"),
        ("cloud: {aws: {accounts: ['1234']}}", "cloud.aws.accounts[0]", "12-digit"),
        ("cloud: {aws: {accounts: [12345678901]}}", "cloud.aws.accounts[0]", "quote it"),
        ("cloud: {aws: {accounts: ['123456789012', '123456789012']}}", "cloud.aws.accounts[1]", "listed twice"),
        ("cloud: {aws: {accounts: '123456789012'}}", "cloud.aws.accounts", "must be a list"),
        ("cloud: {aws: {storage: ['https://bucket']}}", "cloud.aws.storage[0]", "s3://"),
        ("cloud: {aws: {secret_key: x}}", "cloud.aws.secret_key", "unknown key"),
        ("cloud: {gcp: {projects: [Bad_Project]}}", "cloud.gcp.projects[0]", "project ID"),
        ("cloud: {gcp: {impersonate: audit}}", "cloud.gcp.impersonate", "service account email"),
        ("cloud: {gcp: {storage: ['s3://x-bucket']}}", "cloud.gcp.storage[0]", "gs://"),
        ("cloud: {azure: {subscriptions: [abc]}}", "cloud.azure.subscriptions[0]", "UUID"),
        ("cloud: {azure: {tenant: contoso}}", "cloud.azure.tenant", "UUID"),
        ("cloud: {azure: {storage: ['http://plain']}}", "cloud.azure.storage[0]", "https://"),
        ("cloud: {azure: {identities: ['']}}", "cloud.azure.identities[0]", "non-empty string"),
        ("confirm: [H-MN-06]", "confirm", "must be a mapping"),
        ("confirm:\n  MN-06: {by: owner, date: 2026-06-01}", "confirm.MN-06", "not a measure ID"),
        ("confirm:\n  H-MN-06: {by: owner}", "confirm.H-MN-06.date", "a date is required"),
        ("confirm:\n  H-MN-06: {by: owner, date: soon}", "confirm.H-MN-06.date", "ISO date"),
        ("confirm:\n  H-MN-06: {by: owner, date: 2026-06-01, until: 2026-01-01}", "confirm.H-MN-06.until", "before the confirmation date"),
        ("confirm:\n  H-MN-06: {by: 7, date: 2026-06-01}", "confirm.H-MN-06.by", "role or handle"),
        ("confirm:\n  H-MN-06: {by: owner, date: 2026-06-01, token: x}", "confirm.H-MN-06.token", "unknown key"),
        ("github_enterprise: maybe", "github_enterprise", "true or false"),
        ("owner_type: team", "owner_type", "user, organization"),
    ],
)
def test_each_invalid_value_is_named(block: str, key: str, words: str) -> None:
    _, errors = _check(block)
    wanted = f"cfg.md: repo_health.hardening.{key}: "
    assert any(error.startswith(wanted) and words in error for error in errors), errors


def test_a_non_mapping_block_is_refused() -> None:
    _, errors = validate(["a"], "cfg.md")
    assert errors == ["cfg.md: repo_health.hardening: must be a mapping, got a list"]


def test_an_invalid_key_keeps_its_default_and_the_rest_is_read() -> None:
    config, errors = _check("check_interval_days: -3\nshare_state: true\nopt_out: {H-BR-08: {reason: x}, H-BR-09: {}}")
    assert len(errors) == 2
    assert config.check_interval_days == 28
    assert config.share_state is True
    assert set(config.opt_out) == {"H-BR-08"}


def test_contact_warning_for_models_that_route_requests(tmp_path: Path) -> None:
    path = _write(tmp_path / "c.md", _config_md("management_model: asf\n"))
    loaded = load_files(path, None)
    assert loaded.ok
    assert len(loaded.warnings) == 1 and "admin_contact: unset while management_model is asf" in loaded.warnings[0]
    path = _write(tmp_path / "s.md", _config_md("management_model: self-admin\n"))
    assert load_files(path, None).warnings == []


# --------------------------------------------------------------------------- expiry


def test_until_holds_through_its_day_and_expires_after() -> None:
    entry = OptOut("H-BR-08", "x", date(2027, 6, 30))
    assert not entry.expired(date(2027, 6, 29))
    assert not entry.expired(date(2027, 6, 30))
    assert entry.expired(date(2027, 7, 1))
    assert not OptOut("H-BR-09", "x").expired(date(2999, 1, 1))


def test_expired_opt_outs_lists_only_the_past_ones_sorted() -> None:
    config, errors = _check(
        "opt_out:\n"
        "  H-SC-02: {reason: a, until: 2026-01-01}\n"
        "  H-BR-08: {reason: b, until: 2026-12-11}\n"
        "  H-BR-01: {reason: c, until: 2026-12-12}\n"
        "  H-WF-04: {reason: d}\n"
    )
    assert errors == []
    assert config.expired_opt_outs(date(2026, 12, 12)) == ["H-BR-08", "H-SC-02"]
    assert config.expired_opt_outs(date(2025, 1, 1)) == []


# --------------------------------------------------------------------------- reading files


def test_block_is_found_only_under_repo_health(tmp_path: Path) -> None:
    path = _write(tmp_path / "c.md", "```yaml\nother:\n  hardening:\n    share_state: true\n```\n")
    assert read_block(path).present is False
    assert load_files(path, None).config == HardeningConfig()


def test_other_families_settings_are_not_parsed(tmp_path: Path) -> None:
    other = "  ci_runner_audit:\n    weird: |\n      block scalar the subset refuses\n"
    path = _write(tmp_path / "c.md", _config_md("share_state: true\n", other))
    loaded = load_files(path, None)
    assert loaded.ok, loaded.errors
    assert loaded.config.share_state is True


def test_yaml_errors_name_the_file_line(tmp_path: Path) -> None:
    path = _write(tmp_path / "c.md", _config_md("share_state: true\nshare_state: false\n"))
    loaded = load_files(path, None)
    # Line 1 heading, 3 prose, 5 fence, 6 repo_health, 7-8 ci_runner_audit, 9 hardening, 10-11 the keys.
    assert loaded.errors == [f"{path}: repo_health.hardening: line 11: duplicate key 'share_state'"]


def test_unreadable_file_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "c.md"
    path.write_bytes(b"\xff\xfe\x00")
    assert "cannot be read" in load_files(path, None).errors[0]


# --------------------------------------------------------------------------- personal layer


def _repo(tmp_path: Path, committed: str | None, personal: str | None) -> Path:
    """An unadopted git repository: personal layer at <git-common-dir>/apache-magpie/."""
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    if committed is not None:
        _write(root / ".apache-magpie-overrides" / "repo-health-config.md", _config_md(committed))
    if personal is not None:
        _write(root / ".git" / "apache-magpie" / "repo-health-config.md", _config_md(personal))
    return root


COMMITTED = """\
management_model: self-admin
check_interval_days: 14
opt_out:
  H-BR-08: {reason: committed reason, until: 2027-06-30}
opt_out_categories: [H-RL]
priority_overrides: {H-BR-01: 2}
"""


def test_personal_copy_adds_opt_outs_marked_personal(tmp_path: Path) -> None:
    root = _repo(tmp_path, COMMITTED, "opt_out:\n  H-MN-01: {reason: local runs only, until: 2027-01-31}\nopt_out_categories: [H-CL]\n")
    loaded = load(root)
    assert loaded.ok, loaded.errors
    assert loaded.warnings == []
    assert loaded.committed == ".apache-magpie-overrides/repo-health-config.md"
    assert loaded.personal == ".git/apache-magpie/repo-health-config.md"
    assert loaded.config.opt_out["H-BR-08"].personal is False
    assert loaded.config.opt_out["H-MN-01"] == OptOut("H-MN-01", "local runs only", date(2027, 1, 31), personal=True)
    assert loaded.config.opt_out_categories == [CategoryOptOut("H-RL"), CategoryOptOut("H-CL", personal=True)]
    assert loaded.config.check_interval_days == 14


def test_personal_copy_cannot_change_other_keys(tmp_path: Path) -> None:
    personal = "management_model: delegated\ncheck_interval_days: 0\nshare_state: true\npriority_overrides: {H-BR-01: 1}\ncloud: {aws: {sso_profile: x}}\n"
    loaded = load(_repo(tmp_path, COMMITTED, personal))
    assert loaded.ok
    config = loaded.config
    assert (config.management_model, config.check_interval_days, config.share_state) == ("self-admin", 14, False)
    assert config.priority_overrides == {"H-BR-01": 2}
    assert config.cloud.aws is None
    ignored = sorted(w.split("repo_health.hardening.")[1].split(":")[0] for w in loaded.warnings)
    assert ignored == ["check_interval_days", "cloud", "management_model", "priority_overrides", "share_state"]


def test_personal_copy_repeating_committed_values_is_quiet(tmp_path: Path) -> None:
    loaded = load(_repo(tmp_path, COMMITTED, COMMITTED))
    assert loaded.ok and loaded.warnings == []
    assert all(not entry.personal for entry in loaded.config.opt_out.values())
    assert loaded.config.opt_out_categories == [CategoryOptOut("H-RL")]


def test_personal_copy_cannot_remove_or_rewrite_a_committed_opt_out(tmp_path: Path) -> None:
    loaded = load(_repo(tmp_path, COMMITTED, "opt_out:\n  H-BR-08: {reason: mine, until: 2030-01-01}\nopt_out_categories: []\n"))
    assert loaded.config.opt_out["H-BR-08"] == OptOut("H-BR-08", "committed reason", date(2027, 6, 30))
    assert loaded.config.opt_out_categories == [CategoryOptOut("H-RL")]
    assert len(loaded.warnings) == 1 and "opt_out.H-BR-08: ignored" in loaded.warnings[0]


def test_personal_copy_with_errors_adds_nothing(tmp_path: Path) -> None:
    loaded = load(_repo(tmp_path, COMMITTED, "opt_out:\n  H-MN-01: {reason: ok}\n  H-MN-02: {until: 2027-01-01}\n"))
    assert not loaded.ok
    assert loaded.errors[0].startswith(".git/apache-magpie/repo-health-config.md: repo_health.hardening.opt_out.H-MN-02.reason")
    assert set(loaded.config.opt_out) == {"H-BR-08"}


def test_personal_only_project_takes_its_opt_outs_and_defaults(tmp_path: Path) -> None:
    loaded = load(_repo(tmp_path, None, "check_interval_days: 7\nopt_out: {H-MN-01: {reason: r}}\n"))
    assert loaded.committed is None
    assert loaded.config.check_interval_days == 28
    assert loaded.config.opt_out["H-MN-01"].personal is True
    assert len(loaded.warnings) == 1


def test_no_files_at_all_is_valid_defaults(tmp_path: Path) -> None:
    loaded = load(_repo(tmp_path, None, None))
    assert loaded.ok and loaded.config == HardeningConfig()
    assert (loaded.committed, loaded.personal) == (None, None)


def test_adopted_repository_reads_the_in_tree_personal_layer(tmp_path: Path) -> None:
    root = _repo(tmp_path, COMMITTED, None)
    (root / ".apache-magpie.lock").write_text("lock\n")
    _write(root / ".apache-magpie-local" / "repo-health-config.md", _config_md("opt_out: {H-DP-01: {reason: r}}\n"))
    loaded = load(root)
    assert loaded.personal == ".apache-magpie-local/repo-health-config.md"
    assert loaded.config.opt_out["H-DP-01"].personal is True


# --------------------------------------------------------------------------- CLI


def test_cli_prints_config_and_expired_opt_outs(tmp_path: Path) -> None:
    root = _repo(tmp_path, COMMITTED, None)
    result, code = cli.run(["hardening", "--project-root", str(root), "--today", "2027-07-01"])
    assert code == 0
    assert result["ok"] is True
    assert result["expired_opt_outs"] == ["H-BR-08"]
    assert result["config"]["opt_out"]["H-BR-08"] == {"reason": "committed reason", "until": "2027-06-30", "personal": False}
    json.dumps(result)


def test_cli_exits_1_on_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _write(tmp_path / "c.md", _config_md("share_state: maybe\n"))
    assert cli.main(["hardening", "--file", str(path), "--today", "2026-12-12"]) == 1
    printed = json.loads(capsys.readouterr().out)
    assert printed["ok"] is False and "share_state" in printed["errors"][0]


def test_cli_checks_the_template() -> None:
    result, code = cli.run(["hardening", "--file", str(TEMPLATE)])
    assert code == 0 and result["errors"] == []


@pytest.mark.parametrize("argv", [["hardening", "--today", "tomorrow"], ["hardening", "--file", "/nonexistent/x.md"], []])
def test_cli_usage_errors_exit_2(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        cli.run(argv)
    assert caught.value.code == 2


def test_project_type_target_level_and_review_policy_are_read(tmp_path: Path) -> None:
    text = "project_type: publishing\ntarget_level: standard\nreview_policy: ctr\npriority_overrides: {H-BR-08: essential, H-MN-05: 4}\n"
    loaded = load(_repo(tmp_path, text, None))
    assert loaded.ok, loaded.errors
    config = loaded.config
    assert (config.project_type, config.target_level, config.review_policy) == ("publishing", 3, "ctr")
    assert config.priority_overrides == {"H-BR-08": 2, "H-MN-05": 4}
    assert config.as_dict()["target_level"] == 3


def test_project_type_and_review_policy_default_to_unset(tmp_path: Path) -> None:
    config = load(_repo(tmp_path, "management_model: self-admin\n", None)).config
    assert (config.project_type, config.target_level, config.review_policy) == (None, None, None)


def test_personal_copy_cannot_change_the_project_type(tmp_path: Path) -> None:
    committed = "project_type: active\nreview_policy: rtc\n"
    loaded = load(_repo(tmp_path, committed, "project_type: quiet\nreview_policy: ctr\ntarget_level: 1\n"))
    assert (loaded.config.project_type, loaded.config.review_policy, loaded.config.target_level) == ("active", "rtc", None)
    ignored = sorted(w.split("repo_health.hardening.")[1].split(":")[0] for w in loaded.warnings)
    assert ignored == ["project_type", "review_policy", "target_level"]


# --------------------------------------------------------------------------- confirmations and GitHub ownership

CONFIRMED = """\
github_enterprise: true
owner_type: organization
confirm:
  H-MN-06: {by: "enterprise owner (@octo-owner)", date: 2026-06-01}
  H-MN-07: {by: "@octo-owner", date: 2026-06-01, until: 2026-12-31}
"""


def test_confirmations_and_github_ownership_are_read(tmp_path: Path) -> None:
    loaded = load(_repo(tmp_path, CONFIRMED, None))
    assert loaded.ok, loaded.errors
    config = loaded.config
    assert (config.github_enterprise, config.owner_type) == (True, "organization")
    assert config.confirm["H-MN-06"] == Confirmation("H-MN-06", "enterprise owner (@octo-owner)", date(2026, 6, 1))
    assert config.as_dict()["confirm"] == {
        "H-MN-06": {"by": "enterprise owner (@octo-owner)", "date": "2026-06-01", "until": None, "personal": False},
        "H-MN-07": {"by": "@octo-owner", "date": "2026-06-01", "until": "2026-12-31", "personal": False},
    }


def test_confirmation_without_by_is_left_for_the_audit_to_refuse() -> None:
    config, errors = _check("confirm:\n  H-MN-06: {date: 2026-06-01}\n")
    assert errors == []
    assert config.confirm["H-MN-06"].by is None


def test_github_ownership_defaults_to_unset() -> None:
    config, _ = validate(None)
    assert (config.github_enterprise, config.owner_type, config.confirm) == (None, None, {})
    assert config.as_dict()["github_enterprise"] is None


def test_personal_confirmation_is_kept_marked_personal(tmp_path: Path) -> None:
    personal = 'confirm:\n  H-MN-06: {by: me, date: 2026-06-01}\n  H-CL-13: {by: "@me", date: 2026-06-01}\n'
    loaded = load(_repo(tmp_path, CONFIRMED, personal))
    assert loaded.ok, loaded.errors
    assert loaded.config.confirm["H-MN-06"].personal is False
    assert loaded.config.confirm["H-MN-06"].by == "enterprise owner (@octo-owner)"
    assert loaded.config.confirm["H-CL-13"] == Confirmation("H-CL-13", "@me", date(2026, 6, 1), personal=True)
    assert len(loaded.warnings) == 1 and "confirm.H-MN-06: ignored" in loaded.warnings[0]


def test_personal_copy_cannot_change_github_ownership_and_keeps_publish(tmp_path: Path) -> None:
    committed = CONFIRMED + "publish:\n  reviewers: [alice, bob]\n"
    loaded = load(_repo(tmp_path, committed, "github_enterprise: false\nowner_type: user\n"))
    assert (loaded.config.github_enterprise, loaded.config.owner_type) == (True, "organization")
    assert loaded.config.publish is not None and loaded.config.publish.reviewers == ["alice", "bob"]
    ignored = sorted(w.split("repo_health.hardening.")[1].split(":")[0] for w in loaded.warnings)
    assert ignored == ["github_enterprise", "owner_type"]


# --------------------------------------------------------------------------- cloud states


@pytest.mark.parametrize(
    ("raw", "state"),
    [
        ("", "unanswered"),
        ("cloud:\n", "unanswered"),
        ("cloud: {}\n", "unanswered"),
        ('cloud:\n  iac: {tool: opentofu, repository: "example/infra"}\n', "unanswered"),
        ("cloud: none\n", "none"),
        ('cloud:\n  aws: {accounts: ["123456789012"]}\n', "providers"),
    ],
)
def test_cloud_states(raw: str, state: str) -> None:
    config, errors = _check(raw)
    assert errors == []
    assert config.cloud.state == state
    assert config.as_dict()["cloud_state"] == state


def test_cloud_none_keeps_every_provider_unset() -> None:
    config, _ = _check("cloud: none\ncloud_answered: 2026-12-23\n")
    as_dict = config.as_dict()
    assert as_dict["cloud"] == {"iac": None, "aws": None, "gcp": None, "azure": None}
    assert as_dict["cloud_state"] == "none"
    assert as_dict["cloud_answered"] == "2026-12-23"


def test_cloud_answered_is_an_iso_date() -> None:
    config, errors = _check("cloud: none\ncloud_answered: 2026-12-23\n")
    assert errors == [] and config.cloud.answered == date(2026, 12, 23)
    config, errors = _check("cloud: none\ncloud_answered: yesterday\n")
    assert len(errors) == 1 and "cloud_answered" in errors[0]
    assert _check("")[0].as_dict()["cloud_answered"] is None


def test_cloud_other_strings_are_errors() -> None:
    _, errors = _check("cloud: none\ncloud_answered: 2026-12-23\n")
    assert errors == []
    for bad in ("aws", "all"):
        _, errors = _check(f"cloud: {bad}\n")
        assert len(errors) == 1
        assert errors[0].startswith("cfg.md: repo_health.hardening.cloud: must be 'none' or a mapping of providers")


def test_aws_iam_users_mapping() -> None:
    config, errors = _check("cloud:\n  aws:\n    iam_users:\n      ci-release: [ci-bot]\n")
    assert errors == []
    assert config.cloud.aws is not None and config.cloud.aws.iam_users == {"ci-release": ["ci-bot"]}
    assert config.as_dict()["cloud"]["aws"]["iam_users"] == {"ci-release": ["ci-bot"]}
    _, errors = _check("cloud:\n  aws:\n    iam_users:\n      ci-release: ci-bot\n")
    assert len(errors) == 1 and "cloud.aws.iam_users" in errors[0]
    _, errors = _check("cloud:\n  aws:\n    iam_users:\n      ci-release: [1]\n")
    assert len(errors) == 1 and "cloud.aws.iam_users" in errors[0]
    bare = _check("cloud:\n  aws: {sso_profile: audit}\n")[0].cloud.aws
    assert bare is not None and bare.iam_users == {}


def test_azure_identity_mappings() -> None:
    uuid = "11111111-1111-1111-1111-111111111111"
    config, errors = _check(
        "cloud:\n  azure:\n    identities:\n"
        f"      - {uuid}\n"
        f"      - {{client_id: {uuid}, kind: app}}\n"
        "      - {name: ci-mi, kind: managed-identity, resource_group: rg-ci}\n"
    )
    assert errors == []
    assert config.cloud.azure is not None
    assert config.cloud.azure.identities == [
        uuid,
        {"client_id": uuid, "kind": "app"},
        {"name": "ci-mi", "kind": "managed-identity", "resource_group": "rg-ci"},
    ]
    assert config.as_dict()["cloud"]["azure"]["identities"][1] == {"client_id": uuid, "kind": "app"}
    for bad, path in (
        ("{client_id: abc, kind: app}", "cloud.azure.identities[0].client_id"),
        ("{kind: app}", "cloud.azure.identities[0].client_id"),
        ("{name: ci-mi, kind: managed-identity}", "cloud.azure.identities[0].resource_group"),
        ("{client_id: " + uuid + ", kind: user}", "cloud.azure.identities[0].kind"),
        ("{client_id: " + uuid + "}", "cloud.azure.identities[0].kind"),
        ("{client_id: " + uuid + ", kind: app, extra: 1}", "cloud.azure.identities[0].extra"),
        ("{name: ci-mi, kind: app}", "cloud.azure.identities[0].name"),
        ("[1]", "cloud.azure.identities[0]"),
        ("{name: a, kind: managed-identity, resource_group: rg-ci}", "cloud.azure.identities[0].name"),
        ("{name: 'ci mi', kind: managed-identity, resource_group: rg-ci}", "cloud.azure.identities[0].name"),
        ("{name: ci-mi, kind: managed-identity, resource_group: 'rg ci'}", "cloud.azure.identities[0].resource_group"),
        ("{name: ci-mi, kind: managed-identity, resource_group: 'rg-ci.'}", "cloud.azure.identities[0].resource_group"),
    ):
        _, errors = _check(f"cloud:\n  azure:\n    identities: [{bad}]\n")
        assert errors and any(path in error for error in errors), (bad, errors)


_VAULT = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/rg-security/providers/Microsoft.KeyVault/vaults/Acme-Widget-KV"


def test_azure_key_vaults_are_resource_ids() -> None:
    config, errors = _check(f'cloud:\n  azure:\n    key_vaults: ["{_VAULT}"]\n')
    assert errors == []
    assert config.cloud.azure is not None and config.cloud.azure.key_vaults == [_VAULT]
    assert config.as_dict()["cloud"]["azure"]["key_vaults"] == [_VAULT]
    for bad in ("acme-widget-kv", "https://acme-widget-kv.vault.azure.net", _VAULT.replace("KeyVault", "Storage")):
        _, errors = _check(f'cloud:\n  azure:\n    key_vaults: ["{bad}"]\n')
        assert len(errors) == 1 and "cloud.azure.key_vaults[0]" in errors[0] and "Key Vault resource ID" in errors[0]
    bare = _check("cloud:\n  azure: {tenant: 00000000-0000-0000-0000-000000000000}\n")[0].cloud.azure
    assert bare is not None and bare.key_vaults == []


def test_cloud_none_in_a_file_is_read_through_the_real_parser(tmp_path: Path) -> None:
    path = _write(tmp_path / "c.md", _config_md("cloud: none\ncloud_answered: 2026-12-23\n"))
    result, code = cli.run(["hardening", "--file", str(path)])
    assert code == 0
    assert (result["config"]["cloud_state"], result["config"]["cloud_answered"]) == ("none", "2026-12-23")


POLICY = """\
[cloud.aws]
buckets = ["example-docs-live"]
[cloud.aws.accounts]
"123456789012" = "magpie-audit"
"""


def _drift(tmp_path: Path, hardening_yaml: str, policy: str = POLICY) -> list[str]:
    config, errors = _check(hardening_yaml)
    assert errors == []
    return policy_drift_warnings(config.cloud, _write(tmp_path / "policy.toml", policy))


def test_policy_drift_warns_on_a_differing_bucket(tmp_path: Path) -> None:
    warnings = _drift(
        tmp_path,
        'cloud:\n  aws:\n    accounts: ["123456789012"]\n    sso_profile: magpie-audit\n    storage: ["s3://other-bucket"]\n',
    )
    assert len(warnings) == 1
    assert "other-bucket" in warnings[0] and "repo-health-config.md" in warnings[0] and "policy.toml" in warnings[0]


def test_policy_drift_is_silent_when_the_policy_lists_more_storage(tmp_path: Path) -> None:
    # The trail's log bucket goes in the policy only: the audit reads it, the project does not publish to it.
    yaml = 'cloud:\n  aws:\n    accounts: ["123456789012"]\n    sso_profile: magpie-audit\n    storage: ["s3://example-docs-live"]\n'
    policy = POLICY.replace('["example-docs-live"]', '["example-docs-live", "example-audit-logs"]')
    assert _drift(tmp_path, yaml, policy) == []
    azure = 'cloud:\n  azure:\n    storage: ["https://acmelive.blob.core.windows.net/x"]\n'
    assert _drift(tmp_path, azure, '[cloud.azure]\nstorage_accounts = ["acmelive", "acmelogs"]\n') == []


def test_policy_drift_names_only_the_storage_the_policy_lacks(tmp_path: Path) -> None:
    yaml = 'cloud:\n  aws:\n    accounts: ["123456789012"]\n    sso_profile: magpie-audit\n    storage: ["s3://example-docs-live", "s3://other-bucket"]\n'
    [warning] = _drift(tmp_path, yaml)
    assert "other-bucket" in warning and "example-docs-live" not in warning.split("lacks", 1)[-1]


def test_policy_drift_is_silent_when_in_step(tmp_path: Path) -> None:
    yaml = 'cloud:\n  aws:\n    accounts: ["123456789012"]\n    sso_profile: magpie-audit\n    storage: ["s3://example-docs-live"]\n'
    assert _drift(tmp_path, yaml) == []
    assert _drift(tmp_path, "cloud: none\n", policy="") == []


def test_policy_drift_warns_on_account_profile_and_missing_table(tmp_path: Path) -> None:
    assert len(_drift(tmp_path, 'cloud:\n  aws:\n    accounts: ["999999999999"]\n    sso_profile: other\n', POLICY)) == 2
    gcp = 'cloud:\n  gcp:\n    projects: ["example-project"]\n'
    warnings = _drift(tmp_path, gcp)
    assert len(warnings) == 1 and "cloud.gcp" in warnings[0]


_DRIFTING = 'cloud:\n  aws:\n    accounts: ["123456789012"]\n    sso_profile: magpie-audit\n    storage: ["s3://other-bucket"]\n'


def test_hardening_command_reports_policy_drift(tmp_path: Path) -> None:
    config = _write(tmp_path / "c.md", _config_md(_DRIFTING))
    policy = _write(tmp_path / "policy.toml", POLICY)
    result, code = cli.run(["hardening", "--file", str(config), "--vetted-ops-policy", str(policy)])
    assert code == 0
    assert len(result["warnings"]) == 1 and "other-bucket" in result["warnings"][0]


def test_hardening_command_without_a_policy_file_is_silent(tmp_path: Path) -> None:
    config = _write(tmp_path / "c.md", _config_md(_DRIFTING))
    result, code = cli.run(["hardening", "--file", str(config), "--vetted-ops-policy", str(tmp_path / "missing.toml")])
    assert code == 0 and result["warnings"] == []
    root = _repo(tmp_path / "proj", _DRIFTING, None)
    result, code = cli.run(["hardening", "--project-root", str(root)])
    assert code == 0 and result["warnings"] == []


def test_hardening_command_with_unreadable_policy_warns(tmp_path: Path) -> None:
    config = _write(tmp_path / "c.md", _config_md(_DRIFTING))
    policy = _write(tmp_path / "policy.toml", "this is [not toml")
    result, code = cli.run(["hardening", "--file", str(config), "--vetted-ops-policy", str(policy)])
    assert code == 0
    assert len(result["warnings"]) == 1 and "policy.toml" in result["warnings"][0]


def test_policy_drift_accepts_several_accounts_with_different_profiles(tmp_path: Path) -> None:
    policy = POLICY + '"210987654321" = "second-profile"\n'
    yaml = 'cloud:\n  aws:\n    accounts: ["123456789012", "210987654321"]\n    sso_profile: second-profile\n'
    assert _drift(tmp_path, yaml, policy) == []
    assert len(_drift(tmp_path, yaml.replace("second-profile", "unknown"), policy)) == 1


def test_hardening_command_with_a_non_table_policy_cloud_warns(tmp_path: Path) -> None:
    config = _write(tmp_path / "c.md", _config_md(_DRIFTING))
    policy = _write(tmp_path / "policy.toml", 'cloud = "x"\n')
    result, code = cli.run(["hardening", "--file", str(config), "--vetted-ops-policy", str(policy)])
    assert code == 0
    assert len(result["warnings"]) == 1 and "policy.toml" in result["warnings"][0] and "cloud" in result["warnings"][0]


def test_hardening_command_with_a_string_for_buckets_warns(tmp_path: Path) -> None:
    config = _write(tmp_path / "c.md", _config_md(_DRIFTING))
    policy = _write(tmp_path / "policy.toml", POLICY.replace('["example-docs-live"]', '"other-bucket"'))
    result, code = cli.run(["hardening", "--file", str(config), "--vetted-ops-policy", str(policy)])
    assert code == 0
    assert len(result["warnings"]) == 1 and "policy.toml" in result["warnings"][0] and "buckets" in result["warnings"][0]


def test_policy_drift_compares_key_vaults_ignoring_case(tmp_path: Path) -> None:
    yaml = f'cloud:\n  azure:\n    key_vaults: ["{_VAULT}"]\n'
    in_step = f'[cloud.azure]\nkey_vaults = ["{_VAULT.lower()}"]\n'
    assert _drift(tmp_path, yaml, in_step) == []
    warnings = _drift(tmp_path, yaml, "[cloud.azure]\nkey_vaults = []\n")
    assert len(warnings) == 1 and "cloud.azure.key_vaults" in warnings[0] and "unset" in warnings[0]
    other = _VAULT.replace("Acme-Widget-KV", "other-kv").lower()
    assert len(_drift(tmp_path, yaml, f'[cloud.azure]\nkey_vaults = ["{other}"]\n')) == 1
    # A vault the policy lists and the configuration does not is harmless: no warning.
    assert _drift(tmp_path, yaml, f'[cloud.azure]\nkey_vaults = ["{_VAULT.lower()}", "{other}"]\n') == []
    assert len(_drift(tmp_path, yaml, '[cloud.azure]\nkey_vaults = "x"\n')) == 1
