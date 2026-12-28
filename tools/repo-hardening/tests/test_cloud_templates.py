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
"""Structure of the cloud configuration templates the apply skill drafts from.

The HCL is checked as text, the workflows with the YAML subset the file checks
use.  ``terraform`` / ``tofu`` validation runs only when
``MAGPIE_CLOUD_TEMPLATES_VALIDATE`` is set, because ``init`` downloads
providers: ``1`` validates with each tool on PATH and skips a missing one,
a tool name (``terraform`` or ``tofu``, as the ``cloud-templates`` workflow
sets it) validates with that tool alone and fails when it is missing.
zizmor runs offline when it is installed.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from repo_hardening.yaml_subset import loads

REPO_ROOT = Path(__file__).resolve().parents[3]
TEMPLATES = REPO_ROOT / "plugins/magpie-repo-health/skills/hardening-apply/templates/cloud"
PROVIDERS = ("aws", "gcp", "azure")
LAYERS = ("access", "workload")
COMMON_FILES = ("versions.tf", "versions.tofu", "backend.tf", "backend.hcl", "main.tf")
ACCESS_FILES = ("github.tf", "variables.tf", "state.tf", "outputs.tf")
WORKLOAD_TFVARS = ("aws", "gcp")
HCL_SUFFIXES = {".tf", ".tofu", ".hcl", ".tfvars"}
LOGIN_ACTIONS = ("aws-actions/configure-aws-credentials", "google-github-actions/auth")
LOGIN_JOBS = {"plan": "cloud-plan", "apply": "cloud-apply", "drift": "cloud-plan"}
PINNED_USES = re.compile(r"^\s*-?\s*uses:\s*([\w.-]+/[\w./-]+)@([0-9a-f]{40})\s+#\s*v\d", re.MULTILINE)
ANY_USES = re.compile(r"^\s*-?\s*uses:\s*(\S+)", re.MULTILINE)
STATIC_CREDENTIALS = re.compile(
    r"aws_iam_access_key|aws_iam_user\b|google_service_account_key|azuread_application_password"
    r"|azuread_service_principal_password|client_secret|secret_key\s*=|access_key\s*=|\bcredentials\s*="
)
# Federation and the plan and apply identities' trust: the access layer's alone.
ACCESS_TRUST = re.compile(
    r'resource\s+"(aws_iam_openid_connect_provider|google_iam_workload_identity_pool\w*'
    r'|azurerm_federated_identity_credential)"'
)
PLACEHOLDER = re.compile(r'"<([^">]+)>"')
BRACKETS = {"}": "{", "]": "[", ")": "("}


def hcl_files():
    return sorted(p for p in TEMPLATES.rglob("*") if p.suffix in HCL_SUFFIXES)


def workflow(provider):
    path = TEMPLATES / "workflows" / f"cloud-{provider}.yml"
    return path, path.read_text(encoding="utf-8")


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("layer", LAYERS)
def test_layer_files_present(provider, layer):
    directory = TEMPLATES / provider / layer
    expected = list(COMMON_FILES)
    if layer == "access":
        expected += ACCESS_FILES
    elif provider in WORKLOAD_TFVARS:
        expected.append("terraform.tfvars")
    missing = [name for name in expected if not (directory / name).is_file()]
    assert not missing, f"{provider}/{layer} lacks {missing}"


def test_readme_and_workflows_present():
    assert (TEMPLATES / "README.md").is_file()
    for provider in PROVIDERS:
        assert workflow(provider)[0].is_file()


def test_github_trust_inputs_are_shared_verbatim():
    texts = {provider: (TEMPLATES / provider / "access" / "github.tf").read_text() for provider in PROVIDERS}
    assert len(set(texts.values())) == 1, "github.tf differs between providers"
    text = texts["aws"]
    for name in ("github_repository_id", "github_owner_id", "plan_environment", "apply_environment"):
        assert f'variable "{name}"' in text
    assert "*" not in "".join(line for line in text.splitlines() if "environment:" in line)


def _providers_block(text):
    return sorted(re.findall(r'source\s*=\s*"([^"]+)"\s*\n\s*version\s*=\s*"([^"]+)"', text))


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("layer", LAYERS)
def test_terraform_and_opentofu_pin_the_same_providers(provider, layer):
    directory = TEMPLATES / provider / layer
    terraform = (directory / "versions.tf").read_text()
    tofu = (directory / "versions.tofu").read_text()
    assert _providers_block(terraform), "no pinned provider"
    assert _providers_block(terraform) == _providers_block(tofu)
    assert "required_version" in terraform and "required_version" in tofu
    assert "encryption {" not in terraform, "Terraform has no encryption block"


@pytest.mark.parametrize("path", hcl_files(), ids=lambda p: str(p.relative_to(TEMPLATES)))
def test_hcl_has_licence_header_and_no_static_credentials(path):
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# Licensed to the Apache Software Foundation"), "missing licence header"
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert not STATIC_CREDENTIALS.search(code), "static credential in a template"


@pytest.mark.parametrize("path", hcl_files(), ids=lambda p: str(p.relative_to(TEMPLATES)))
def test_hcl_brackets_are_balanced(path):
    # A cheap syntax check that always runs; `terraform validate` needs MAGPIE_CLOUD_TEMPLATES_VALIDATE.
    stack = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        for char in line:
            if char in "{[(":
                stack.append((char, number))
            elif char in BRACKETS:
                assert stack and stack[-1][0] == BRACKETS[char], f"line {number}: unmatched {char!r}"
                stack.pop()
    assert not stack, f"unclosed {stack[-1][0]!r} from line {stack[-1][1]}"


def test_every_placeholder_is_documented():
    readme = (TEMPLATES / "README.md").read_text(encoding="utf-8")
    found = {name for path in hcl_files() for name in PLACEHOLDER.findall(path.read_text(encoding="utf-8"))}
    assert found, "no <...> placeholders found"
    missing = sorted(name for name in found if f"`<{name}>`" not in readme)
    assert not missing, f"the README does not explain {missing}"


@pytest.mark.parametrize("provider", PROVIDERS)
def test_workload_layer_holds_no_access_trust(provider):
    # CI applies the workload layer: federation there would let the apply identity widen its own trust.
    for path in sorted((TEMPLATES / provider / "workload").glob("*.tf")):
        match = ACCESS_TRUST.search(path.read_text(encoding="utf-8"))
        assert not match, f"{provider}/workload/{path.name} declares {match.group(1)}"


@pytest.mark.parametrize("provider", PROVIDERS)
def test_state_backend_locks_and_keeps_versions(provider):
    state = (TEMPLATES / provider / "access" / "state.tf").read_text()
    backend = (TEMPLATES / provider / "workload" / "backend.tf").read_text()
    if provider == "aws":
        assert 'status = "Enabled"' in state and "aws:kms" in state
        assert "use_lockfile = true" in backend and "encrypt      = true" in backend
    elif provider == "gcp":
        assert re.search(r"versioning\s*{\s*enabled\s*=\s*true", state)
        assert 'public_access_prevention    = "enforced"' in state
        assert 'backend "gcs"' in backend
    else:
        assert re.search(r"versioning_enabled\s*=\s*true", state)
        assert re.search(r"change_feed_enabled\s*=\s*true", state)
        assert re.search(r"restore_policy\s*{\s*days\s*=\s*var\.state_version_retention_days - 1", state)
        assert "shared_access_key_enabled         = false" in state
        assert "use_oidc         = true" in backend


def test_aws_trust_is_exact_and_numeric():
    main = (TEMPLATES / "aws" / "access" / "main.tf").read_text()
    assert "StringLike" not in main.split('data "aws_iam_policy_document" "plan_state"')[0]
    for claim in (":aud", ":sub", ":repository_id", ":repository_owner_id"):
        assert f'variable = "${{local.oidc_host}}{claim}"' in main
    assert "local.github_subjects[each.key]" in main


def test_gcp_provider_condition_pins_numeric_ids():
    main = (TEMPLATES / "gcp" / "access" / "main.tf").read_text()
    assert "assertion.repository_id ==" in main
    assert "assertion.repository_owner_id ==" in main
    # Each service account trusts one exact subject, never a principal set.
    assert re.search(r'^\s*member\s*=\s*"principal://iam\.googleapis\.com/\$\{[^}]+\}/subject/', main, re.M)
    assert "principalSet://" not in main


def test_gcp_access_layer_enables_the_federation_apis():
    main = (TEMPLATES / "gcp" / "access" / "main.tf").read_text()
    state = (TEMPLATES / "gcp" / "access" / "state.tf").read_text()
    for api in ("iam", "iamcredentials", "sts", "storage", "cloudresourcemanager"):
        assert f'"{api}.googleapis.com"' in main
    assert "disable_on_destroy = false" in main
    for text in (main, state):
        assert "depends_on                  = [google_project_service.required]" in text or (
            "depends_on   = [google_project_service.required]" in text
        )


@pytest.mark.parametrize("provider", PROVIDERS)
def test_workflow_names_its_layer_directories_only_where_the_readme_says(provider):
    # Adopt and the README rewrite the directories in the `paths:` filters and
    # the two variables; every step must read the variables, so that list is complete.
    _, text = workflow(provider)
    doc = loads(text)
    access, workload = doc["env"]["ACCESS_DIR"], doc["env"]["WORKLOAD_DIR"]
    expected = [f"{access}/**", f"{workload}/**", ".github/workflows/cloud.yml"]
    for event in ("pull_request", "push"):
        assert doc["on"][event]["paths"] == expected, event
    for name, job in doc["jobs"].items():
        for step in job.get("steps", []):
            run = step.get("run", "")
            assert access not in run and workload not in run, f"{name}: names a layer directory"
            assert not re.search(r"-recursive\s+cloud\b", run), f"{name}: formats a fixed directory"


@pytest.mark.parametrize("provider", PROVIDERS)
def test_workflow_triggers_and_permissions(provider):
    _, text = workflow(provider)
    assert "pull_request_target" not in text
    doc = loads(text)
    assert set(doc["on"]) == {"pull_request", "push", "schedule"}
    assert doc["on"]["push"]["branches"] == ["main"]
    assert doc["permissions"] == {}
    for name, job in doc["jobs"].items():
        permissions = job.get("permissions")
        assert isinstance(permissions, dict), f"{name} has no permissions block"
        assert permissions.get("contents") == "read"
        assert set(permissions) <= {"contents", "id-token"}, f"{name}: {permissions}"
        expects_token = name in LOGIN_JOBS
        assert (permissions.get("id-token") == "write") is expects_token, f"{name}: id-token"
        assert job.get("environment") == LOGIN_JOBS.get(name), f"{name}: environment"


@pytest.mark.parametrize("provider", PROVIDERS)
def test_workflow_actions_are_pinned_by_sha(provider):
    _, text = workflow(provider)
    uses = ANY_USES.findall(text)
    pinned = PINNED_USES.findall(text)
    assert uses and len(uses) == len(pinned), f"unpinned: {set(uses) - {f'{a}@{s}' for a, s in pinned}}"


@pytest.mark.parametrize("provider", PROVIDERS)
def test_workflow_jobs_do_what_their_measure_needs(provider):
    doc = loads(workflow(provider)[1])
    jobs = doc["jobs"]
    assert list(jobs) == ["check", "plan", "apply", "drift"]

    def runs(name):
        return "\n".join(step.get("run", "") for step in jobs[name]["steps"])

    def actions(name):
        return [step.get("uses", "").split("@")[0] for step in jobs[name]["steps"]]

    for name, job in jobs.items():
        for step in job["steps"]:
            if step.get("uses", "").startswith("actions/checkout@"):
                assert step["with"]["persist-credentials"] is False, f"{name} persists credentials"

    # check: credential-free fmt, init without backend, validate; forks skipped.
    assert "head.repo.full_name == github.repository" in jobs["check"]["if"]
    assert not set(actions("check")) & set(LOGIN_ACTIONS)
    assert "env" not in jobs["check"]
    for command in ("fmt -check", "init -backend=false -lockfile=readonly", "validate"):
        assert command in runs("check")

    # plan: read-only, no state lock; on push the saved plan leaves the job only encrypted.
    assert jobs["plan"]["needs"] == "check"
    assert "head.repo.full_name == github.repository" in jobs["plan"]["if"], "plan must skip forks itself"
    assert "plan -lock=false -out=cloud.tfplan" in runs("plan")
    assert " apply" not in runs("plan")
    assert "age --encrypt --recipient" in runs("plan")
    uploads = [s for s in jobs["plan"]["steps"] if s.get("uses", "").startswith("actions/upload-artifact@")]
    assert len(uploads) == 1 and uploads[0]["with"]["path"].endswith("cloud.tfplan.age")
    assert "secrets." not in str(jobs["plan"]), "the plan job must not hold the decryption key"

    # apply: default branch only, the saved plan of this run, never a fresh plan.
    assert jobs["apply"]["needs"] == "plan"
    assert "github.event_name == 'push'" in jobs["apply"]["if"]
    assert "refs/heads/main" in jobs["apply"]["if"]
    assert "actions/download-artifact" in actions("apply")
    assert "age --decrypt --identity" in runs("apply")
    assert "secrets.CLOUD_PLAN_AGE_KEY" in str(jobs["apply"])
    assert "apply cloud.tfplan" in runs("apply")
    assert " plan" not in runs("apply")

    # drift: schedule only, read-only plan, drift reported apart from errors.
    assert jobs["drift"]["if"] == "github.event_name == 'schedule'"
    assert "-detailed-exitcode" in runs("drift") and "-lock=false" in runs("drift")
    assert " apply" not in runs("drift")
    assert any(step.get("if") == "steps.drift.outputs.exitcode == '2'" for step in jobs["drift"]["steps"])

    # Each login job uses its own identity.
    text = workflow(provider)[1]
    for name in ("plan", "drift"):
        assert not re.search(r"_APPLY_(ROLE_ARN|SERVICE_ACCOUNT|CLIENT_ID)", str(jobs[name])), (
            f"{name} uses the apply identity"
        )
    assert not re.search(r"_PLAN_(ROLE_ARN|SERVICE_ACCOUNT|CLIENT_ID)", str(jobs["apply"])), (
        "apply uses the plan identity"
    )
    assert text.count("id-token: write") == len(LOGIN_JOBS)


@pytest.mark.skipif(shutil.which("zizmor") is None, reason="zizmor not installed")
def test_workflows_pass_zizmor_offline():
    paths = [str(workflow(provider)[0]) for provider in PROVIDERS]
    result = subprocess.run(
        ["zizmor", "--offline", "--persona", "regular", "--no-progress", *paths],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


VALIDATE = os.environ.get("MAGPIE_CLOUD_TEMPLATES_VALIDATE", "")


@pytest.mark.skipif(
    not VALIDATE, reason="set MAGPIE_CLOUD_TEMPLATES_VALIDATE=1 to download providers and validate"
)
@pytest.mark.parametrize("tool", ("terraform", "tofu"))
@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("layer", LAYERS)
def test_templates_validate(tool, provider, layer, tmp_path):
    if VALIDATE not in ("1", tool):
        pytest.skip(f"MAGPIE_CLOUD_TEMPLATES_VALIDATE={VALIDATE} validates with that tool only")
    binary = shutil.which(tool)
    if binary is None:
        if VALIDATE == tool:
            pytest.fail(f"MAGPIE_CLOUD_TEMPLATES_VALIDATE={tool} but {tool} is not on PATH")
        pytest.skip(f"{tool} not installed")
    module = tmp_path / layer
    shutil.copytree(TEMPLATES / provider / layer, module)
    for args in (["init", "-backend=false", "-input=false", "-no-color"], ["validate", "-no-color"]):
        result = subprocess.run(
            [binary, f"-chdir={module}", *args], capture_output=True, text=True, check=False
        )
        assert result.returncode == 0, result.stdout + result.stderr


def test_gcp_apply_roles_refuse_self_escalation():
    text = (TEMPLATES / "gcp/access/variables.tf").read_text(encoding="utf-8")
    block = text[text.index('variable "apply_project_roles"') :].split("\n}\n", 1)[0]
    for role in (
        "roles/owner",
        "roles/editor",
        "roles/iam.serviceAccountTokenCreator",
        "roles/iam.serviceAccountUser",
        "roles/iam.workloadIdentityPoolAdmin",
        "roles/orgpolicy.policyAdmin",
    ):
        assert f'"{role}"' in block, role
    assert "roles/(iam|resourcemanager)" in block


def test_azure_apply_assignments_refuse_escalation_and_broad_scopes():
    text = (TEMPLATES / "azure/access/variables.tf").read_text(encoding="utf-8")
    block = text[text.index('variable "apply_role_assignments"') :].split("\n}\n", 1)[0]
    assert "lower(trimspace(assignment.role))" in block
    for role in ("owner", "contributor", "user access administrator", "managed identity contributor"):
        assert f'"{role}"' in block, role
    for pattern in (
        "^/subscriptions/[^/]+$",
        "/providers/microsoft.management/",
        "/resourcegroups/${lower(var.resource_group_name)}",
    ):
        assert pattern in block, pattern


@pytest.mark.parametrize("provider", PROVIDERS)
def test_template_passes_the_plan_apply_measure(provider, tmp_path):
    """The template satisfies H-CL-10 as the audit's own file check reads it."""
    from repo_hardening.checks_files import Context, check_plan_apply

    (tmp_path / ".github/workflows").mkdir(parents=True)
    shutil.copy(TEMPLATES / "workflows" / f"cloud-{provider}.yml", tmp_path / ".github/workflows/cloud.yml")
    for layer in ("access", "workload"):
        shutil.copytree(TEMPLATES / provider / layer, tmp_path / "cloud" / layer)
    outcome = check_plan_apply(Context.load(tmp_path, "generic"))
    assert outcome.gaps == [], outcome.gaps
    assert outcome.passed.startswith("apply runs from a saved plan")


AUDIT_LOG_MEASURES = ("H-CL-13", "H-CL-14", "H-CL-15")
# What each provider's audit-log recipes must declare for the audit's checks to pass on them.
AUDIT_LOG_REQUIRED = {
    "aws": (
        r'resource\s+"aws_cloudtrail"',
        r"is_multi_region_trail\s*=\s*true",
        r"include_global_service_events\s*=\s*true",
        r"enable_log_file_validation\s*=\s*true",
        r"enable_logging\s*=\s*true",
        r'read_write_type\s*=\s*"All"',
        r"include_management_events\s*=\s*true",
        r'type\s*=\s*"AWS::S3::Object"',
        r'read_write_type\s*=\s*"WriteOnly"',
        r'resource\s+"aws_s3_bucket"',
        r"object_lock_enabled\s*=\s*true",
        r'resource\s+"aws_s3_bucket_object_lock_configuration"',
        r'mode\s*=\s*"COMPLIANCE"',
        r"days\s*=\s*var\.audit_log_retention_days",
        r'"iam:PutRolePolicy"',
        r'"iam:DeleteRolePolicy"',
        r"for role in aws_iam_role\.ci : role\.arn",
        r'resource\s+"aws_s3_bucket_versioning"',
        r'status\s*=\s*"Enabled"',
    ),
    "gcp": (
        r'resource\s+"google_project_iam_audit_config"',
        r'"secretmanager\.googleapis\.com"',
        r'"cloudkms\.googleapis\.com"',
        r'"storage\.googleapis\.com"',
        r'"DATA_READ"',
        r'"DATA_WRITE"',
        r'resource\s+"google_logging_project_bucket_config"',
        # Locked in a second change, once the bucket is checked: a variable with no default.
        r"locked\s*=\s*var\.audit_log_bucket_locked",
        r'variable\s+"audit_log_bucket_locked"\s*{\s*description\s*=\s*"[^"]*"\s*type\s*=\s*bool\s*}',
        r"retention_days\s*=\s*var\.audit_log_retention_days",
        r'resource\s+"google_logging_project_sink"',
        r"cloudaudit\.googleapis\.com%2Fdata_access",
    ),
    "azure": (
        r'resource\s+"azurerm_monitor_diagnostic_setting"',
        r'category\s*=\s*"AuditEvent"',
        r'category\s*=\s*"StorageWrite"',
        r"/blobServices/default",
        r'resource\s+"azurerm_storage_account"',
        r"immutability_policy\s*{",
        r"allow_protected_append_writes\s*=\s*true",
        r"period_since_creation_in_days\s*=\s*var\.audit_log_retention_days",
        r'"Locked"',
        r"versioning_enabled\s*=\s*true",
        # A change to immutability_policy replaces the account, so the lock is set with the az CLI.
        r"prevent_destroy\s*=\s*true",
    ),
}


def _audit_recipes(provider):
    from repo_hardening.apply_cloud import load_recipes

    recipes = load_recipes(provider)
    return {measure: recipes[measure] for measure in AUDIT_LOG_MEASURES}


@pytest.mark.parametrize("provider", PROVIDERS)
def test_audit_log_recipes_declare_what_the_checks_read(provider):
    recipes = _audit_recipes(provider)
    for measure, entries in recipes.items():
        # The trail, sink or diagnostic setting and its locked store are applied by an administrator.
        assert [recipe.layer for recipe in entries] == ["access"], measure
    code = "\n".join(recipe.code for entries in recipes.values() for recipe in entries)
    missing = [pattern for pattern in AUDIT_LOG_REQUIRED[provider] if not re.search(pattern, code)]
    assert not missing, f"{provider} audit-log recipes lack {missing}"
    assert not STATIC_CREDENTIALS.search(code)
    assert "exempted_members" not in code
    assert "GOVERNANCE" not in code


@pytest.mark.parametrize("provider", PROVIDERS)
def test_audit_log_recipe_code_brackets_are_balanced(provider):
    for entries in _audit_recipes(provider).values():
        for recipe in entries:
            stack = []
            for line in recipe.code.splitlines():
                if line.lstrip().startswith("#"):
                    continue
                for char in line:
                    if char in "{[(":
                        stack.append(char)
                    elif char in BRACKETS:
                        assert stack and stack[-1] == BRACKETS[char], f"{recipe.measure}: unmatched {char!r}"
                        stack.pop()
            assert not stack, f"{recipe.measure}: unclosed {stack[-1]!r}"


@pytest.mark.parametrize("provider", PROVIDERS)
def test_audit_log_retention_is_a_variable_without_a_default(provider):
    (recipe,) = _audit_recipes(provider)["H-CL-15"]
    block = recipe.code[recipe.code.index('variable "audit_log_retention_days"') :].split("\n}\n", 1)[0]
    assert "type" in block and "default" not in block
    notes = " ".join(recipe.notes.split()).lower()
    assert "irreversible" in notes and "cannot be undone" in notes
    # A locked Google Cloud log bucket's retention cannot be changed at all, not even extended.
    assert ("cannot be extended" if provider == "gcp" else "can be extended") in notes
    assert "at least a year" in notes
    assert "administrator session" in notes and "log-archive" in notes


@pytest.mark.parametrize("provider", PROVIDERS)
def test_audit_log_recipes_point_to_central_logging_and_its_confirmation(provider):
    recipes = _audit_recipes(provider)
    for measure in ("H-CL-13", "H-CL-15"):
        notes = " ".join(" ".join(recipe.notes for recipe in recipes[measure]).split())
        assert "repo_health.hardening" in notes and "`confirm`" in notes, measure


@pytest.mark.parametrize("provider", ("aws", "gcp"))
def test_audit_log_recipes_say_the_events_are_billed(provider):
    (recipe,) = _audit_recipes(provider)["H-CL-14"]
    assert "billed" in recipe.notes


def test_aws_audit_log_recipe_denies_every_log_disabling_action_to_ci():
    from repo_hardening.cloud.aws import _LOG_DISABLING_ACTIONS

    (recipe,) = _audit_recipes("aws")["H-CL-15"]
    for action in _LOG_DISABLING_ACTIONS:
        assert f'"{action}"' in recipe.code, action
    assert 'effect = "Deny"' in recipe.code
    assert "[cloud.aws]" in recipe.notes and "buckets" in recipe.notes


def test_azure_activity_log_recipe_sends_every_category_the_check_reads():
    from repo_hardening.cloud.azure import _ACTIVITY_LOG_CATEGORIES

    (recipe,) = _audit_recipes("azure")["H-CL-13"]
    for category in _ACTIVITY_LOG_CATEGORIES:
        assert f'"{category}"' in recipe.code, category
    (store,) = _audit_recipes("azure")["H-CL-15"]
    assert "[cloud.azure]" in store.notes and "storage_accounts" in store.notes
    notes = " ".join(store.notes.split())
    assert "--immutability-state Locked" in notes
    assert "must be replaced, stop" in notes


def test_gcp_data_access_logs_are_not_paid_for_twice():
    (recipe,) = _audit_recipes("gcp")["H-CL-14"]
    notes = " ".join(recipe.notes.split())
    assert "`_Default`" in notes and "google_logging_project_exclusion" in notes


@pytest.mark.parametrize(
    ("provider", "names"),
    [
        ("gcp", ("roles/owner", "roles/editor", "roles/logging.admin", "roles/logging.configWriter")),
        ("azure", ("Owner", "Contributor", "Monitoring Contributor", "Storage Account Contributor")),
    ],
)
def test_audit_log_recipes_name_the_roles_ci_must_not_hold(provider, names):
    (recipe,) = _audit_recipes(provider)["H-CL-15"]
    text = recipe.notes + recipe.code
    for name in names:
        assert name in text, name


def test_plan_apply_measure_sees_through_a_tool_variable(tmp_path):
    """An apply spelled through an env variable without a saved plan is still a gap."""
    from repo_hardening.checks_files import Context, check_plan_apply

    (tmp_path / ".github/workflows").mkdir(parents=True)
    (tmp_path / ".github/workflows/cloud.yml").write_text(
        "on:\n  push:\n    branches: [main]\n"
        "env:\n  TOOL: terraform\n"
        "jobs:\n  apply:\n    environment: cloud-apply\n    runs-on: ubuntu-latest\n    steps:\n"
        '      - run: |\n          "$TOOL" -chdir=cloud apply -auto-approve\n',
        encoding="utf-8",
    )
    outcome = check_plan_apply(Context.load(tmp_path, "generic"))
    assert any("does not use a saved plan file" in gap for gap in outcome.gaps), outcome.gaps
