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

import copy
import fnmatch
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from sandbox_lint import (
    HOST_CODE_CACHE_DENY,
    _normalise,
    check_invariants,
    deep_diff,
    main,
    merge_layers,
    uses_hook_manager,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
LIVE_SETTINGS = REPO_ROOT / ".claude" / "settings.json"
# The committed floor plus the local template is what Claude Code applies here.
LOCAL_TEMPLATE = REPO_ROOT / "tools" / "agent-isolation" / "claude-settings.local.template.json"
BASELINE = REPO_ROOT / "tools" / "sandbox-lint" / "expected.json"


def _load(p: Path) -> dict[str, Any]:
    return json.loads(p.read_text())


@pytest.fixture
def baseline() -> dict[str, Any]:
    return _load(BASELINE)


@pytest.fixture
def live_settings() -> dict[str, Any]:
    return merge_layers(_load(LIVE_SETTINGS), _load(LOCAL_TEMPLATE))


# ---------------------------------------------------------------------------
# End-to-end: shipped baseline matches live settings and passes invariants
# ---------------------------------------------------------------------------


def test_baseline_file_matches_live_settings(baseline: dict[str, Any], live_settings: dict[str, Any]) -> None:
    diffs = deep_diff(live_settings, baseline)
    assert diffs == [], "live settings drifted from baseline:\n" + "\n".join(diffs)


def test_baseline_satisfies_invariants(baseline: dict[str, Any]) -> None:
    errors = check_invariants(baseline)
    assert errors == [], "baseline violates invariants:\n" + "\n".join(errors)


def test_live_settings_satisfy_invariants(live_settings: dict[str, Any]) -> None:
    errors = check_invariants(live_settings)
    assert errors == [], "live settings violate invariants:\n" + "\n".join(errors)


def test_baseline_excludes_gh_from_sandbox(baseline: dict[str, Any]) -> None:
    # gh authenticates via the OS keyring, which is unreachable inside the
    # sandbox; excluding it lets gh run against the real host auth. The `ask`
    # rules still gate its write/destructive subcommands.
    assert "gh *" in baseline["sandbox"].get("excludedCommands", [])


def test_baseline_asks_on_gh_writes_not_on_reads(baseline: dict[str, Any]) -> None:
    # Claude Code evaluates deny, then ask, then allow, and "a matching ask
    # rule prompts even when a more specific allow rule also matches", so a
    # catch-all `Bash(gh *)` in ask would silently defeat every read-only
    # allow below it. The write subcommands are listed one by one instead.
    ask = baseline["permissions"]["ask"]
    assert "Bash(gh *)" not in ask
    for rule in (
        "Bash(gh pr merge *)",
        "Bash(gh issue close *)",
        "Bash(gh release delete *)",
        "Bash(gh repo delete *)",
    ):
        assert rule in ask, rule
    assert "Bash(gh pr view *)" in baseline["permissions"]["allow"]


# Every way `gh api` can send something other than a GET: an explicit method,
# request fields (which switch the default method to POST), or a request body.
GH_API_WRITE_FLAGS = ("-X", "--method", "-f", "-F", "--field", "--raw-field", "--input")
# gh api's boolean short flags. pflag lets a write flag be bundled behind one
# (`-iXPOST`, `-iFquery=@q.graphql`), and that cluster matches no per-flag rule.
GH_API_BUNDLE_FLAGS = ("-i",)


def test_baseline_asks_on_gh_api_writes_not_on_gets(baseline: dict[str, Any]) -> None:
    # A blanket `Bash(gh api *)` ask made every read-only GET prompt and, by
    # ask-over-allow precedence, silenced the specific `gh api` GET allow rules.
    # The write shapes are asked instead, each flag both right after `gh api`
    # and later in the command, and with the value attached (`-XPOST`).
    ask = baseline["permissions"]["ask"]
    assert "Bash(gh api *)" not in ask
    for flag in GH_API_WRITE_FLAGS + GH_API_BUNDLE_FLAGS:
        assert f"Bash(gh api {flag}*)" in ask, flag
        assert f"Bash(gh api * {flag}*)" in ask, flag


@pytest.mark.parametrize(
    ("command", "asks"),
    [
        ("gh api repos/o/r/pulls/1/files --jq .[].filename", False),
        ("gh api repos/o/r/contents/README.md -H 'Accept: application/vnd.github.raw'", False),
        ("gh api repos/o/r/commits --paginate", False),
        ("gh api repos/o/r/pulls/1/reviews --method POST --input body.json", True),
        ("gh api -XPOST repos/o/r/issues/1/comments -f body=hi", True),
        ("gh api repos/o/r/labels -f name=x", True),
        ("gh api repos/o/r/collaborators/u -X PUT", True),
        ("gh api --method=DELETE repos/o/r/git/refs/heads/x", True),
        ("gh api graphql -f query='mutation{x}'", True),
        ("gh api graphql -F query=@q.graphql", True),
        ("gh api graphql -iFquery=@q.graphql", True),
        ("gh api -iXPOST repos/o/r/issues/1/comments", True),
        ("gh api repos/o/r/labels -if name=x", True),
        ("gh api repos/o/r/git/refs/heads/x -iiXDELETE", True),
    ],
)
def test_gh_api_ask_rules_split_gets_from_writes(baseline: dict[str, Any], command: str, asks: bool) -> None:
    patterns = [r[len("Bash(") : -1] for r in baseline["permissions"]["ask"] if r.startswith("Bash(gh api")]
    assert any(fnmatch.fnmatchcase(command, p) for p in patterns) is asks


LAUNCHER = "~/.claude/magpie/vetted-ops/launcher/vetted-op"
VETTED_OP_READ = f"{LAUNCHER} vetted-op-read *"


def test_baseline_allows_and_excludes_the_vetted_op_read_launcher(baseline: dict[str, Any]) -> None:
    # Skills and read-only gatherer agents both start the read dispatcher
    # through the launcher. Without the allow every call prompts (a bulk sync
    # makes hundreds of them); without the exclusion it fails inside the
    # sandbox, where it cannot reach gh or the network.
    assert VETTED_OP_READ in baseline["sandbox"]["excludedCommands"]
    assert f"Bash({VETTED_OP_READ})" in baseline["permissions"]["allow"]


def test_baseline_has_no_direct_uv_vetted_ops_launch(baseline: dict[str, Any]) -> None:
    # The old `uv run --project` / `uvx --from` forms run on ~/.cache/uv, which
    # the sandbox can write; only the launcher uses the protected cache.
    rules = [
        *baseline["sandbox"]["excludedCommands"],
        *(r for key in ("allow", "ask") for r in baseline["permissions"][key]),
    ]
    assert not [r for r in rules if "~/.claude/magpie/vetted-ops " in r]


@pytest.mark.parametrize(
    "entry",
    [
        "uv run --project ~/.claude/magpie/vetted-ops vetted-op-read *",
        "uvx --from ~/.claude/magpie/vetted-ops vetted-op-git *",
        "uvx --from /home/u/.claude/magpie/vetted-ops/ vetted-op *",
        "uv tool run --from ~/.claude/magpie/vetted-ops vetted-op-cloud *",
    ],
)
def test_a_direct_uv_vetted_ops_exclusion_is_reported(baseline: dict[str, Any], entry: str) -> None:
    weakened = copy.deepcopy(baseline)
    weakened["sandbox"]["excludedCommands"].append(entry)
    errors = check_invariants(weakened)
    assert any(entry in e and "~/.cache/uv" in e and "launcher" in e for e in errors), errors


@pytest.mark.parametrize(
    "entry",
    [
        f"MAGPIE_VETTED_OPS_UV_CACHE=/tmp/c {VETTED_OP_READ}",
        f"env MAGPIE_VETTED_OPS_UV_CACHE=/tmp/c {VETTED_OP_READ}",
        f"{LAUNCHER} vetted-op-checks *",
        f"{LAUNCHER} *",
    ],
)
def test_launcher_variants_off_the_allowlist_are_not_excludable(baseline: dict[str, Any], entry: str) -> None:
    # The cache override in front of the launcher, the in-sandbox checks
    # runner and the bare launcher must never run outside the sandbox.
    weakened = copy.deepcopy(baseline)
    weakened["sandbox"]["excludedCommands"].append(entry)
    errors = check_invariants(weakened)
    assert any(entry in e and "sandbox.excludedCommands" in e for e in errors), errors


def test_the_launcher_needs_the_protected_cache_deny(baseline: dict[str, Any]) -> None:
    weakened = copy.deepcopy(baseline)
    weakened["permissions"]["deny"].remove("Edit(~/.local/share/apache-magpie/**)")
    errors = check_invariants(weakened)
    assert any("launcher" in e and "Edit(~/.local/share/apache-magpie/**)" in e for e in errors), errors


def test_allowing_the_bare_launcher_is_an_invariant_error(baseline: dict[str, Any]) -> None:
    # With no entry point the launcher runs the write dispatcher.
    weakened = copy.deepcopy(baseline)
    rule = f"Bash({LAUNCHER} --caller *)"
    weakened["permissions"]["allow"].append(rule)
    errors = check_invariants(weakened)
    assert any(rule in e and "permissions.allow" in e for e in errors), errors


def test_cloud_dispatcher_defaults_to_ask_outside_the_sandbox(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    command = f"{LAUNCHER} vetted-op-cloud *"
    rule = f"Bash({command})"
    permissions = settings["permissions"]
    assert rule in permissions["ask"]
    assert rule not in permissions["allow"]
    exclusions = settings["sandbox"]["excludedCommands"]
    exclusions.remove(command)
    assert any("excludedCommands" in e and command in e for e in check_invariants(settings))

    exclusions.append(command)
    permissions["ask"].remove(rule)
    assert any("permissions.ask" in e and command in e for e in check_invariants(settings))
    # A reviewed opt-in is scoped to the same dispatcher and launch path.
    permissions["allow"].append(rule)
    assert check_invariants(settings) == []


@pytest.mark.parametrize("directory", [".aws", ".config/gcloud", ".azure", ".config/apache-magpie"])
@pytest.mark.parametrize("tool", ["Read", "Edit"])
def test_cloud_credentials_require_native_tool_denials(
    baseline: dict[str, Any], directory: str, tool: str
) -> None:
    settings = copy.deepcopy(baseline)
    rule = f"{tool}(~/{directory}/**)"
    settings["permissions"]["deny"].remove(rule)
    assert any("permissions.deny" in e and rule in e for e in check_invariants(settings))


@pytest.mark.parametrize("directory", [".aws", ".config/gcloud", ".azure", ".config/apache-magpie/cloud"])
def test_sandbox_grants_cannot_open_cloud_credentials(baseline: dict[str, Any], directory: str) -> None:
    settings = copy.deepcopy(baseline)
    for key in ("allowRead", "allowWrite"):
        settings["sandbox"]["filesystem"][key].append(_absolute_home(f"~/{directory}/config"))
    errors = check_invariants(settings)
    for key in ("allowRead", "allowWrite"):
        assert any(key in e and directory in e for e in errors), errors


@pytest.mark.parametrize(
    "path", ["~/.azure", "~/.aws/config", "~/.config", "~/.config/apache-magpie/cloud/azure"]
)
def test_extra_working_directories_must_not_expose_cloud_credentials(
    baseline: dict[str, Any], path: str
) -> None:
    settings = copy.deepcopy(baseline)
    settings["permissions"]["additionalDirectories"] = [path]
    errors = check_invariants(settings)
    assert any("additionalDirectories" in e and "cloud credentials" in e for e in errors), errors


def test_readable_config_parent_requires_cloud_denies(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append("~/.config")
    errors = check_invariants(settings)
    for path in ("~/.config/apache-magpie/cloud", "~/.config/gcloud"):
        assert any("denyRead" in e and path in e for e in errors), errors


def test_baseline_never_allows_the_vetted_op_write_dispatcher(baseline: dict[str, Any]) -> None:
    # `--caller` is an argv string the caller picks, so an allow on the write
    # dispatcher would grant the whole catalogue. It stays on ask.
    write = VETTED_OP_READ.replace("vetted-op-read", "vetted-op")
    assert f"Bash({write})" not in baseline["permissions"]["allow"]


@pytest.mark.parametrize(
    "dispatcher",
    ["vetted-op-tracker", "vetted-op-tracker-batch", "vetted-op-tracker-batch-unprompted", "vetted-op"],
)
def test_baseline_excludes_and_asks_the_vetted_op_write_dispatchers(
    baseline: dict[str, Any], dispatcher: str
) -> None:
    # The write dispatchers call gh, which must verify TLS, so they run outside
    # the sandbox; a sandboxed one cannot even read ~/.claude/magpie to start.
    # That is acceptable because each builds a fixed gh argv from its catalogue,
    # strictly narrower than the bare `gh *` already excluded, and every write
    # still needs a confirmation: on ask, never on allow.
    write = VETTED_OP_READ.replace("vetted-op-read", dispatcher)
    assert write in baseline["sandbox"]["excludedCommands"]
    assert f"Bash({write})" in baseline["permissions"]["ask"]
    assert f"Bash({write})" not in baseline["permissions"]["allow"]


@pytest.mark.parametrize(
    "dispatcher",
    ["vetted-op-tracker", "vetted-op-tracker-batch", "vetted-op-tracker-batch-unprompted", "vetted-op"],
)
def test_excluded_write_dispatcher_without_ask_is_an_invariant_error(
    baseline: dict[str, Any], dispatcher: str
) -> None:
    # Outside the sandbox the prompt is the only gate on the write.
    weakened = copy.deepcopy(baseline)
    write = VETTED_OP_READ.replace("vetted-op-read", dispatcher)
    rule = f"Bash({write})"
    weakened["permissions"]["ask"].remove(rule)
    errors = check_invariants(weakened)
    assert any(
        "permissions.ask" in e and f"launcher/vetted-op {dispatcher}'" in e and "excludedCommands" in e
        for e in errors
    ), errors


GRANT_ADD = f"{LAUNCHER} vetted-op-grant add *"


def test_baseline_excludes_and_asks_vetted_op_grant_add_only(baseline: dict[str, Any]) -> None:
    # `add` writes the policy and re-approves it, so it runs outside the
    # sandbox and only behind its prompt; `plan` is a read that runs inside.
    assert GRANT_ADD in baseline["sandbox"]["excludedCommands"]
    assert f"Bash({GRANT_ADD})" in baseline["permissions"]["ask"]
    assert not [r for r in baseline["permissions"]["allow"] if "vetted-op-grant" in r]
    assert not [e for e in baseline["sandbox"]["excludedCommands"] if "vetted-op-grant plan" in e]


def test_excluded_vetted_op_grant_without_ask_is_an_invariant_error(baseline: dict[str, Any]) -> None:
    weakened = copy.deepcopy(baseline)
    weakened["permissions"]["ask"].remove(f"Bash({GRANT_ADD})")
    errors = check_invariants(weakened)
    assert any("permissions.ask" in e and "vetted-op-grant'" in e for e in errors), errors


def test_allowed_vetted_op_grant_is_an_invariant_error(baseline: dict[str, Any]) -> None:
    # An allow would let grants be added and approved with no prompt at all.
    weakened = copy.deepcopy(baseline)
    rule = f"Bash({GRANT_ADD})"
    weakened["permissions"]["ask"].remove(rule)
    weakened["permissions"]["allow"].append(rule)
    errors = check_invariants(weakened)
    assert any(rule in e and "permissions.allow" in e for e in errors), errors


def test_allowed_write_dispatcher_is_an_invariant_error(baseline: dict[str, Any]) -> None:
    # `--caller` is argv, so an allow on `vetted-op` grants the whole catalogue.
    weakened = copy.deepcopy(baseline)
    write = VETTED_OP_READ.replace("vetted-op-read", "vetted-op")
    rule = f"Bash({write})"
    weakened["permissions"]["ask"].remove(rule)
    weakened["permissions"]["allow"].append(rule)
    errors = check_invariants(weakened)
    assert any(rule in e and "permissions.allow" in e for e in errors), errors


def test_the_unprompted_batch_dispatcher_alone_may_be_allowed(baseline: dict[str, Any]) -> None:
    # An adopter whose policy sets [approval] private_tracker_writes = "none"
    # moves the unprompted batch dispatcher, which refuses every other policy,
    # from ask to allow; nothing else.
    relaxed = copy.deepcopy(baseline)
    rule = f"Bash({VETTED_OP_READ.replace('vetted-op-read', 'vetted-op-tracker-batch-unprompted')})"
    relaxed["permissions"]["ask"].remove(rule)
    relaxed["permissions"]["allow"].append(rule)
    errors = check_invariants(relaxed)
    assert not [e for e in errors if "vetted-op-tracker-batch" in e], errors


LABEL = VETTED_OP_READ.replace("vetted-op-read", "vetted-op-label")


def test_baseline_excludes_and_allows_the_label_dispatcher(baseline: dict[str, Any]) -> None:
    # It adds or removes one upstream label and refuses every guarded one, so
    # it runs outside the sandbox (gh verifies TLS) without a prompt.
    assert LABEL in baseline["sandbox"]["excludedCommands"]
    assert f"Bash({LABEL})" in baseline["permissions"]["allow"]
    assert f"Bash({LABEL})" not in baseline["permissions"]["ask"]


def test_the_label_dispatcher_may_be_asked_instead(baseline: dict[str, Any]) -> None:
    asked = copy.deepcopy(baseline)
    asked["permissions"]["allow"].remove(f"Bash({LABEL})")
    asked["permissions"]["ask"].append(f"Bash({LABEL})")
    assert not [e for e in check_invariants(asked) if "vetted-op-label" in e]


def test_an_excluded_label_dispatcher_with_neither_rule_is_an_error(baseline: dict[str, Any]) -> None:
    weakened = copy.deepcopy(baseline)
    weakened["permissions"]["allow"].remove(f"Bash({LABEL})")
    errors = check_invariants(weakened)
    assert any("vetted-op-label" in e and "excludedCommands" in e for e in errors), errors


def test_the_write_ask_rule_does_not_cover_the_label_dispatcher() -> None:
    # `vetted-op *` needs the space: it never matches `vetted-op-label`, so an
    # allowed label call is not overridden by the write dispatchers' ask.
    from sandbox_lint import VETTED_OP_LABEL_SAMPLE_COMMANDS, _bash_rule_matches

    write_ask = f"Bash({VETTED_OP_READ.replace('vetted-op-read', 'vetted-op')})"
    assert not any(_bash_rule_matches(write_ask, c) for c in VETTED_OP_LABEL_SAMPLE_COMMANDS)


def test_the_prompted_batch_dispatcher_may_not_be_allowed(baseline: dict[str, Any]) -> None:
    # vetted-op-tracker-batch also runs `batch` policies, whose adopters asked
    # for a prompt per batch: an allow on it would skip that prompt.
    weakened = copy.deepcopy(baseline)
    rule = f"Bash({VETTED_OP_READ.replace('vetted-op-read', 'vetted-op-tracker-batch')})"
    weakened["permissions"]["ask"].remove(rule)
    weakened["permissions"]["allow"].append(rule)
    errors = check_invariants(weakened)
    assert any(rule in e and "permissions.allow" in e for e in errors), errors


def test_write_dispatcher_ask_rule_does_not_catch_the_read_dispatcher(baseline: dict[str, Any]) -> None:
    # `vetted-op *` must not match `vetted-op-read …`, or every read would prompt.
    errors = check_invariants(baseline)
    assert not [e for e in errors if "vetted-op-read" in e], errors


CVE_TOOL = "~/.claude/magpie/security-tools/cve-tool/launcher/cve-tool *"


def test_baseline_excludes_and_asks_cve_tool(baseline: dict[str, Any]) -> None:
    # cve-tool needs the CVE tool's session the sandbox denies, so it runs
    # outside it from the plugin's fixed link; every call still asks.
    assert CVE_TOOL in baseline["sandbox"]["excludedCommands"]
    assert f"Bash({CVE_TOOL})" in baseline["permissions"]["ask"]
    assert f"Bash({CVE_TOOL})" not in baseline["permissions"]["allow"]
    assert (
        "Edit(~/.claude/plugins/cache/apache-magpie/magpie-security-tools/**)"
        in baseline["permissions"]["deny"]
    )
    assert not [r for r in baseline["sandbox"]["excludedCommands"] if "apache-magpie/framework" in r]


def test_excluded_cve_tool_without_ask_is_an_invariant_error(baseline: dict[str, Any]) -> None:
    weakened = copy.deepcopy(baseline)
    weakened["permissions"]["ask"].remove(f"Bash({CVE_TOOL})")
    errors = check_invariants(weakened)
    assert any("permissions.ask" in e and "cve-tool allocate" in e for e in errors), errors


@pytest.mark.parametrize("operation", ["fetch", "push", "publish", "check", "--tool vulnogram"])
def test_allowed_cve_tool_is_an_invariant_error(baseline: dict[str, Any], operation: str) -> None:
    weakened = copy.deepcopy(baseline)
    rule = f"Bash(~/.claude/magpie/security-tools/cve-tool/launcher/cve-tool {operation} *)"
    weakened["permissions"]["allow"].append(rule)
    errors = check_invariants(weakened)
    assert any("permissions.allow" in e and rule in e for e in errors), errors


def test_per_operation_cve_tool_asks_do_not_cover_the_exclusion(baseline: dict[str, Any]) -> None:
    # Options precede the operation and adapters may add operations, so one
    # rule per known operation leaves calls the exclusion runs unprompted.
    weakened = copy.deepcopy(baseline)
    weakened["permissions"]["ask"].remove(f"Bash({CVE_TOOL})")
    weakened["permissions"]["ask"] += [
        f"Bash(~/.claude/magpie/security-tools/cve-tool/launcher/cve-tool {op} *)"
        for op in ("allocate", "push", "publish", "fetch", "check", "setup", "which")
    ]
    errors = check_invariants(weakened)
    assert any("permissions.ask" in e and "--tool vulnogram" in e for e in errors), errors


def test_excluded_cve_tool_needs_the_plugin_cache_edit_deny(baseline: dict[str, Any]) -> None:
    weakened = copy.deepcopy(baseline)
    rule = "Edit(~/.claude/plugins/cache/apache-magpie/magpie-security-tools/**)"
    weakened["permissions"]["deny"].remove(rule)
    errors = check_invariants(weakened)
    assert any(rule in e and "cve-tool" in e for e in errors), errors


def test_cve_tool_from_the_writable_framework_copy_is_not_excludable(baseline: dict[str, Any]) -> None:
    weakened = copy.deepcopy(baseline)
    entry = "uvx --from ~/.cache/apache-magpie/framework/current/tools/cve-tool cve-tool *"
    weakened["sandbox"]["excludedCommands"].append(entry)
    errors = check_invariants(weakened)
    assert any(entry in e and "allowlist" in e for e in errors), errors


def test_baseline_names_the_fixed_vetted_ops_path_not_a_versioned_glob(baseline: dict[str, Any]) -> None:
    # A `*` where the plugin version sits also matches spaces, so it would
    # approve, and run unsandboxed, a command with extra uv options spliced in.
    rules = baseline["sandbox"]["excludedCommands"] + baseline["permissions"]["allow"]
    assert not [r for r in rules if "magpie-vetted-ops/*" in r]
    assert "Edit(~/.claude/magpie/**)" in baseline["permissions"]["deny"]


def test_missing_vetted_op_read_allow_is_an_invariant_error(baseline: dict[str, Any]) -> None:
    # A vetted-op-read call must never prompt: background gatherer agents
    # cannot answer a prompt, so each one is a silent denial.
    weakened = copy.deepcopy(baseline)
    rule = f"Bash({VETTED_OP_READ})"
    weakened["permissions"]["allow"].remove(rule)
    errors = check_invariants(weakened)
    assert any(rule in e and "permissions.allow" in e for e in errors), errors


def test_vetted_op_read_ask_rule_is_an_invariant_error(baseline: dict[str, Any]) -> None:
    # Ask beats allow regardless of specificity.
    weakened = copy.deepcopy(baseline)
    rule = f"Bash({VETTED_OP_READ})"
    weakened["permissions"]["ask"].append(rule)
    errors = check_invariants(weakened)
    assert any(rule in e and "permissions.ask" in e for e in errors), errors


def test_read_block_is_an_invariant_error_where_vetted_ops_is_used(baseline: dict[str, Any]) -> None:
    # The read check cannot resolve the literal `~` the commands spell, so
    # every vetted-op-read call prompts while the block is on.
    assert baseline["permissions"].get("blockReadsOutsideWorkingDirectories") is not True
    weakened = copy.deepcopy(baseline)
    weakened["permissions"]["blockReadsOutsideWorkingDirectories"] = True
    errors = check_invariants(weakened)
    assert any("blockReadsOutsideWorkingDirectories" in e for e in errors), errors


@pytest.mark.parametrize(
    "rule",
    [
        "Edit(~/.claude/plugins/cache/apache-magpie/magpie-vetted-ops/**)",
        "Edit(~/.claude/magpie/**)",
        "Edit(.apache-magpie-overrides/tools/vetted-ops/**)",
        "Edit(//**/.apache-magpie-overrides/tools/vetted-ops/**)",
        "Edit(~/.config/apache-magpie/vetted-ops/**)",
        "Edit(//**/.git/**/apache-magpie/tools/vetted-ops/**)",
        "Edit(//**/.svn/apache-magpie/tools/vetted-ops/**)",
        "Edit(//**/.apache-magpie-local/tools/vetted-ops/**)",
    ],
)
def test_missing_vetted_ops_tamper_protection_is_an_invariant_error(
    baseline: dict[str, Any], rule: str
) -> None:
    weakened = copy.deepcopy(baseline)
    weakened["permissions"]["deny"].remove(rule)
    errors = check_invariants(weakened)
    assert any(rule in e and "permissions.deny" in e for e in errors), errors


@pytest.mark.parametrize(
    "rule",
    [
        "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op *)",
        "Bash(~/.claude/magpie/*)",
        "Bash(/home/sandbox-lint/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *)",
        "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op:*)",
    ],
)
def test_broad_ask_rule_covering_vetted_op_read_is_an_invariant_error(
    baseline: dict[str, Any], rule: str
) -> None:
    # A broad ask rule prompts on vetted-op-read just as a specific one does.
    weakened = copy.deepcopy(baseline)
    weakened["permissions"]["ask"].append(rule)
    errors = check_invariants(weakened)
    assert any(rule in e and "permissions.ask" in e for e in errors), errors


def test_unrelated_ask_rule_is_not_flagged_as_vetted_op_read(baseline: dict[str, Any]) -> None:
    weakened = copy.deepcopy(baseline)
    weakened["permissions"]["ask"].append(f"Bash({LAUNCHER} vetted-op *)")
    errors = check_invariants(weakened)
    assert not [e for e in errors if "permissions.ask" in e], errors


def test_vetted_op_read_invariants_skip_a_deny_only_file(baseline: dict[str, Any]) -> None:
    # The defensive Edit deny rules alone name no dispatcher, so they do not
    # make the file a vetted-ops consumer.
    stripped = copy.deepcopy(baseline)
    perms = stripped["permissions"]
    for key in ("allow", "ask"):
        perms[key] = [r for r in perms[key] if "vetted-op" not in r]
    stripped["sandbox"]["excludedCommands"] = [
        e for e in stripped["sandbox"]["excludedCommands"] if "vetted-op" not in e
    ]
    assert "Edit(.apache-magpie-overrides/tools/vetted-ops/**)" in perms["deny"]
    perms["blockReadsOutsideWorkingDirectories"] = True
    assert not [e for e in check_invariants(stripped) if "vetted" in e or "blockReads" in e]


def test_vetted_op_read_invariants_skip_settings_without_vetted_ops(baseline: dict[str, Any]) -> None:
    stripped = copy.deepcopy(baseline)
    perms = stripped["permissions"]
    for key in ("allow", "ask", "deny"):
        perms[key] = [r for r in perms[key] if "vetted-op" not in r]
    stripped["sandbox"]["excludedCommands"] = [
        e for e in stripped["sandbox"]["excludedCommands"] if "vetted-op" not in e
    ]
    perms["blockReadsOutsideWorkingDirectories"] = True
    assert not [e for e in check_invariants(stripped) if "vetted" in e or "blockReads" in e]


def test_mid_rule_wildcard_in_allow_is_an_invariant_error(baseline: dict[str, Any]) -> None:
    weakened = copy.deepcopy(baseline)
    rule = "Bash(uvx --from ~/.claude/plugins/cache/x/*/tools/vetted-ops vetted-op-read *)"
    weakened["permissions"]["allow"].append(rule)
    errors = check_invariants(weakened)
    assert any(rule in e for e in errors), errors


@pytest.mark.parametrize(
    "rule",
    [
        "Bash(gh api graphql *)",
        "Bash(gh api *)",
        "Bash(gh api)",
        "Bash(gh api*)",
        "Bash(gh api repos*)",
        "Bash(gh api repos/o/r/pulls *)",
        "Bash(gh api repos/o/r/pulls:*)",
        "Bash(gh api graphql)",
        "Bash(/opt/homebrew/bin/gh api repos/o/r/pulls *)",
        'Bash(gh "api" graphql *)',
        "Bash(gh api 'graphql')",
        "Bash(GH.exe api repos/o/r/pulls *)",
    ],
)
def test_gh_api_allow_that_can_write_is_an_invariant_error(baseline: dict[str, Any], rule: str) -> None:
    weakened = copy.deepcopy(baseline)
    weakened["permissions"]["allow"].append(rule)
    errors = check_invariants(weakened)
    assert any(rule in e and "can write" in e for e in errors), errors


def test_a_specific_gh_api_get_allow_is_not_flagged_as_writing(baseline: dict[str, Any]) -> None:
    allowed = copy.deepcopy(baseline)
    allowed["permissions"]["allow"].append("Bash(gh api repos/o/r/pulls)")
    assert not any("can write" in e for e in check_invariants(allowed))


def test_mid_entry_wildcard_in_excluded_commands_is_an_invariant_error(
    baseline: dict[str, Any],
) -> None:
    weakened = copy.deepcopy(baseline)
    entry = (
        "uvx --from ~/.claude/plugins/cache/apache-magpie/magpie-adversarial-review/*"
        "/tools/adversarial-review adversarial-review *"
    )
    weakened["sandbox"]["excludedCommands"].append(entry)
    errors = check_invariants(weakened)
    assert any(entry in e for e in errors), errors


def test_adversarial_review_exclusion_names_the_stable_path(baseline: dict[str, Any]) -> None:
    entries = [e for e in baseline["sandbox"]["excludedCommands"] if "adversarial-review" in e]
    assert entries == ["~/.claude/magpie/adversarial-review/launcher/adversarial-review *"]


def test_catch_all_gh_ask_rule_is_an_invariant_error(baseline: dict[str, Any]) -> None:
    weakened = copy.deepcopy(baseline)
    weakened["permissions"]["ask"].append("Bash(gh *)")
    errors = check_invariants(weakened)
    assert any("Bash(gh *)" in e for e in errors), errors


def test_main_exits_zero_on_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A copy of the repository's committed layers, so a developer's own
    # .claude/settings.local.json cannot change the outcome.
    for rel in (
        ".claude/settings.json",
        "tools/agent-isolation/claude-settings.local.template.json",
        "tools/sandbox-lint/expected.json",
        "plugins/magpie-setup/skills/setup/setup_preflight/family-mcp-allows.json",
    ):
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text((REPO_ROOT / rel).read_text())
    monkeypatch.chdir(tmp_path)
    assert main([]) == 0


# ---------------------------------------------------------------------------
# Diff: order/duplicates ignored on set-typed lists
# ---------------------------------------------------------------------------


def test_diff_set_lists_order_insensitive(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["network"]["allowedDomains"] = list(
        reversed(settings["sandbox"]["network"]["allowedDomains"])
    )
    assert deep_diff(settings, baseline) == []


def test_diff_detects_added_allowed_domain(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["network"]["allowedDomains"].append("sandbox-lint-test-extra-marker")
    diffs = deep_diff(settings, baseline)
    assert any("sandbox-lint-test-extra-marker" in d for d in diffs)


def test_diff_excluded_commands_order_insensitive(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["excludedCommands"] = [
        *reversed(settings["sandbox"]["excludedCommands"]),
        *settings["sandbox"]["excludedCommands"],
    ]
    assert deep_diff(settings, baseline) == []


def test_diff_detects_removed_deny_entry(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["permissions"]["deny"].remove("Bash(curl *)")
    diffs = deep_diff(settings, baseline)
    assert any("Bash(curl *)" in d and "missing entry" in d for d in diffs)


def test_diff_detects_scalar_change(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["enabled"] = False
    diffs = deep_diff(settings, baseline)
    assert any("sandbox.enabled" in d for d in diffs)


# ---------------------------------------------------------------------------
# Invariants: each forbidden / required check fires
# ---------------------------------------------------------------------------


def test_invariant_sandbox_disabled(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["enabled"] = False
    errors = check_invariants(settings)
    assert any("sandbox.enabled" in e for e in errors)


def test_invariant_missing_deny_read_root(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["denyRead"] = []
    errors = check_invariants(settings)
    assert any("denyRead" in e for e in errors)


@pytest.mark.parametrize(
    "forbidden",
    [
        "~/.aws",
        "~/.aws/",
        "~/.ssh",
        "~/.netrc",
        "~/.npmrc",
        "~/.pypirc",
        "~/.codex/auth.json",
        "~/.claude/.credentials.json",
        "~/.config/goose/secrets.yaml",
        "~/.gemini/antigravity-cli/antigravity-oauth-token-unified",
        "~/.gemini/antigravity-cli/antigravity-oauth-token-unified-session",
        "~/.docker/",
        "~/.kube",
        "~/.azure",
        "~/.config/gcloud",
        "~/.config/apache-magpie/",
        "~/.config/gh",
        "~/.config/gh/",
        "/",
        "~/",
        "~/.ssh//",
    ],
)
def test_invariant_allow_read_rejects_credential_paths(baseline: dict[str, Any], forbidden: str) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append(forbidden)
    errors = check_invariants(settings)
    assert any("allowRead" in e and forbidden.rstrip("/") in e for e in errors)


@pytest.mark.parametrize(
    ("spelling", "canonical"),
    [
        ("~/.ssh/.", "~/.ssh"),
        ("~/./.ssh", "~/.ssh"),
        ("~//.ssh", "~/.ssh"),
        ("~/.ssh/./", "~/.ssh"),
        ("~/.config/./gh", "~/.config/gh"),
        ("~/.ssh//", "~/.ssh"),
    ],
)
def test_invariant_allow_read_normalises_credential_paths(
    baseline: dict[str, Any], spelling: str, canonical: str
) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append(spelling)
    errors = check_invariants(settings)
    assert any("allowRead" in e and f"{canonical!r}" in e for e in errors)


@pytest.mark.parametrize("allowed", ["~/.sshx/.", "~/.ssh-backup"])
def test_invariant_allow_read_does_not_reject_credential_path_lookalikes(
    baseline: dict[str, Any], allowed: str
) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append(allowed)
    assert check_invariants(settings) == []


@pytest.mark.parametrize(
    "entry",
    [
        "~/.ssh/id_ed25519",
        "~/.aws/credentials",
        "~/.kube/config",
        "~/.config/gh/hosts.yml",
        "~/.config/gcloud/application_default_credentials.json",
        "~/.docker/config.json",
        "~/.docker/contexts/",
    ],
)
def test_invariant_allow_read_rejects_paths_under_credential_roots(
    baseline: dict[str, Any], entry: str
) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append(entry)
    errors = check_invariants(settings)
    assert any(entry.rstrip("/") in e and "is under" in e for e in errors)


GPG_SECRET_KEYS = "~/.gnupg/private-keys-v1.d"


def _nested_errors(settings: dict[str, Any]) -> list[str]:
    return [e for e in check_invariants(settings) if "private-keys-v1.d" in e]


def test_baseline_reads_the_gpg_keyring_but_not_its_secret_keys(baseline: dict[str, Any]) -> None:
    fs = baseline["sandbox"]["filesystem"]
    assert "~/.gnupg/" in fs["allowRead"]
    assert GPG_SECRET_KEYS in fs["denyRead"]
    assert _nested_errors(baseline) == []


@pytest.mark.parametrize("deny", [[], ["~/.gnupg"], ["~/.gnupg/"]])
def test_allow_read_above_gpg_secret_keys_needs_a_deny_below_it(
    baseline: dict[str, Any], deny: list[str]
) -> None:
    # A deny at or above the allowRead entry is the path the entry re-opens.
    settings = copy.deepcopy(baseline)
    fs = settings["sandbox"]["filesystem"]
    fs["denyRead"] = ["~/", *deny]
    errors = _nested_errors(settings)
    assert errors == [
        (
            f"sandbox.filesystem.denyRead: must contain {GPG_SECRET_KEYS!r}, since allowRead "
            "'~/.gnupg' would otherwise open it (credential path)"
        )
    ], errors


@pytest.mark.parametrize("deny", [GPG_SECRET_KEYS, f"{GPG_SECRET_KEYS}/", "~/.gnupg/./private-keys-v1.d"])
def test_deny_read_spellings_of_gpg_secret_keys_pass(baseline: dict[str, Any], deny: str) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["denyRead"] = ["~/", deny]
    assert _nested_errors(settings) == []


@pytest.mark.parametrize("entry", [GPG_SECRET_KEYS, f"{GPG_SECRET_KEYS}/", f"{GPG_SECRET_KEYS}/ABCD.key"])
def test_allow_read_of_gpg_secret_keys_is_rejected(baseline: dict[str, Any], entry: str) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append(entry)
    errors = _nested_errors(settings)
    assert any(e.startswith("sandbox.filesystem.allowRead:") and "opens" in e for e in errors), errors


@pytest.mark.parametrize(
    ("path", "above"),
    [
        ("~/.gnupg/openpgp-revocs.d", "~/.gnupg"),
        ("~/.gnupg/secring.gpg", "~/.gnupg"),
        ("~/.config/git/credentials", "~/.config/git"),
        ("~/.local/share/uv/credentials", "~/.local/share/uv"),
        ("~/.cache/huggingface/token", "~/.cache"),
        ("~/.cache/huggingface/stored_tokens", "~/.cache"),
    ],
)
def test_credentials_inside_a_readable_directory_need_a_deny(
    baseline: dict[str, Any], path: str, above: str
) -> None:
    settings = copy.deepcopy(baseline)
    fs = settings["sandbox"]["filesystem"]
    assert not [e for e in check_invariants(settings) if path in e]
    fs["denyRead"].remove(path)
    assert [e for e in check_invariants(settings) if path in e] == [
        (
            f"sandbox.filesystem.denyRead: must contain {path!r}, since allowRead {above!r} "
            "would otherwise open it (credential path)"
        )
    ]
    fs["denyRead"].append(path)
    fs["allowRead"].append(path)
    assert any(f"opens {path!r}" in e for e in check_invariants(settings))


def test_the_ponymail_session_directory_is_never_readable(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append("~/.ponymail-mcp/session.json")
    assert any("~/.ponymail-mcp" in e for e in check_invariants(settings))
    settings["sandbox"]["filesystem"]["allowRead"].append("~/.subversion/auth/svn.simple")
    assert any("~/.subversion/auth" in e for e in check_invariants(settings))


@pytest.mark.parametrize("rule", sorted(HOST_CODE_CACHE_DENY))
def test_caches_the_host_runs_code_from_are_write_denied(baseline: dict[str, Any], rule: str) -> None:
    assert rule in baseline["permissions"]["deny"]
    settings = copy.deepcopy(baseline)
    settings["permissions"]["deny"].remove(rule)
    assert f"permissions.deny: must contain {rule!r}" in check_invariants(settings)


def _absolute_home(path: str) -> str:
    return os.path.expanduser("~") + path[1:]


def test_absolute_allow_read_above_gpg_secret_keys_needs_the_deny(baseline: dict[str, Any]) -> None:
    # Live settings often spell home paths absolutely; the sandbox reads them alike.
    settings = copy.deepcopy(baseline)
    fs = settings["sandbox"]["filesystem"]
    fs["allowRead"] = [_absolute_home(e) if e == "~/.gnupg/" else e for e in fs["allowRead"]]
    fs["denyRead"] = ["~/"]
    errors = _nested_errors(settings)
    assert any(e.startswith("sandbox.filesystem.denyRead: must contain") for e in errors), errors


def test_absolute_allow_read_of_gpg_secret_keys_is_rejected(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append(_absolute_home(GPG_SECRET_KEYS))
    errors = _nested_errors(settings)
    assert any(e.startswith("sandbox.filesystem.allowRead:") and "opens" in e for e in errors), errors


def test_absolute_deny_read_of_gpg_secret_keys_passes(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    fs = settings["sandbox"]["filesystem"]
    fs["allowRead"] = [_absolute_home(e) if e == "~/.gnupg/" else e for e in fs["allowRead"]]
    fs["denyRead"] = ["~/", _absolute_home(GPG_SECRET_KEYS)]
    assert _nested_errors(settings) == []


def test_gpg_secret_keys_deny_is_not_required_without_gnupg_reads(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    fs = settings["sandbox"]["filesystem"]
    fs["allowRead"].remove("~/.gnupg/")
    fs["denyRead"] = ["~/"]
    assert _nested_errors(settings) == []


@pytest.mark.parametrize("entry", ["~/.docker/bin/docker", "~/.docker/cli-plugins/docker-compose"])
def test_invariant_allow_read_keeps_docker_cli_subpaths(baseline: dict[str, Any], entry: str) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append(entry)
    assert check_invariants(settings) == []


@pytest.mark.parametrize("entry", ["~/projects/note", "/etc/hosts"])
def test_invariant_allow_read_roots_stay_exact_match(baseline: dict[str, Any], entry: str) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append(entry)
    assert check_invariants(settings) == []


@pytest.mark.parametrize("spelling", ["//.", "/./"])
def test_invariant_allow_read_rejects_root_dot_spellings(baseline: dict[str, Any], spelling: str) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append(spelling)
    errors = check_invariants(settings)
    assert "sandbox.filesystem.allowRead: must not contain '/' (credential/root path)" in errors


def test_baseline_allows_docker_desktop_cli_without_credentials(baseline: dict[str, Any]) -> None:
    # Docker Desktop installs `docker` and its compose/buildx plugins under
    # ~/.docker; without these the CLI cannot even start inside the sandbox.
    allow_read = baseline["sandbox"]["filesystem"]["allowRead"]
    assert {"~/.docker/bin/", "~/.docker/cli-plugins/"} <= set(allow_read)
    assert not [
        p for p in allow_read if p.rstrip("/") in ("~/.docker", "~/.docker/contexts", "~/.docker/config.json")
    ]
    assert "Read(~/.docker/**)" in baseline["permissions"]["deny"]
    assert check_invariants(baseline) == []


@pytest.mark.parametrize(
    "forbidden",
    [
        "~/",
        "~/.config/",
        "~/.config/gh",
        "~/.gnupg",
        "~/.ssh",
        "~/.aws/",
        "~/.aws//",
    ],
)
def test_invariant_allow_write_rejects_credential_paths(baseline: dict[str, Any], forbidden: str) -> None:
    settings = copy.deepcopy(baseline)
    fs = settings["sandbox"]["filesystem"]
    if forbidden not in fs["allowRead"]:
        fs["allowRead"].append(forbidden)
    fs["allowWrite"].append(forbidden)
    errors = check_invariants(settings)
    assert any("allowWrite" in e and forbidden.rstrip("/") in e for e in errors)


@pytest.mark.parametrize(
    ("spelling", "canonical"),
    [("~/.gnupg/.", "~/.gnupg"), ("~//.ssh", "~/.ssh")],
)
def test_invariant_allow_write_normalises_credential_paths(
    baseline: dict[str, Any], spelling: str, canonical: str
) -> None:
    settings = copy.deepcopy(baseline)
    fs = settings["sandbox"]["filesystem"]
    fs["allowRead"].append(spelling)
    fs["allowWrite"].append(spelling)
    errors = check_invariants(settings)
    assert any("allowWrite" in e and f"{canonical!r}" in e for e in errors)


@pytest.mark.parametrize(
    "entry",
    [
        "~/.ssh/id_ed25519",
        "~/.aws/credentials",
        "~/.config/gh/hosts.yml",
        "~/.config/example",
        "~/.kube/config",
        "~/.docker/config.json",
    ],
)
def test_invariant_allow_write_rejects_paths_under_credential_roots(
    baseline: dict[str, Any], entry: str
) -> None:
    settings = copy.deepcopy(baseline)
    fs = settings["sandbox"]["filesystem"]
    fs["allowRead"].append(entry)
    fs["allowWrite"].append(entry)
    errors = check_invariants(settings)
    assert any(
        e.startswith("sandbox.filesystem.allowWrite:") and entry in e and "is under" in e for e in errors
    )


@pytest.mark.parametrize("spelling", ["~/./", "~//"])
def test_invariant_deny_read_normalises_required_root(baseline: dict[str, Any], spelling: str) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["denyRead"] = [spelling]
    errors = check_invariants(settings)
    assert not any("sandbox.filesystem.denyRead: must contain '~/'" in e for e in errors)


@pytest.mark.parametrize("spelling", ["./~", "a/../~/"])
def test_invariant_deny_read_does_not_resolve_relative_home_spellings(
    baseline: dict[str, Any], spelling: str
) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["denyRead"] = [spelling]
    errors = check_invariants(settings)
    assert any("sandbox.filesystem.denyRead: must contain '~/'" in error for error in errors)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/", "/"),
        ("//", "/"),
        ("///", "/"),
        ("//.", "/"),
        ("/./", "/"),
        ("/./etc", "/etc"),
        ("~/", "~"),
        ("~/.aws//", "~/.aws"),
        ("~/.ssh/.", "~/.ssh"),
        ("~/./.ssh", "~/.ssh"),
        ("~//.ssh", "~/.ssh"),
        ("~/.ssh/./", "~/.ssh"),
        ("./~", "./~"),
        (".", "."),
        ("./", "."),
        ("~/.ssh/..", "~/.ssh/.."),
        ("~/..", "~/.."),
        ("a/../~/", "a/../~"),
        ("~/a/./b/../c", "~/a/b/../c"),
    ],
)
def test_normalise(path: str, expected: str) -> None:
    assert _normalise(path) == expected


def test_invariant_allow_write_must_be_subset_of_allow_read(
    baseline: dict[str, Any],
) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowWrite"].append("~/.local/share/uv-extra/")
    errors = check_invariants(settings)
    assert any("subset" in e for e in errors)


@pytest.mark.parametrize("key", ["allowRead", "allowWrite"])
@pytest.mark.parametrize("entry", ["~/x/../.ssh", "~/..", "/tmp/../root", "~/.config/x/../gh/"])
def test_invariant_rejects_parent_segments(baseline: dict[str, Any], key: str, entry: str) -> None:
    settings = copy.deepcopy(baseline)
    fs = settings["sandbox"]["filesystem"]
    fs["allowRead"].append(entry)
    if key == "allowWrite":
        fs["allowWrite"].append(entry)
    errors = check_invariants(settings)
    assert f"sandbox.filesystem.{key}: {entry!r} has a '..' segment" in "\n".join(errors)


@pytest.mark.parametrize("entry", ["~/x..y", "~/..config", "~/.ssh..bak/"])
def test_invariant_allows_dots_that_are_not_a_parent_segment(baseline: dict[str, Any], entry: str) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append(entry)
    assert check_invariants(settings) == []


def test_invariant_allow_write_does_not_resolve_parent_segments(
    baseline: dict[str, Any],
) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowWrite"].append("~/..")
    errors = check_invariants(settings)
    assert any("contains '~/..' which is not in allowRead" in error for error in errors)


@pytest.mark.parametrize(
    "required",
    [
        "Read(~/.aws/**)",
        "Read(~/.ssh/**)",
        "Read(~/.netrc)",
        "Read(~/.npmrc)",
        "Read(~/.pypirc)",
        "Read(~/.codex/auth.json)",
        "Read(~/.claude/.credentials.json)",
        "Read(~/.config/goose/secrets.yaml)",
        "Read(~/.gemini/antigravity-cli/antigravity-oauth-token-unified)",
        "Read(~/.gemini/antigravity-cli/antigravity-oauth-token-unified-session)",
        "Edit(~/.config/husky/**)",
        "Edit(~/.local/share/apache-magpie/**)",
        "Edit(~/.claude/plugins/cache/apache-magpie/**)",
        "Read(~/.gnupg/private-keys-v1.d/**)",
        "Bash(curl *)",
        "Bash(wget *)",
        "Bash(aws *)",
        "Read(~/.gnupg/openpgp-revocs.d/**)",
        "Read(~/.gnupg/secring.gpg)",
    ],
)
def test_invariant_required_deny_entries(baseline: dict[str, Any], required: str) -> None:
    settings = copy.deepcopy(baseline)
    settings["permissions"]["deny"].remove(required)
    errors = check_invariants(settings)
    assert any(required in e for e in errors)


# ---------------------------------------------------------------------------
# CLI: non-zero exit on drift; non-zero on invariant violation
# ---------------------------------------------------------------------------


def _write_json(p: Path, data: dict[str, Any]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2))


def test_cli_fails_on_drift(tmp_path: Path, baseline: dict[str, Any]) -> None:
    settings_path = tmp_path / "settings.json"
    expected_path = tmp_path / "expected.json"
    drifted = copy.deepcopy(baseline)
    drifted["sandbox"]["network"]["allowedDomains"].append("sandbox-lint-test-extra-marker")
    _write_json(settings_path, drifted)
    _write_json(expected_path, baseline)
    rc = main(["--settings", str(settings_path), "--expected", str(expected_path)])
    assert rc == 1


def test_cli_fails_on_invariant_violation(tmp_path: Path, baseline: dict[str, Any]) -> None:
    settings_path = tmp_path / "settings.json"
    expected_path = tmp_path / "expected.json"
    bad = copy.deepcopy(baseline)
    bad["sandbox"]["filesystem"]["allowRead"].append("~/.aws")
    _write_json(settings_path, bad)
    _write_json(expected_path, bad)
    rc = main(["--settings", str(settings_path), "--expected", str(expected_path)])
    assert rc == 1


def test_cli_passes_on_match(tmp_path: Path, baseline: dict[str, Any]) -> None:
    settings_path = tmp_path / "settings.json"
    expected_path = tmp_path / "expected.json"
    _write_json(settings_path, baseline)
    _write_json(expected_path, baseline)
    rc = main(["--settings", str(settings_path), "--expected", str(expected_path)])
    assert rc == 0


# ---------------------------------------------------------------------------
# deep_diff: additional structural cases
# ---------------------------------------------------------------------------


def test_diff_type_mismatch_reported() -> None:
    diffs = deep_diff({"key": "string"}, {"key": 42})
    assert any("type mismatch" in d for d in diffs)


def test_diff_key_missing_in_settings_reported() -> None:
    diffs = deep_diff({}, {"key": "value"})
    assert any("missing in settings" in d for d in diffs)


def test_diff_extra_key_in_settings_reported() -> None:
    diffs = deep_diff({"extra": "value"}, {})
    assert any("extra in settings" in d for d in diffs)


def test_diff_nested_scalar_change_reported() -> None:
    actual = {"a": {"b": {"c": 1}}}
    expected = {"a": {"b": {"c": 2}}}
    diffs = deep_diff(actual, expected)
    assert len(diffs) == 1
    assert "$.a.b.c" in diffs[0]


def test_diff_non_set_list_mismatch_reported() -> None:
    # Lists whose key is not in SET_LIST_KEYS are compared positionally.
    actual = {"hooks": [1, 2, 3]}
    expected = {"hooks": [1, 2, 4]}
    diffs = deep_diff(actual, expected)
    assert any("list mismatch" in d for d in diffs)


def test_diff_identical_trees_return_empty() -> None:
    data = {"sandbox": {"enabled": True, "network": {"allowedDomains": ["a", "b"]}}}
    assert deep_diff(data, data) == []


def test_diff_empty_dicts_match() -> None:
    assert deep_diff({}, {}) == []


# ---------------------------------------------------------------------------
# check_invariants: missing top-level keys
# ---------------------------------------------------------------------------


def test_invariant_missing_sandbox_key() -> None:
    errors = check_invariants({})
    assert any("sandbox" in e for e in errors)


def test_invariant_missing_filesystem_key(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    del settings["sandbox"]["filesystem"]
    errors = check_invariants(settings)
    assert any("filesystem" in e for e in errors)


def test_invariant_missing_permissions_key(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    del settings["permissions"]
    errors = check_invariants(settings)
    assert any("permissions" in e for e in errors)


# ---------------------------------------------------------------------------
# CLI: malformed / missing file error paths
# ---------------------------------------------------------------------------


def test_cli_exits_on_missing_settings_file(tmp_path: Path, baseline: dict[str, Any]) -> None:
    expected_path = tmp_path / "expected.json"
    _write_json(expected_path, baseline)
    with pytest.raises(SystemExit):
        main(["--settings", str(tmp_path / "nonexistent.json"), "--expected", str(expected_path)])


def test_cli_exits_on_missing_expected_file(tmp_path: Path, baseline: dict[str, Any]) -> None:
    settings_path = tmp_path / "settings.json"
    _write_json(settings_path, baseline)
    with pytest.raises(SystemExit):
        main(["--settings", str(settings_path), "--expected", str(tmp_path / "nonexistent.json")])


def test_cli_exits_on_malformed_json(tmp_path: Path, baseline: dict[str, Any]) -> None:
    settings_path = tmp_path / "settings.json"
    settings_path.write_text("{ not valid json }")
    expected_path = tmp_path / "expected.json"
    _write_json(expected_path, baseline)
    with pytest.raises(SystemExit):
        main(["--settings", str(settings_path), "--expected", str(expected_path)])


def test_cli_exits_when_top_level_value_is_not_object(tmp_path: Path, baseline: dict[str, Any]) -> None:
    settings_path = tmp_path / "settings.json"
    settings_path.write_text("[1, 2, 3]")
    expected_path = tmp_path / "expected.json"
    _write_json(expected_path, baseline)
    with pytest.raises(SystemExit):
        main(["--settings", str(settings_path), "--expected", str(expected_path)])


# ---------------------------------------------------------------------------
# Container gateway: every setting that points a CLI or a sandboxed Bash at a
# gateway socket needs that socket's ABSOLUTE path, which is per-machine, so
# none of them belongs in this committed baseline.
# ---------------------------------------------------------------------------


def test_baseline_carries_no_gateway_env(baseline: dict[str, Any]) -> None:
    # CONTAINER_HOST / DOCKER_HOST used to be committed here with a
    # project-relative "unix://./.apache-magpie-local/run/podman.sock" value,
    # on the assumption that the CLIs resolve it against the cwd. They do not:
    # podman parses the URL authority as a host component, so "unix://./x"
    # dials "/.//x" and "unix://x" dials "/x/" -- no relative spelling reaches
    # the socket. Only "unix:///abs/path" works, and an absolute path is
    # per-machine, so both vars live in .claude/settings.local.json next to
    # the allowUnixSockets entries below (see
    # docs/setup/secure-agent-setup.md#container-gateway).
    env = baseline.get("env", {})
    assert "CONTAINER_HOST" not in env
    assert "DOCKER_HOST" not in env


def test_baseline_has_no_gateway_socket_entries(baseline: dict[str, Any]) -> None:
    # Same reason as above, for the other half of the wiring: the absolute
    # allowUnixSockets entries a sandboxed Bash needs to connect(2) to the
    # gateway sockets are per-project, local settings -- written into
    # .claude/settings.local.json, never into this committed baseline.
    sockets = baseline["sandbox"]["network"].get("allowUnixSockets", [])
    assert not any(s.endswith("podman.sock") or s.endswith("docker.sock") for s in sockets)


@pytest.mark.parametrize(
    "entry",
    [
        "/var/run/docker.sock",
        "~/.docker/run/docker.sock",
        "/run/user/1000/podman/podman.sock",
        "/var/folders/ab/T/podman/podman-machine-default-api.sock",
    ],
)
def test_daemon_sockets_in_allow_unix_sockets_are_rejected(baseline: dict[str, Any], entry: str) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["network"].setdefault("allowUnixSockets", []).append(entry)
    errors = check_invariants(settings)
    assert any("names a container daemon socket" in e and entry in e for e in errors), errors


def test_gateway_sockets_pass_the_invariant(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["network"]["allowUnixSockets"] = [
        "./.apache-magpie-local/run/podman.sock",
        "/Users/x/proj/.apache-magpie-local/run/docker.sock",
    ]
    assert not [e for e in check_invariants(settings) if "daemon socket" in e]


@pytest.mark.parametrize(
    "entry", ["/var/run/Docker.sock", "~/.docker/run/DOCKER.SOCK", "/run/podman/PODMAN.SOCK"]
)
def test_daemon_socket_names_are_matched_case_insensitively(baseline: dict[str, Any], entry: str) -> None:
    # macOS's filesystem is case-insensitive, so the check must not miss a
    # daemon socket entry just because its case differs from the canonical
    # "docker.sock" / "podman.sock" spelling.
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["network"].setdefault("allowUnixSockets", []).append(entry)
    errors = check_invariants(settings)
    assert any("names a container daemon socket" in e and entry in e for e in errors), errors


def test_bare_socket_name_entry_is_rejected(baseline: dict[str, Any]) -> None:
    # An entry with no directory component at all cannot possibly sit under
    # .apache-magpie-local/run, so it must never be exempted.
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["network"]["allowUnixSockets"] = ["podman.sock"]
    errors = check_invariants(settings)
    assert any("names a container daemon socket" in e for e in errors), errors


def test_decoy_apache_magpie_local_run_path_is_rejected_with_a_project_root(
    baseline: dict[str, Any], tmp_path: Path
) -> None:
    # The bare suffix match ("parent.endswith('.apache-magpie-local/run')")
    # cannot tell a legitimate project-scoped socket from a decoy sitting
    # under an unrelated directory that happens to end the same way -- both
    # end in ".apache-magpie-local/run". Passing project_root closes that:
    # the decoy is outside it and must be rejected.
    project_root = tmp_path / "real-project"
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["network"]["allowUnixSockets"] = [
        str(tmp_path / "evil" / ".apache-magpie-local" / "run" / "podman.sock")
    ]
    errors = check_invariants(settings, project_root=project_root)
    assert any("names a container daemon socket" in e for e in errors), errors


def test_gateway_socket_under_the_given_project_root_passes(baseline: dict[str, Any], tmp_path: Path) -> None:
    project_root = tmp_path / "real-project"
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["network"]["allowUnixSockets"] = [
        str(project_root / ".apache-magpie-local" / "run" / "podman.sock"),
        "./.apache-magpie-local/run/docker.sock",  # relative to project_root, per the committed convention
    ]
    errors = check_invariants(settings, project_root=project_root)
    assert not [e for e in errors if "daemon socket" in e], errors


def test_gateway_socket_in_the_git_dir_of_an_unadopted_project_passes(
    baseline: dict[str, Any], tmp_path: Path
) -> None:
    project_root = tmp_path / "real-project"
    (project_root / ".git").mkdir(parents=True)
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["network"]["allowUnixSockets"] = [
        str(project_root / ".git" / "apache-magpie" / "run" / "main" / "podman.sock"),
        "./.git/apache-magpie/run/main/docker.sock",
    ]
    errors = check_invariants(settings, project_root=project_root)
    assert not [e for e in errors if "daemon socket" in e], errors


def test_gateway_socket_of_a_linked_worktree_under_the_common_dir_passes(
    baseline: dict[str, Any], tmp_path: Path
) -> None:
    main = tmp_path / "main"
    wt_gitdir = main / ".git" / "worktrees" / "wt"
    wt_gitdir.mkdir(parents=True)
    (wt_gitdir / "commondir").write_text("../..\n")
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / ".git").write_text(f"gitdir: {wt_gitdir}\n")
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["network"]["allowUnixSockets"] = [
        str(main / ".git" / "apache-magpie" / "run" / "wt" / "podman.sock")
    ]
    assert not [e for e in check_invariants(settings, project_root=worktree) if "daemon socket" in e]
    # Another worktree's run directory of the same repository is not this one's.
    settings["sandbox"]["network"]["allowUnixSockets"] = [
        str(main / ".git" / "apache-magpie" / "run" / "main" / "podman.sock")
    ]
    assert [e for e in check_invariants(settings, project_root=worktree) if "daemon socket" in e]
    # Another repository's git-directory home is not this project's.
    settings["sandbox"]["network"]["allowUnixSockets"] = [
        str(tmp_path / "other" / ".git" / "apache-magpie" / "run" / "wt" / "podman.sock")
    ]
    assert [e for e in check_invariants(settings, project_root=worktree) if "daemon socket" in e]


def test_gateway_socket_in_the_in_tree_dir_of_an_adopted_project_passes(
    baseline: dict[str, Any], tmp_path: Path
) -> None:
    project_root = tmp_path / "real-project"
    (project_root / ".git").mkdir(parents=True)
    (project_root / ".apache-magpie.lock").write_text("method: local\n")
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["network"]["allowUnixSockets"] = [
        str(project_root / ".apache-magpie-local" / "run" / "podman.sock")
    ]
    assert not [e for e in check_invariants(settings, project_root=project_root) if "daemon socket" in e]


def test_decoy_git_dir_home_run_path_is_rejected_with_a_project_root(
    baseline: dict[str, Any], tmp_path: Path
) -> None:
    project_root = tmp_path / "real-project"
    (project_root / ".git").mkdir(parents=True)
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["network"]["allowUnixSockets"] = [
        str(tmp_path / "evil" / ".git" / "apache-magpie" / "run" / "main" / "podman.sock")
    ]
    errors = check_invariants(settings, project_root=project_root)
    assert any("names a container daemon socket" in e for e in errors), errors


def test_git_dir_home_socket_passes_the_unanchored_suffix_match(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["network"]["allowUnixSockets"] = [
        "/Users/x/proj/.git/apache-magpie/run/wt-1/podman.sock"
    ]
    assert not [e for e in check_invariants(settings) if "daemon socket" in e]
    # The suffix match requires a valid worktree id below `run/`.
    for bad in ("/Users/x/proj/.git/apache-magpie/run/podman.sock", "/x/apache-magpie/run/a b/podman.sock"):
        settings["sandbox"]["network"]["allowUnixSockets"] = [bad]
        assert [e for e in check_invariants(settings) if "daemon socket" in e], bad


def test_infer_project_root_from_dot_claude_settings_path(tmp_path: Path) -> None:
    from sandbox_lint import _infer_project_root

    settings_path = tmp_path / "proj" / ".claude" / "settings.json"
    settings_path.parent.mkdir(parents=True)
    settings_path.write_text("{}")
    assert _infer_project_root(settings_path) == (tmp_path / "proj").resolve()


def test_infer_project_root_is_none_outside_a_dot_claude_directory(tmp_path: Path) -> None:
    from sandbox_lint import _infer_project_root

    settings_path = tmp_path / "settings.json"
    settings_path.write_text("{}")
    assert _infer_project_root(settings_path) is None


def test_cli_rejects_a_decoy_daemon_socket_using_the_inferred_project_root(
    tmp_path: Path, baseline: dict[str, Any]
) -> None:
    project_dir = tmp_path / "proj"
    dot_claude = project_dir / ".claude"
    dot_claude.mkdir(parents=True)
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["network"]["allowUnixSockets"] = [
        str(tmp_path / "evil" / ".apache-magpie-local" / "run" / "podman.sock")
    ]
    settings_path = dot_claude / "settings.json"
    _write_json(settings_path, settings)
    expected_path = tmp_path / "expected.json"
    _write_json(expected_path, baseline)
    rc = main(["--settings", str(settings_path), "--expected", str(expected_path)])
    assert rc == 1


@pytest.mark.parametrize(
    ("key", "entry"),
    [
        ("allowWrite", "~/.local/share/uv/"),
        ("allowWrite", "~/.local/share/uv/python"),
        ("allowWrite", "~/.local/"),
        ("additionalDirectories", "~/.local/share/uv"),
    ],
)
def test_invariant_rejects_a_writable_uv_data_dir(baseline: dict[str, Any], key: str, entry: str) -> None:
    """Its interpreters and tool venvs run outside the sandbox (hooks, MCP servers, excluded uv commands)."""
    settings = copy.deepcopy(baseline)
    if key == "allowWrite":
        fs = settings["sandbox"]["filesystem"]
        fs["allowRead"].append(entry)
        fs["allowWrite"].append(entry)
    else:
        settings["permissions"]["additionalDirectories"] = [entry]
    errors = check_invariants(settings)
    assert any("makes ~/.local/share/uv writable" in e for e in errors), errors


def test_reading_the_uv_data_dir_stays_allowed(baseline: dict[str, Any]) -> None:
    assert "~/.local/share/uv/" in baseline["sandbox"]["filesystem"]["allowRead"]
    assert "~/.local/share/uv/" not in baseline["sandbox"]["filesystem"]["allowWrite"]
    assert check_invariants(baseline) == []


@pytest.mark.parametrize("required", ["Read(~/.config/uv/uv.toml)", "Edit(~/.config/uv/**)"])
def test_invariant_requires_the_host_uv_config_denies(baseline: dict[str, Any], required: str) -> None:
    settings = copy.deepcopy(baseline)
    settings["permissions"]["deny"].remove(required)
    errors = check_invariants(settings)
    assert f"permissions.deny: must contain {required!r}" in errors


@pytest.mark.parametrize("value", [None, "~/.cache/prek", "~/.cache/prek/sub", "~/.cache"])
def test_invariant_requires_a_separate_sandbox_prek_home(baseline: dict[str, Any], value: str | None) -> None:
    """A terminal's git hooks run prek's environments outside the sandbox."""
    settings = copy.deepcopy(baseline)
    if value is None:
        settings.pop("env", None)
    else:
        settings["env"] = {"PREK_HOME": value}
    errors = check_invariants(settings)
    assert any(e.startswith("env.PREK_HOME:") for e in errors), errors


def test_the_baseline_gives_sandboxed_prek_its_own_home(baseline: dict[str, Any]) -> None:
    assert baseline["env"]["PREK_HOME"] == "~/.cache/prek-sandbox"
    assert "Edit(~/.cache/prek/**)" in baseline["permissions"]["deny"]
    assert check_invariants(baseline) == []


def _git_repo(path: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


PREK_FILES = ("prek.toml", ".pre-commit-config.yaml", ".pre-commit-config.yml")


def _uses_prek(root: Path) -> bool:
    return uses_hook_manager(root, PREK_FILES, True, "prek")


def test_a_project_without_prek_does_not_use_it(tmp_path: Path) -> None:
    assert not _uses_prek(_git_repo(tmp_path / "r"))


@pytest.mark.parametrize("name", PREK_FILES)
def test_a_root_config_means_the_project_uses_prek(tmp_path: Path, name: str) -> None:
    repo = _git_repo(tmp_path / "r")
    (repo / name).write_text("")
    assert _uses_prek(repo)


def test_a_tracked_nested_config_means_the_project_uses_prek(tmp_path: Path) -> None:
    """prek's workspace mode: a project config below the root."""
    repo = _git_repo(tmp_path / "r")
    (repo / "frontend").mkdir()
    (repo / "frontend" / "prek.toml").write_text("")
    assert not _uses_prek(repo)  # untracked: not part of the project yet
    subprocess.run(["git", "-C", str(repo), "add", "frontend/prek.toml"], check=True)
    assert _uses_prek(repo)


def test_an_installed_hook_that_runs_prek_means_the_project_uses_it(tmp_path: Path) -> None:
    """An install with a custom --config leaves no standard config name behind."""
    repo = _git_repo(tmp_path / "r")
    hook = repo / ".git" / "hooks" / "pre-push"
    hook.write_text('#!/bin/sh\nexec prek hook-impl --config="ci/hooks.yaml" "$@"\n')
    assert _uses_prek(repo)


def test_settings_need_no_prek_home_for_a_project_without_prek(
    baseline: dict[str, Any], tmp_path: Path
) -> None:
    repo = _git_repo(tmp_path / "r")
    settings = copy.deepcopy(baseline)
    settings.pop("env", None)
    assert not any("PREK_HOME" in e for e in check_invariants(settings, project_root=repo))
    (repo / ".pre-commit-config.yaml").write_text("")
    errors = check_invariants(settings, project_root=repo)
    assert any(e.startswith("env.PREK_HOME: missing") for e in errors), errors


PRE_COMMIT_FILES = (".pre-commit-config.yaml", ".pre-commit-config.yml")


def _pre_commit_repo(tmp_path: Path) -> Path:
    repo = _git_repo(tmp_path / "pre-commit-repo")
    (repo / ".pre-commit-config.yaml").write_text("")
    return repo


def test_the_default_pre_commit_home_is_denied(baseline: dict[str, Any]) -> None:
    assert "Edit(~/.cache/pre-commit/**)" in baseline["permissions"]["deny"]


def test_a_literal_tilde_is_refused_for_a_home_the_tool_does_not_expand(
    baseline: dict[str, Any], tmp_path: Path
) -> None:
    """pre-commit runs os.path.realpath, so `~` would resolve under the working directory."""
    settings = copy.deepcopy(baseline)
    settings["env"] = {"PRE_COMMIT_HOME": "~/.cache/pre-commit-sandbox"}
    errors = check_invariants(settings, project_root=_pre_commit_repo(tmp_path))
    assert any("PRE_COMMIT_HOME" in e and "absolute" in e for e in errors), errors


def test_an_absent_pre_commit_home_is_not_an_error(baseline: dict[str, Any], tmp_path: Path) -> None:
    """The helper writes it per machine; without it a sandboxed run hits the denied default home."""
    settings = copy.deepcopy(baseline)
    settings.pop("env", None)
    errors = check_invariants(settings, project_root=_pre_commit_repo(tmp_path))
    assert not [e for e in errors if "PRE_COMMIT_HOME" in e], errors


def test_a_pre_commit_home_inside_the_default_home_is_refused(
    baseline: dict[str, Any], tmp_path: Path
) -> None:
    default_home = Path(os.path.expanduser("~/.cache/pre-commit"))
    settings = copy.deepcopy(baseline)
    settings["env"] = {"PRE_COMMIT_HOME": str(default_home / "sandbox")}
    errors = check_invariants(settings, project_root=_pre_commit_repo(tmp_path))
    assert any(e.startswith("env.PRE_COMMIT_HOME:") for e in errors), errors


def test_an_absolute_pre_commit_home_is_accepted(baseline: dict[str, Any], tmp_path: Path) -> None:
    settings = copy.deepcopy(baseline)
    settings["env"] = {"PRE_COMMIT_HOME": str(tmp_path / "home" / ".cache" / "pre-commit-sandbox")}
    errors = check_invariants(settings, project_root=_pre_commit_repo(tmp_path))
    assert not [e for e in errors if "PRE_COMMIT_HOME" in e], errors


def test_the_default_prek_home_is_denied_even_without_prek(baseline: dict[str, Any], tmp_path: Path) -> None:
    """The default home is per-user: another project's terminal commits run from it."""
    settings = copy.deepcopy(baseline)
    settings["permissions"]["deny"].remove("Edit(~/.cache/prek/**)")
    errors = check_invariants(settings, project_root=_git_repo(tmp_path / "r"))
    assert "permissions.deny: must contain 'Edit(~/.cache/prek/**)'" in errors, errors


# ---------------------------------------------------------------------------
# allowAllUnixSockets lifts the Linux seccomp AF_UNIX block, so any socket the
# sandbox can see becomes connectable; denyRead must hide the host daemons and
# the per-user runtime directory.
# ---------------------------------------------------------------------------

_HOST_SOCKETS = [
    "/run/docker.sock",
    "/var/run/docker.sock",
    "/run/docker-cli.sock",
    "/run/podman",
    "/run/user/<uid>",
    "/run/dbus",
    "/tmp/.X11-unix",
    "/run/WSL",
    "/mnt/wslg",
    "/run/containerd",
    "/run/libvirt",
    "/var/lib/lxd",
    "/var/snap/lxd/common/lxd",
    "/var/lib/incus",
]
_UID = os.getuid() if hasattr(os, "getuid") else 0


def _all_unix_sockets(baseline: dict[str, Any], deny: list[str]) -> dict[str, Any]:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["network"]["allowAllUnixSockets"] = True
    settings["sandbox"]["filesystem"]["denyRead"] += deny
    return settings


def _flagged_sockets(settings: dict[str, Any]) -> set[str]:
    errors = check_invariants(settings)
    return {e.split(" connect to ")[1].split(";")[0] for e in errors if "allowAllUnixSockets" in e}


def test_all_unix_sockets_without_socket_denies_is_rejected(baseline: dict[str, Any]) -> None:
    assert _flagged_sockets(_all_unix_sockets(baseline, [])) == set(_HOST_SOCKETS)


@pytest.mark.parametrize("user_deny", [f"/run/user/{_UID}", f"/run/user/{_UID}/", "/run/user/*", "/run/user"])
def test_all_unix_sockets_with_socket_denies_passes(baseline: dict[str, Any], user_deny: str) -> None:
    others = [p for p in _HOST_SOCKETS if "<uid>" not in p]
    assert _flagged_sockets(_all_unix_sockets(baseline, [*others, user_deny])) == set()


@pytest.mark.parametrize(
    "user_deny",
    [
        [f"/run/user/{_UID + 1}"],
        # The systemd user manager also listens on systemd/private, and the
        # directory holds askpass and agent sockets.
        [f"/run/user/{_UID}/bus", f"/run/user/{_UID}/podman"],
    ],
)
def test_user_runtime_dir_needs_the_whole_dir_of_this_uid(
    baseline: dict[str, Any], user_deny: list[str]
) -> None:
    others = [p for p in _HOST_SOCKETS if "<uid>" not in p]
    assert _flagged_sockets(_all_unix_sockets(baseline, [*others, *user_deny])) == {"/run/user/<uid>"}


def test_home_and_relative_deny_entries_cover_no_host_socket(baseline: dict[str, Any]) -> None:
    deny = ["~/", "~/run/docker.sock", "run/docker.sock", "./run/user"]
    assert _flagged_sockets(_all_unix_sockets(baseline, deny)) == set(_HOST_SOCKETS)


def test_socket_denies_are_not_required_without_all_unix_sockets(baseline: dict[str, Any]) -> None:
    assert not [e for e in check_invariants(baseline) if "allowAllUnixSockets" in e]


@pytest.mark.parametrize(
    ("read", "write"),
    [
        ("/home/u/repos", "/home/u/repos/project"),
        ("/home/u/repos/", "/home/u/repos/project/"),
        ("~/repos", "~/repos/project"),
    ],
)
def test_allow_read_parent_of_allow_write_is_rejected(
    baseline: dict[str, Any], read: str, write: str
) -> None:
    # bubblewrap mounts the read-only parent over the writable child.
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"] += [read, write]
    settings["sandbox"]["filesystem"]["allowWrite"] += [write]
    errors = check_invariants(settings)
    assert any(f"{read!r} is a parent of the allowWrite entry {write!r}" in e for e in errors), errors


def test_allow_read_parent_that_is_itself_writable_passes(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"] += ["/home/u/repos", "/home/u/repos/project"]
    settings["sandbox"]["filesystem"]["allowWrite"] += ["/home/u/repos", "/home/u/repos/project"]
    assert not [e for e in check_invariants(settings) if "is a parent of the allowWrite" in e]


def test_dot_allow_read_over_a_project_subdir_passes(baseline: dict[str, Any], tmp_path: Path) -> None:
    # "." is the project, which the sandbox always makes writable.
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"] += [".", "./build"]
    settings["sandbox"]["filesystem"]["allowWrite"] += ["./build"]
    assert not [
        e for e in check_invariants(settings, project_root=tmp_path) if "is a parent of the allowWrite" in e
    ]


PNPM_HOME = "~/.local/share/pnpm-sandbox/demo"
PNPM_ENV = {
    "PNPM_HOME": PNPM_HOME,
    "npm_config_cache_dir": f"{PNPM_HOME}/cache",
}


def _pnpm_project(tmp_path: Path, name: str = "pnpm-lock.yaml") -> Path:
    repo = _git_repo(tmp_path / "r")
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text("")
    subprocess.run(["git", "-C", str(repo), "add", name], check=True)
    return repo


def _pnpm_settings(baseline: dict[str, Any]) -> dict[str, Any]:
    settings = copy.deepcopy(baseline)
    settings["env"] |= PNPM_ENV
    settings["sandbox"]["filesystem"]["allowRead"].append(f"{PNPM_HOME}/")
    settings["sandbox"]["filesystem"]["allowWrite"].append(f"{PNPM_HOME}/")
    return settings


def test_the_baseline_denies_the_host_pnpm_cache_but_sets_no_pnpm_env(baseline: dict[str, Any]) -> None:
    """npm reads the npm_config_* names too, and warns about each in every project."""
    assert "Edit(~/.cache/pnpm/**)" in baseline["permissions"]["deny"]
    assert not set(PNPM_ENV) & set(baseline["env"])
    assert not any("pnpm" in e for e in check_invariants(baseline))


@pytest.mark.parametrize("name", ["pnpm-lock.yaml", "pnpm-workspace.yaml", "ui/pnpm-lock.yaml"])
def test_a_project_using_pnpm_needs_its_sandbox_home(
    baseline: dict[str, Any], tmp_path: Path, name: str
) -> None:
    assert not any("pnpm" in e for e in check_invariants(baseline, project_root=_git_repo(tmp_path / "n")))
    repo = _pnpm_project(tmp_path, name)
    errors = check_invariants(baseline, project_root=repo)
    assert any(e.startswith("env.PNPM_HOME: missing") for e in errors), errors
    assert not any("pnpm" in e.lower() for e in check_invariants(_pnpm_settings(baseline), project_root=repo))


@pytest.mark.parametrize("name", ["airflow", "my-project", "a.b_c", "x1"])
def test_a_project_names_its_own_pnpm_home(baseline: dict[str, Any], tmp_path: Path, name: str) -> None:
    for home in (
        f"~/.local/share/pnpm-sandbox/{name}",
        os.path.expanduser(f"~/.local/share/pnpm-sandbox/{name}"),
    ):
        settings = copy.deepcopy(baseline)
        settings["env"] |= {**PNPM_ENV, "PNPM_HOME": home, "npm_config_cache_dir": f"{home}/cache"}
        settings["sandbox"]["filesystem"]["allowRead"].append(f"{home}/")
        settings["sandbox"]["filesystem"]["allowWrite"].append(f"{home}/")
        errors = check_invariants(settings, project_root=_pnpm_project(tmp_path / home.replace("/", "_")))
        assert not any("pnpm" in e.lower() for e in errors), errors


@pytest.mark.parametrize(
    "home",
    [
        "~/.cache/pnpm-sandbox/demo",  # the shared ~/.cache grant: any project's session writes it
        "~/.cache/pnpm",
        "~/.local/share/pnpm-sandbox",  # the root, not a project's own directory
        "~/.local/share/pnpm-sandbox/",
        "~/.local/share/pnpm-sandbox/demo/nested",
        "~/.local/share/pnpm-sandbox/demo/",
        "~/.local/share/pnpm-sandbox/..",
        "~/.local/share/pnpm-sandbox/.hidden",
        "~/.local/share/pnpm-sandbox/Demo",
        "~/.local/share/./pnpm-sandbox/demo",  # normalised away: the dispatcher would keep it
        "~//.local/share/pnpm-sandbox/demo",
        "~/.local/share/pnpm",
        "${HOME}/.local/share/pnpm-sandbox/demo",  # pnpm makes it a directory in the project
        "$HOME/.local/share/pnpm-sandbox/demo",
        ".local/share/pnpm-sandbox/demo",
    ],
)
def test_the_pnpm_home_must_be_spelled_exactly(baseline: dict[str, Any], tmp_path: Path, home: str) -> None:
    """The project's git hooks run the packages in the home outside the sandbox."""
    settings = _pnpm_settings(baseline)
    settings["env"]["PNPM_HOME"] = home
    errors = check_invariants(settings, project_root=_pnpm_project(tmp_path))
    assert any(e.startswith("env.PNPM_HOME:") and "must be exactly" in e for e in errors), errors


@pytest.mark.parametrize("grant", ["~/.local/share/pnpm-sandbox/", "~/.local/share/", "~/"])
def test_a_grant_over_every_project_pnpm_home_is_rejected(
    baseline: dict[str, Any], tmp_path: Path, grant: str
) -> None:
    settings = _pnpm_settings(baseline)
    settings["sandbox"]["filesystem"]["allowWrite"].append(grant)
    errors = check_invariants(settings, project_root=_pnpm_project(tmp_path))
    assert any("covers ~/.local/share/pnpm-sandbox itself" in e for e in errors), errors


@pytest.mark.parametrize("where", ["allowWrite", "additionalDirectories"])
def test_a_grant_over_every_project_pnpm_home_is_rejected_without_pnpm(
    baseline: dict[str, Any], tmp_path: Path, where: str
) -> None:
    """A project that does not use pnpm could still poison every other project's packages."""
    settings = copy.deepcopy(baseline)
    if where == "allowWrite":
        settings["sandbox"]["filesystem"]["allowWrite"].append("~/.local/share/pnpm-sandbox/")
    else:
        settings.setdefault("permissions", {}).setdefault("additionalDirectories", []).append(
            "~/.local/share/pnpm-sandbox"
        )
    for repo in (_git_repo(tmp_path / "n"), None):
        errors = check_invariants(settings, project_root=repo)
        assert any("covers ~/.local/share/pnpm-sandbox itself" in e for e in errors), errors


def test_the_pnpm_home_needs_a_write_grant(baseline: dict[str, Any], tmp_path: Path) -> None:
    settings = _pnpm_settings(baseline)
    settings["sandbox"]["filesystem"]["allowWrite"].remove(f"{PNPM_HOME}/")
    errors = check_invariants(settings, project_root=_pnpm_project(tmp_path))
    assert any(e.startswith("sandbox.filesystem.allowWrite: missing") for e in errors), errors


@pytest.mark.parametrize(
    "cache",
    [
        "~/.cache/pnpm-sandbox/cache",
        "~/.cache/pnpm",
        f"{PNPM_HOME}/other",
        f"{PNPM_HOME}/./cache",
        PNPM_HOME,
        "${HOME}/.local/share/pnpm-sandbox/demo/cache",
        None,
    ],
)
def test_the_pnpm_cache_must_be_the_home_cache(
    baseline: dict[str, Any], tmp_path: Path, cache: str | None
) -> None:
    settings = _pnpm_settings(baseline)
    if cache is None:
        settings["env"].pop("npm_config_cache_dir")
    else:
        settings["env"]["npm_config_cache_dir"] = cache
    errors = check_invariants(settings, project_root=_pnpm_project(tmp_path))
    assert any(e.startswith("env.npm_config_cache_dir:") for e in errors), errors


@pytest.mark.parametrize("value", [None, "true", "false"])
def test_sandboxed_pnpm_needs_no_global_virtual_store(
    baseline: dict[str, Any], tmp_path: Path, value: str | None
) -> None:
    """A virtual store outside the project loses its @types packages for TypeScript,
    so it is not required; the flag is not a sandbox matter either way."""
    settings = _pnpm_settings(baseline)
    if value is not None:
        settings["env"]["npm_config_enable_global_virtual_store"] = value
    errors = check_invariants(settings, project_root=_pnpm_project(tmp_path))
    assert not any("pnpm" in e.lower() or "virtual_store" in e for e in errors), errors


@pytest.mark.parametrize(
    "key",
    ["npm_config_store_dir", "npm_config_state_dir", "NPM_CONFIG_STORE_DIR", "npm_config_virtual-store-dir"],
)
@pytest.mark.parametrize("uses_pnpm", [True, False])
def test_pnpm_store_and_state_cannot_move_out_of_the_home(
    baseline: dict[str, Any], tmp_path: Path, key: str, uses_pnpm: bool
) -> None:
    """A store under the shared ~/.cache grant would be writable from every project's sandbox."""
    repo = _pnpm_project(tmp_path) if uses_pnpm else _git_repo(tmp_path / "n")
    settings = _pnpm_settings(baseline) if uses_pnpm else copy.deepcopy(baseline)
    settings["env"][key] = "~/.cache/pnpm-store"
    errors = check_invariants(settings, project_root=repo)
    assert any(e.startswith(f"env.{key}: remove it") for e in errors), errors


def test_the_host_pnpm_cache_is_denied_even_without_pnpm(baseline: dict[str, Any], tmp_path: Path) -> None:
    settings = copy.deepcopy(baseline)
    settings["permissions"]["deny"].remove("Edit(~/.cache/pnpm/**)")
    errors = check_invariants(settings, project_root=_git_repo(tmp_path / "r"))
    assert "permissions.deny: must contain 'Edit(~/.cache/pnpm/**)'" in errors, errors


@pytest.mark.parametrize("entry", [".ssh", ".ssh/id_ed25519", ".config/gh"])
def test_allow_read_reads_an_absolute_home_path_as_its_tilde_form(
    baseline: dict[str, Any], entry: str
) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append(str(Path.home() / entry))
    assert any("allowRead" in e and f"~/{entry}" in e for e in check_invariants(settings))


def test_allow_read_keeps_the_docker_cli_exception_for_absolute_paths(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append(str(Path.home() / ".docker/bin"))
    assert check_invariants(settings) == []


@pytest.mark.parametrize(
    "entry", ["~/*", "~/.*", "~/.s?h", "~/.[s]sh/id_ed25519", "~/**/hosts.yml", "/**", "/*/*/.ssh"]
)
@pytest.mark.parametrize("key", ["allowRead", "allowWrite"])
def test_a_pattern_that_matches_a_credential_path_is_an_error(
    baseline: dict[str, Any], key: str, entry: str
) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"][key].append(entry)
    assert any(f"{key}: {entry!r} is a pattern" in e for e in check_invariants(settings))


@pytest.mark.parametrize("entry", ["~/code/*", "~/.cache/*/x", "/run/user/*/gnupg/", "~/.docker/bin/*"])
def test_a_pattern_elsewhere_is_accepted(baseline: dict[str, Any], entry: str) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append(entry)
    assert check_invariants(settings) == []


def test_a_read_pattern_over_the_gpg_secret_keys_is_an_error(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append("~/.gnupg/*")
    assert any("~/.gnupg/*" in e and "private-keys-v1.d" in e for e in check_invariants(settings))


@pytest.mark.parametrize(
    "rule",
    [
        "Bash(gh *)",
        "Bash(gh:*)",
        "Bash(gh)",
        "Bash(gh*)",
        "Bash(gh api:*)",
        "Bash(gh a*)",
        "Bash(gh pr*)",
        "Bash(gh -R *)",
        "Bash(gh -R o/r *)",
        "Bash(gh --repo o/r:*)",
        "Bash(gh pr *)",
        "Bash(gh pr:*)",
        "Bash(gh pr c*)",
        "Bash(gh pr -R o/r *)",
        "Bash(gh pr -R *)",
        "Bash(gh pr --repo=o/r *)",
        "Bash(gh issue *)",
        "Bash(gh issue artifact *)",
        "Bash(gh repo *)",
        "Bash(gh repo deploy-key *)",
        "Bash(gh repo deploy-key*)",
        "Bash(gh repo autolink:*)",
        "Bash(gh release *)",
        "Bash(gh codespace ports *)",
        "Bash(gh cs *)",
        "Bash(gh auth *)",
        "Bash(gh copilot *)",
        "Bash(/opt/homebrew/bin/gh *)",
        "Bash(/opt/homebrew/bin/gh)",
        "Bash(/opt/homebrew/bin/gh pr *)",
        "Bash(/usr/bin/gh release:*)",
        "Bash(GH_REPO=o/r gh pr *)",
        'Bash(GH_REPO="o/r x" gh pr *)',
        'Bash("gh" pr *)',
        "Bash('gh' *)",
        "Bash(\\gh pr *)",
        "Bash(g\\h p'r' *)",
        'Bash(gh "pr" *)',
        'Bash(gh repo "deploy-key" *)',
        'Bash("/opt/homebrew/bin/gh" pr *)',
        "Bash(GH pr *)",
        "Bash(/opt/homebrew/bin/Gh pr:*)",
        "Bash(gh.exe pr *)",
        "Bash(GH.EXE *)",
        'Bash("C:\\Program Files\\GitHub CLI\\gh.exe" pr *)',
        "Bash(gh pr -R* *)",
        "Bash(gh pr -Ro/r *)",
        "Bash(gh project item-*)",
        "Bash(gh project item*)",
        "Bash(gh project field-*)",
        "Bash(gh project l*)",
        "Bash(gh extension exec *)",
        "Bash(gh extension exec:*)",
        "Bash(gh extension exec*)",
        "Bash(gh extension exec dash *)",
        "Bash(gh extensions exec *)",
        "Bash(gh ext exec *)",
    ],
)
def test_allowing_every_gh_command_is_an_error(baseline: dict[str, Any], rule: str) -> None:
    settings = copy.deepcopy(baseline)
    settings["permissions"]["allow"].append(rule)
    assert any("permissions.allow" in e and repr(rule) in e for e in check_invariants(settings))


@pytest.mark.parametrize(
    "rule",
    [
        "Bash(gh pr view *)",
        "Bash(gh pr view:*)",
        "Bash(gh pr view*)",
        "Bash(gh pr -R o/r view *)",
        "Bash(gh pr --repo=o/r view *)",
        "Bash(gh search *)",
        "Bash(gh search prs *)",
        "Bash(gh browse *)",
        "Bash(gh status *)",
        "Bash(gh ruleset *)",
        "Bash(gh attestation verify *)",
        "Bash(gh auth status)",
        "Bash(gh repo deploy-key list *)",
        "Bash(gh -R o/r pr view 5)",
        "Bash(/opt/homebrew/bin/gh pr view *)",
        "Bash(/opt/homebrew/bin/gh search *)",
        'Bash("gh" pr view *)',
        "Bash(gh.exe pr view *)",
        "Bash(gh pr -Ro/r view *)",
        "Bash(gh project item-list*)",
        "Bash(gh project field-list*)",
        "Bash(gh project item-list *)",
        "Bash(gh extension list *)",
        "Bash(gh extension exec dash)",
    ],
)
def test_a_named_gh_read_is_not_an_error(baseline: dict[str, Any], rule: str) -> None:
    settings = copy.deepcopy(baseline)
    settings["permissions"]["allow"].append(rule)
    assert not any(rule in e for e in check_invariants(settings))


@pytest.mark.parametrize(
    "rule",
    [
        'Bash(gh "pr *)',
        'Bash("gh pr view *)',
        "Bash(gh pr view '*)",
        "Bash(/opt/homebrew/bin/gh 'search *)",
        "Bash(GH_REPO='o/r gh pr *)",
        "Bash(gh pr view \\)",
    ],
)
def test_a_gh_rule_with_an_unbalanced_quote_is_an_error(baseline: dict[str, Any], rule: str) -> None:
    settings = copy.deepcopy(baseline)
    settings["permissions"]["allow"].append(rule)
    assert any(repr(rule) in e and "unbalanced quote" in e for e in check_invariants(settings))


def test_an_unbalanced_quote_in_another_command_is_not_a_gh_error(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["permissions"]["allow"].append("Bash(echo it's *)")
    assert not any("it's" in e for e in check_invariants(settings))


def test_the_gh_rules_the_setup_guide_recommends_are_not_errors(baseline: dict[str, Any]) -> None:
    guide = (REPO_ROOT / "docs/setup/secure-agent-setup.md").read_text(encoding="utf-8")
    allow = re.search(r'"permissions": \{\s*"allow": \[(.*?)\n    \]', guide, re.DOTALL)
    assert allow is not None
    rules = re.findall(r'"(Bash\(gh [^"]*\))"', allow.group(1))
    assert "Bash(gh pr view *)" in rules
    settings = copy.deepcopy(baseline)
    settings["permissions"]["allow"] = [*settings["permissions"]["allow"], *rules]
    assert not [e for e in check_invariants(settings) if any(repr(rule) in e for rule in rules)]


def test_switches_that_drop_a_whole_control_are_errors(baseline: dict[str, Any]) -> None:
    settings = copy.deepcopy(baseline)
    settings["disableAllHooks"] = True
    settings["sandbox"]["enableWeakerNestedSandbox"] = True
    errors = check_invariants(settings)
    assert any(e.startswith("disableAllHooks") for e in errors)
    assert any(e.startswith("sandbox.enableWeakerNestedSandbox") for e in errors)


@pytest.mark.parametrize(
    ("entry", "launcher"),
    [
        (
            "uvx --from ~/.claude/magpie/adversarial-review adversarial-review *",
            "~/.claude/magpie/adversarial-review/launcher/adversarial-review *",
        ),
        ("uvx --from ~/.claude/magpie/security-tools/cve-tool cve-tool *", CVE_TOOL),
        ("uv tool run --from /home/u/.claude/magpie/security-tools/cve-tool cve-tool *", CVE_TOOL),
    ],
)
def test_a_direct_uv_exclusion_names_its_launcher(
    baseline: dict[str, Any], entry: str, launcher: str
) -> None:
    weakened = copy.deepcopy(baseline)
    weakened["sandbox"]["excludedCommands"].append(entry)
    errors = check_invariants(weakened)
    assert any(repr(entry) in e and repr(launcher) in e and "~/.cache/uv" in e for e in errors), errors


@pytest.mark.parametrize("tool", ["vetted-ops", "adversarial-review", "security-tools/cve-tool"])
def test_each_launcher_needs_the_uv_cache_deny(baseline: dict[str, Any], tool: str) -> None:
    weakened = copy.deepcopy(baseline)
    for rules in (weakened["permissions"]["allow"], weakened["permissions"]["ask"]):
        rules[:] = [r for r in rules if "/launcher/" not in r]
    excluded = weakened["sandbox"]["excludedCommands"]
    excluded[:] = [r for r in excluded if "/launcher/" not in r or f"/{tool}/launcher/" in r]
    rule = "Edit(~/.local/share/apache-magpie/**)"
    assert not [e for e in check_invariants(weakened) if rule in e]
    weakened["permissions"]["deny"].remove(rule)
    [error] = [e for e in check_invariants(weakened) if rule in e and "launcher is configured" in e]
    assert f"~/.claude/magpie/{tool}" in error


def test_readable_config_parent_requires_all_config_credential_denies(baseline: dict[str, Any]) -> None:
    """Opening ~/.config must require denying every credential and host-only path below it."""
    settings = copy.deepcopy(baseline)
    fs = settings["sandbox"]["filesystem"]
    fs["allowRead"].append("~/.config")
    # Denying only the cloud subdirs still leaves gh, apache-magpie root, and host uv.toml readable.
    fs["denyRead"].extend(["~/.config/gcloud", "~/.config/apache-magpie/cloud"])
    errors = check_invariants(settings)
    for path in (
        "~/.config/gh",
        "~/.config/apache-magpie",
        "~/.config/uv/uv.toml",
        "~/.config/goose/secrets.yaml",
    ):
        assert any("denyRead" in e and path in e for e in errors), errors
    # Denying all of them (apache-magpie covers apache-magpie/cloud too) satisfies the invariant.
    fs["denyRead"].extend(
        ["~/.config/gh", "~/.config/apache-magpie", "~/.config/uv/uv.toml", "~/.config/goose/secrets.yaml"]
    )
    assert check_invariants(settings) == []


def test_host_uv_config_cannot_be_opened_by_allow_read(baseline: dict[str, Any]) -> None:
    for entry in ("~/.config/uv/uv.toml", "~/.config/uv/*"):
        settings = copy.deepcopy(baseline)
        settings["sandbox"]["filesystem"]["allowRead"].append(entry)
        errors = check_invariants(settings)
        assert any("~/.config/uv/uv.toml" in e for e in errors), (entry, errors)
    settings = copy.deepcopy(baseline)
    fs = settings["sandbox"]["filesystem"]
    fs["allowRead"].append("~/.config/uv")
    assert any("denyRead" in e and "~/.config/uv/uv.toml" in e for e in check_invariants(settings))
    fs["denyRead"].append("~/.config/uv/uv.toml")
    assert check_invariants(settings) == []


@pytest.mark.parametrize("ancestor", ["/home", "/home/", "/home/corp", "/home/corp/."])
def test_allow_read_and_allow_write_reject_ancestors_of_home(
    baseline: dict[str, Any], monkeypatch: pytest.MonkeyPatch, ancestor: str
) -> None:
    monkeypatch.setenv("HOME", "/home/corp/alice")
    monkeypatch.setenv("USERPROFILE", "/home/corp/alice")
    read_only = copy.deepcopy(baseline)
    read_only["sandbox"]["filesystem"]["allowWrite"] = []
    read_only["sandbox"]["filesystem"]["allowRead"].append(ancestor)
    read_errors = check_invariants(read_only)
    assert any("allowRead" in e and "ancestor of '~/'" in e for e in read_errors), read_errors

    writable = copy.deepcopy(baseline)
    writable["sandbox"]["filesystem"]["allowRead"].append(ancestor)
    writable["sandbox"]["filesystem"]["allowWrite"].append(ancestor)
    write_errors = check_invariants(writable)
    assert any("allowWrite" in e and "ancestor of '~/'" in e for e in write_errors), write_errors


@pytest.mark.parametrize("entry", ["/home2", "/home/corporate", "/home/corp/bob"])
def test_allow_read_keeps_non_ancestor_siblings_of_home(
    baseline: dict[str, Any], monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    monkeypatch.setenv("HOME", "/home/corp/alice")
    monkeypatch.setenv("USERPROFILE", "/home/corp/alice")
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append(entry)
    assert check_invariants(settings) == []


@pytest.mark.parametrize(
    ("home", "rejected"),
    [
        ("/home/runner", "/Users"),
        ("/home/runner", "/Users/"),
        ("/home/runner", "/Users/."),
        ("/home/runner", "//Users"),
        ("/Users/alice", "/home"),
        ("/Users/alice", "/home/"),
        ("/Users/alice", "/home/."),
        ("/Users/alice", "//home"),
        ("/", "/Users"),
        ("/", "/home"),
    ],
)
def test_standard_home_parents_are_rejected_regardless_of_host_home(
    baseline: dict[str, Any], monkeypatch: pytest.MonkeyPatch, home: str, rejected: str
) -> None:
    monkeypatch.setenv("HOME", home)
    monkeypatch.setenv("USERPROFILE", home)

    read_only = copy.deepcopy(baseline)
    read_only["sandbox"]["filesystem"]["allowWrite"] = []
    read_only["sandbox"]["filesystem"]["allowRead"].append(rejected)
    read_errors = check_invariants(read_only)
    assert any("allowRead" in e and "ancestor of '~/'" in e for e in read_errors), read_errors

    writable = copy.deepcopy(baseline)
    writable["sandbox"]["filesystem"]["allowRead"].append(rejected)
    writable["sandbox"]["filesystem"]["allowWrite"].append(rejected)
    write_errors = check_invariants(writable)
    assert any("allowWrite" in e and "ancestor of '~/'" in e for e in write_errors), write_errors

    extra_dir = copy.deepcopy(baseline)
    extra_dir["permissions"]["additionalDirectories"] = [rejected]
    extra_errors = check_invariants(extra_dir)
    assert any("additionalDirectories" in e and "ancestor of '~/'" in e for e in extra_errors), extra_errors


@pytest.mark.parametrize(
    ("home", "allowed"),
    [
        ("/home/runner", "/Users/other"),
        ("/home/runner", "/Users2"),
        ("/home/runner", "/home/other"),
        ("/Users/alice", "/home/other"),
        ("/Users/alice", "/home2"),
        ("/Users/alice", "/Users/bob"),
    ],
)
def test_non_ancestor_siblings_under_standard_home_parents_pass(
    baseline: dict[str, Any], monkeypatch: pytest.MonkeyPatch, home: str, allowed: str
) -> None:
    monkeypatch.setenv("HOME", home)
    monkeypatch.setenv("USERPROFILE", home)
    settings = copy.deepcopy(baseline)
    settings["sandbox"]["filesystem"]["allowRead"].append(allowed)
    assert check_invariants(settings) == []


@pytest.mark.parametrize("entry", ["~/.freehand", "~/.freehand/auth.json", "~/.free*"])
def test_freehand_dir_is_forbidden_in_allow_read_and_write(baseline: dict[str, Any], entry: str) -> None:
    read_settings = copy.deepcopy(baseline)
    read_settings["sandbox"]["filesystem"]["allowRead"].append(entry)
    assert any("allowRead" in e and "~/.freehand" in e for e in check_invariants(read_settings))
    write_settings = copy.deepcopy(baseline)
    write_settings["sandbox"]["filesystem"]["allowRead"].append(entry)
    write_settings["sandbox"]["filesystem"]["allowWrite"].append(entry)
    assert any("allowWrite" in e and "~/.freehand" in e for e in check_invariants(write_settings))


@pytest.mark.parametrize(
    "path",
    [
        "~/.ssh",
        "~/.ssh/keys",
        "~/.gnupg",
        "~/.config/gh",
        "~/.kube",
        "~/.docker",
        "~/.freehand",
        "~/.ponymail-mcp",
        "~/.netrc",
        "~/.git-credentials",
    ],
)
def test_extra_working_directories_must_not_expose_credential_dirs(
    baseline: dict[str, Any], path: str
) -> None:
    settings = copy.deepcopy(baseline)
    settings["permissions"]["additionalDirectories"] = [path]
    errors = check_invariants(settings)
    assert any("additionalDirectories" in e and "credentials" in e for e in errors), errors
