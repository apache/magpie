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

"""Draft trusted-publishing workflows and settings for the registry-upload gaps of a hardening summary.

``repo-hardening-apply-publish plan`` reads the ``--out`` summary of a hardening
audit and, when H-RL-08 to H-RL-13 has a GAP, writes under ``--drafts-dir``:

- the start workflow and the upload workflow, filled from the templates named
  in ``plugins/magpie-repo-health/skills/hardening-apply/recipes/publish/<registry>.md``;
- the settings the workflows rely on, per management profile: under ``asf`` the
  ``.asf.yaml`` environment and tag-update ruleset to merge and an INFRA ticket
  for the release-managers team and the tag-creation ruleset; under
  ``self-admin`` the by-hand steps; under ``delegated`` a request to the
  repository admins;
- ``paths.txt``, ``commit-message.txt`` and ``pr-body.md``.

Every value that lands in a workflow is checked first: the templates put them in
``run:`` scripts.  The tool writes drafts only: it starts no process, makes no
network call and changes no setting.  Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from repo_hardening.apply_settings import InputError, load_summary

SCHEMA = 1
PLAN_KIND = "repo-hardening-publish-drafts"
REGISTRIES = {"pypi": "PyPI"}
#: The measures the drafts are for; a plan needs a GAP among the first group.
UPLOAD_MEASURES = tuple(f"H-RL-{number:02d}" for number in range(8, 14))
ALSO_SERVED = ("H-RL-01", "H-RL-03", "H-MN-03")
PROFILES = ("asf", "self-admin", "delegated")
MAX_REVIEWERS = 6

EXIT_OK = 0
EXIT_INPUT = 2

_SKILL_RELATIVE = Path("plugins/magpie-repo-health/skills/hardening-apply")


def _default_skill_dir() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / _SKILL_RELATIVE
        if (candidate / "recipes" / "publish" / "pypi.md").is_file():
            return candidate
    return Path(__file__).resolve().parents[4] / _SKILL_RELATIVE


SKILL_DIR = _default_skill_dir()

_SECTION = re.compile(r"^##\s+([a-z][a-z0-9-]*):\s*(.+)$")
_META = re.compile(r"^(Target|Template|Measures):\s*(.+?)\s*$")
_PLACEHOLDER = re.compile(r"@@([A-Z_]+)@@")
_IF_VOTED = "#@@IF_VOTED@@"
_END_VOTED = "#@@END_VOTED@@"

_NAME = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
_ENVIRONMENT = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_BRANCH = re.compile(r"^[A-Za-z0-9._/-]{1,100}$")
_DIST_DIR = re.compile(r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$")
_LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
_TEAM = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")
_TAG_GLOB = re.compile(r"^[A-Za-z0-9._*/+-]{1,100}$")
#: A regular expression put unquoted after ``=~`` in a bash test: no spaces, quotes or expansions.
_BASH_REGEX = re.compile(r"^[A-Za-z0-9_.^$*+?()\[\]{}|\\/-]{1,200}$")
_URL = re.compile(r"^https://[A-Za-z0-9.-]+(?::\d+)?(/[A-Za-z0-9._~/%+-]*)?$")
#: A PyPI project name (PEP 508), as it appears in the project's URL.
_DISTRIBUTION = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,98}[A-Za-z0-9])?$")
_SECRET = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,99}$")
#: Where the registration script lives, from the framework root.
REGISTRATION_SCRIPT = (
    "plugins/magpie-repo-health/skills/hardening-apply/scripts/configure_pypi_trusted_publishers.py"
)
_VOTED_URL = re.compile(r"^https://[A-Za-z0-9.-]+(?::\d+)?(/[A-Za-z0-9._~/%+{}-]*)?$")


@dataclass(frozen=True)
class PublishInputs:
    """What the templates and settings drafts need, as the skill collected it."""

    registry: str
    keys_url: str
    build_command: str
    tag_regex: str
    release_tags: tuple[str, ...]
    reviewers: tuple[str, ...]
    name: str = ""
    rc_regex: str = r"rc[0-9]+$"
    voted_url: str | None = None
    environment: str = ""
    default_branch: str = "main"
    dist_dir: str = "dist"
    release_managers_team: str | None = None
    admin_contact: str | None = None
    packages: tuple[str, ...] = ()
    token_secrets: tuple[str, ...] = ()


@dataclass(frozen=True)
class Recipe:
    key: str
    title: str
    target: str
    template: str
    measures: tuple[str, ...]
    notes: str


@dataclass(frozen=True)
class Draft:
    """One file written under the drafts directory, with its repository target."""

    target: str
    kind: str
    title: str
    measures: tuple[str, ...]
    notes: str
    content: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "kind": self.kind,
            "title": self.title,
            "measures": list(self.measures),
            "notes": self.notes,
            "sha256": hashlib.sha256(self.content.encode("utf-8")).hexdigest(),
        }


@dataclass
class PublishPlan:
    profile: str
    repository: str
    registry: str
    measures: tuple[str, ...]
    workflows: list[Draft] = field(default_factory=list)
    settings: list[Draft] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": True,
            "schema": SCHEMA,
            "kind": PLAN_KIND,
            "profile": self.profile,
            "repository": self.repository,
            "registry": self.registry,
            "measures": list(self.measures),
            "workflows": [d.to_dict() for d in self.workflows],
            "settings": [d.to_dict() for d in self.settings],
            "notes": list(self.notes),
        }


# --- inputs ------------------------------------------------------------------------------------


def _need(pattern: re.Pattern[str], value: str, what: str, hint: str) -> str:
    if not pattern.fullmatch(value):
        raise InputError(f"{what} {value!r}: {hint}")
    return value


def check_inputs(inputs: PublishInputs) -> PublishInputs:
    """The inputs with defaults filled, or an ``InputError`` naming the first unusable one."""
    if inputs.registry not in REGISTRIES:
        raise InputError(f"registry {inputs.registry!r}: only {', '.join(REGISTRIES)} has templates")
    name = inputs.name or inputs.registry
    _need(_NAME, name, "workflow name", "lower-case letters, digits and '-'")
    environment = inputs.environment or f"{inputs.registry}-publish"
    _need(_ENVIRONMENT, environment, "environment", "letters, digits, '.', '_' and '-'")
    _need(_BRANCH, inputs.default_branch, "default branch", "a branch name")
    if ".." in inputs.dist_dir.split("/"):
        raise InputError(f"dist directory {inputs.dist_dir!r}: no '..'")
    _need(_DIST_DIR, inputs.dist_dir, "dist directory", "a relative path")
    _need(_URL, inputs.keys_url, "KEYS URL", "an https URL with no quotes, spaces or '$'")
    if inputs.voted_url is not None:
        _need(_VOTED_URL, inputs.voted_url.rstrip("/"), "voted files URL", "an https URL; '{tag}' is the tag")
    command = inputs.build_command.strip()
    if not command or "\n" in command or "\r" in command or len(command) > 300:
        raise InputError("build command: one line of at most 300 characters, from the release configuration")
    if "${{" in command or "@@" in command:
        raise InputError("build command: no workflow expressions and no '@@'")
    for what, value in (("tag regex", inputs.tag_regex), ("candidate regex", inputs.rc_regex)):
        _need(_BASH_REGEX, value, what, "no spaces, quotes or '$(' (it is put unquoted after =~)")
        if "$(" in value or "${" in value:
            raise InputError(f"{what} {value!r}: no '$(' or '${{'")
        try:
            re.compile(value)
        except re.error as exc:
            raise InputError(f"{what} {value!r}: {exc}") from exc
    if not inputs.release_tags:
        raise InputError("name the release tag patterns the environment deploys from (--release-tag)")
    for pattern in inputs.release_tags:
        _need(_TAG_GLOB, pattern, "release tag pattern", "a tag name pattern such as v*")
    reviewers = tuple(dict.fromkeys(inputs.reviewers))
    if not 2 <= len(reviewers) <= MAX_REVIEWERS:
        raise InputError(
            f"name two to {MAX_REVIEWERS} release managers as reviewers (--reviewer): "
            "the one who starts a publish cannot approve it"
        )
    for login in reviewers:
        _need(_LOGIN, login, "reviewer", "a GitHub login")
    if inputs.release_managers_team is not None:
        _need(_TEAM, inputs.release_managers_team, "release-managers team", "a team slug")
    for package in inputs.packages:
        _need(_DISTRIBUTION, package, "package", "a PyPI project name")
    for secret in inputs.token_secrets:
        _need(_SECRET, secret, "token secret", "a GitHub secret name")
    return PublishInputs(
        registry=inputs.registry,
        keys_url=inputs.keys_url,
        build_command=command,
        tag_regex=inputs.tag_regex,
        release_tags=tuple(inputs.release_tags),
        reviewers=reviewers,
        name=name,
        rc_regex=inputs.rc_regex,
        voted_url=None if inputs.voted_url is None else inputs.voted_url.rstrip("/"),
        environment=environment,
        default_branch=inputs.default_branch,
        dist_dir=inputs.dist_dir,
        release_managers_team=inputs.release_managers_team,
        admin_contact=inputs.admin_contact,
        packages=tuple(sorted(set(inputs.packages))),
        token_secrets=tuple(dict.fromkeys(inputs.token_secrets)),
    )


# --- recipes and templates -----------------------------------------------------------------


def load_recipes(registry: str, skill_dir: Path | None = None) -> tuple[Recipe, ...]:
    """Parse ``recipes/publish/<registry>.md`` into its drafts, in file order."""
    source = (skill_dir or SKILL_DIR) / "recipes" / "publish" / f"{registry}.md"
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        raise InputError(f"{source}: cannot read the {registry} recipes: {exc}") from exc
    recipes: list[Recipe] = []
    current: tuple[str, str] | None = None
    lines: list[str] = []

    def flush() -> None:
        if current is None:
            return
        meta: dict[str, str] = {}
        notes: list[str] = []
        for line in lines:
            match = _META.match(line)
            if match:
                meta[match.group(1).lower()] = match.group(2)
            elif line.strip():
                notes.append(line.strip())
        missing = [k for k in ("target", "template", "measures") if k not in meta]
        if missing:
            raise InputError(f"{source}: {current[0]} lacks {', '.join(missing)}")
        measures = tuple(meta["measures"].split())
        recipes.append(
            Recipe(current[0], current[1], meta["target"], meta["template"], measures, "\n".join(notes))
        )

    for line in text.splitlines():
        match = _SECTION.match(line)
        if match:
            flush()
            current, lines = (match.group(1), match.group(2).strip()), []
        elif current is not None:
            lines.append(line)
    flush()
    if not recipes:
        raise InputError(f"{source}: no publish recipes found")
    return tuple(recipes)


def _values(inputs: PublishInputs) -> dict[str, str]:
    return {
        "NAME": inputs.name,
        "REGISTRY_TITLE": REGISTRIES[inputs.registry],
        "DEFAULT_BRANCH": inputs.default_branch,
        "KEYS_URL": inputs.keys_url,
        "TAG_REGEX": inputs.tag_regex,
        "RC_REGEX": inputs.rc_regex,
        "BUILD_COMMAND": inputs.build_command,
        "DIST_DIR": inputs.dist_dir,
        "ENVIRONMENT": inputs.environment,
        "VOTED_URL": inputs.voted_url or "",
    }


def render_template(text: str, inputs: PublishInputs) -> str:
    """Fill one template: keep or drop the voted-files block, then replace every placeholder."""
    kept: list[str] = []
    skipping = False
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped == _IF_VOTED:
            skipping = inputs.voted_url is None
            continue
        if stripped == _END_VOTED:
            skipping = False
            continue
        if not skipping:
            kept.append(line)
    values = _values(inputs)

    def fill(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            raise InputError(f"template placeholder @@{key}@@ has no value")
        return values[key]

    return _PLACEHOLDER.sub(fill, "\n".join(kept))


def _workflow_drafts(inputs: PublishInputs, skill_dir: Path) -> list[Draft]:
    drafts = []
    for recipe in load_recipes(inputs.registry, skill_dir):
        path = skill_dir / "templates" / "publish" / recipe.template
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise InputError(f"{path}: cannot read the template: {exc}") from exc
        drafts.append(
            Draft(
                target=recipe.target.replace("{name}", inputs.name),
                kind="workflow",
                title=recipe.title,
                measures=recipe.measures,
                notes=recipe.notes,
                content=render_template(text, inputs),
            )
        )
    return drafts


# --- settings, per profile -----------------------------------------------------------------


def _quoted(value: str) -> str:
    return json.dumps(value)


def tag_refs(inputs: PublishInputs) -> list[str]:
    return [f"refs/tags/{p}" for p in inputs.release_tags]


def update_ruleset(inputs: PublishInputs) -> dict[str, Any]:
    """The tag ruleset no one bypasses: release tags are never moved or deleted."""
    return {
        "name": "Release tags: no update or deletion",
        "target": "tag",
        "enforcement": "active",
        "bypass_actors": [],
        "conditions": {"ref_name": {"include": tag_refs(inputs), "exclude": []}},
        "rules": [{"type": "update"}, {"type": "deletion"}],
    }


def creation_ruleset(inputs: PublishInputs, team_id: str = "<release-managers team id>") -> dict[str, Any]:
    """The tag ruleset only the release-managers team bypasses: only they create release tags."""
    return {
        "name": "Release tags: created by release managers",
        "target": "tag",
        "enforcement": "active",
        "bypass_actors": [{"actor_id": team_id, "actor_type": "Team", "bypass_mode": "always"}],
        "conditions": {"ref_name": {"include": tag_refs(inputs), "exclude": []}},
        "rules": [{"type": "creation"}],
    }


def _environment_lines(inputs: PublishInputs) -> list[str]:
    return [
        f"- Name: `{inputs.environment}`.",
        "- Required reviewers: " + ", ".join(f"`{r}`" for r in inputs.reviewers) + ".",
        "- Prevent self-review: on.",
        "- Wait timer: 0.",
        "- Deployment branches and tags: selected tags only, "
        + ", ".join(f"`{p}`" for p in inputs.release_tags)
        + " (tag rules, not branch rules).",
        "- No environment secrets: the upload uses trusted publishing, not a token.",
    ]


def asf_yaml_fragment(inputs: PublishInputs) -> str:
    """The ``github:`` keys to merge into ``.asf.yaml``: the environment and the update ruleset."""
    lines = [
        "# Merge under the existing `github:` key of .asf.yaml; append the ruleset to `rulesets`",
        "# when the key exists. No team appears here (H-ASF-01): reviewers are users.",
        "github:",
        "  environments:",
        f"    {inputs.environment}:",
        "      required_reviewers:",
    ]
    for login in inputs.reviewers:
        lines += [f"        - id: {login}", "          type: User"]
    lines += [
        "      prevent_self_review: true",
        "      wait_timer: 0",
        "      deployment_branch_policy:",
        "        protected_branches: false",
        "        policies:",
    ]
    for pattern in inputs.release_tags:
        lines += [f"          - name: {_quoted(pattern)}", "            type: tag"]
    ruleset = update_ruleset(inputs)
    lines += [
        "  rulesets:",
        f"    - name: {_quoted(ruleset['name'])}",
        "      target: tag",
        "      enforcement: active",
        "      conditions:",
        "        ref_name:",
        "          include:",
    ]
    lines += [f"            - {_quoted(ref)}" for ref in tag_refs(inputs)]
    lines += ["          exclude: []", "      rules:", "        - type: update", "        - type: deletion"]
    return "\n".join(lines) + "\n"


def _team_text(inputs: PublishInputs) -> str:
    if inputs.release_managers_team:
        return f"the `{inputs.release_managers_team}` team"
    return (
        "a new visible team of the release managers (" + ", ".join(f"`{r}`" for r in inputs.reviewers) + ")"
    )


def infra_ticket(inputs: PublishInputs, repository: str) -> str:
    """The INFRA ticket for what `.asf.yaml` cannot carry: the team and the creation ruleset."""
    patterns = ", ".join(f"`{p}`" for p in inputs.release_tags)
    lines = [
        f"Summary: {repository}: tag-creation ruleset for release managers",
        "",
        f"For trusted publishing from signed release tags in {repository}, we ask Infra to:",
        "",
    ]
    if not inputs.release_managers_team:
        lines.append(
            "1. Create a visible (closed) team of the release managers: "
            + ", ".join(f"`{r}`" for r in inputs.reviewers)
            + ". A secret team cannot be a ruleset bypass actor the tooling can read."
        )
    else:
        lines.append(f"1. Confirm that `{inputs.release_managers_team}` is visible (closed), not secret.")
    lines += [
        (
            f"2. Add a tag ruleset to {repository} that restricts creation of {patterns}, with {_team_text(inputs)} "
            "as its only bypass actor, outside `.asf.yaml` (H-ASF-01 keeps teams out of it):"
        ),
        "",
        "```json",
        json.dumps(creation_ruleset(inputs), indent=2),
        "```",
        "",
        (
            "The environment and the ruleset that blocks moving or deleting these tags are in `.asf.yaml` "
            "in the same pull request."
        ),
        "",
    ]
    return "\n".join(lines)


def self_admin_steps(inputs: PublishInputs, repository: str) -> str:
    patterns = " ".join(f"--release-tag '{p}'" for p in inputs.release_tags)
    lines = [
        f"# Settings for trusted publishing in {repository}",
        "",
        "## Through repo-hardening-apply-settings",
        "",
        (
            f"The ruleset that blocks moving or deleting release tags is a vetted write: plan it with "
            f"`repo-hardening-apply-settings plan --measure H-RL-08 {patterns}` (Step 7)."
        ),
        "",
        "## By hand, in the repository settings",
        "",
        "Magpie has no grant to create an environment or a ruleset with a team bypass, so an admin makes these:",
        "",
        f"1. The `{inputs.environment}` environment:",
        "",
        *[f"   {line}" for line in _environment_lines(inputs)],
        "",
        f"2. {_team_text(inputs).capitalize()}, if there is none: a visible team, as a ruleset cannot name users.",
        "3. A tag ruleset that restricts creation of the release tags, with that team as its only bypass actor:",
        "",
        "```json",
        json.dumps(creation_ruleset(inputs), indent=2),
        "```",
        "",
    ]
    return "\n".join(lines)


def admin_request(inputs: PublishInputs, repository: str) -> str:
    contact = inputs.admin_contact or "the repository admins"
    lines = [
        f"To: {contact}",
        f"Subject: {repository}: environment and tag rulesets for trusted publishing",
        "",
        (
            f"We are moving uploads of {repository} to trusted publishing from signed release tags. "
            "The workflows are in a pull request; they need these settings, which we cannot change:"
        ),
        "",
        f"1. The `{inputs.environment}` environment:",
        "",
        *[f"   {line}" for line in _environment_lines(inputs)],
        "",
        "2. A tag ruleset with no bypass that blocks updating and deleting the release tags:",
        "",
        "```json",
        json.dumps(update_ruleset(inputs), indent=2),
        "```",
        "",
        f"3. A tag ruleset that restricts creating them, with {_team_text(inputs)} as its only bypass actor:",
        "",
        "```json",
        json.dumps(creation_ruleset(inputs), indent=2),
        "```",
        "",
    ]
    return "\n".join(lines)


# --- package owners and the stored token -------------------------------------------------------


def _secrets_text(inputs: PublishInputs) -> str:
    if inputs.token_secrets:
        return ", ".join(f"`{s}`" for s in inputs.token_secrets)
    return "the secrets that hold the registry token (name them before sending)"


def owner_steps(inputs: PublishInputs, repository: str, profile: str) -> str:
    """The steps for the package owners: register the publisher, then retire the stored token."""
    owner, name = repository.split("/", 1)
    workflow = f"publish-{inputs.name}.yml"
    lines = [
        f"# Trusted publishers for {repository} on {REGISTRIES[inputs.registry]}",
        "",
        "An owner of each package does this on their own machine, before the first upload from the new workflow.",
        "PyPI has no API for it, and Magpie never registers a publisher.",
        "",
        "Add this GitHub publisher to every package, under the project's Publishing settings:",
        "",
        f"- Owner: `{owner}`",
        f"- Repository: `{name}`",
        f"- Workflow: `{workflow}`",
        f"- Environment: `{inputs.environment}`",
        "",
        "## Packages",
        "",
    ]
    if inputs.packages:
        lines += [
            f"- `{p}`: https://pypi.org/manage/project/{p}/settings/publishing/" for p in inputs.packages
        ]
        lines += ["", "The same list is in `packages.txt`, for the script below."]
    else:
        lines.append(
            "Name the PyPI projects the upload workflow publishes; the plan was made without `--package`."
        )
    lines += [
        "",
        (
            "A package not yet on PyPI gets a pending publisher with the same values, at "
            "https://pypi.org/manage/account/publishing/, before its first release."
        ),
        "",
        "## Many packages: the registration script",
        "",
        "The script fills in each project's form in a browser on your machine.",
        "You log in to PyPI yourself, with your second factor; the script never sees your password.",
        (
            "It skips packages that already have the publisher, and stops at PyPI's daily limit with the "
            "`--start-from` argument that resumes there, the next day or for another owner."
        ),
        "",
        "```bash",
        f"uv run <framework>/{REGISTRATION_SCRIPT} \\",
        f"  --owner {owner} --repository {name} --workflow {workflow} --environment {inputs.environment} \\",
        "  --packages-file packages.txt --dry-run",
        "```",
        "",
        "Run it again without `--dry-run` to make the changes.",
        "",
        "## After the first trusted upload",
        "",
        (
            "Once one upload from the new workflow has worked, retire the stored registry token: "
            "the workflows no longer read it, and while it exists it can still upload."
        ),
        "",
    ]
    if profile == "asf":
        lines.append(
            f"1. File `infra-token-ticket.md` to remove {_secrets_text(inputs)} from the repository."
        )
    elif profile == "delegated":
        lines.append(f"1. Send `admin-token-request.md` to have {_secrets_text(inputs)} removed.")
    else:
        lines.append(
            f"1. Delete {_secrets_text(inputs)} under the repository's (or organisation's) Actions secrets."
        )
    lines += [
        "2. Revoke the token itself on PyPI (Account settings, API tokens), as its owner.",
        "",
    ]
    return "\n".join(lines)


def token_infra_ticket(inputs: PublishInputs, repository: str) -> str:
    """The INFRA ticket to remove the stored token, filed after the first trusted upload."""
    return "\n".join(
        [
            f"Summary: {repository}: remove the stored PyPI token secrets",
            "",
            (
                f"Uploads of {repository} to PyPI now use trusted publishing from the `publish-{inputs.name}.yml` "
                f"workflow in the `{inputs.environment}` environment, and the first upload with it has worked "
                "(<link to the run>)."
            ),
            "",
            (
                f"Please remove {_secrets_text(inputs)} from the repository, and from the organisation if it is "
                "shared there only for this repository. No workflow reads them any more."
            ),
            "We revoke the tokens on PyPI ourselves.",
            "",
        ]
    )


def token_admin_request(inputs: PublishInputs, repository: str) -> str:
    contact = inputs.admin_contact or "the repository admins"
    return "\n".join(
        [
            f"To: {contact}",
            f"Subject: {repository}: remove the stored PyPI token secrets",
            "",
            (
                f"Uploads of {repository} to PyPI now use trusted publishing, and the first upload with it has "
                "worked (<link to the run>)."
            ),
            (
                f"Please remove {_secrets_text(inputs)}: no workflow reads them any more. "
                "We revoke the tokens on PyPI ourselves."
            ),
            "",
        ]
    )


def _owner_drafts(profile: str, inputs: PublishInputs, repository: str) -> list[Draft]:
    drafts = [
        Draft(
            "owner-steps.md",
            "owner-steps",
            "Package owners: register the trusted publisher, then retire the stored token",
            ("H-RL-01",),
            "Steps for the package owners; Magpie registers nothing.",
            owner_steps(inputs, repository, profile),
        )
    ]
    if inputs.packages:
        drafts.append(
            Draft(
                "packages.txt",
                "packages-list",
                "Packages for the registration script",
                ("H-RL-01",),
                "One PyPI project per line, for --packages-file.",
                "".join(f"{p}\n" for p in inputs.packages),
            )
        )
    if profile == "asf":
        drafts.append(
            Draft(
                "infra-token-ticket.md",
                "infra-ticket",
                "INFRA ticket: remove the stored token, after the first trusted upload",
                ("H-RL-01",),
                "A draft for the user to file once the first trusted upload has worked; Magpie files nothing.",
                token_infra_ticket(inputs, repository),
            )
        )
    elif profile == "delegated":
        drafts.append(
            Draft(
                "admin-token-request.md",
                "admin-request",
                "Request to remove the stored token, after the first trusted upload",
                ("H-RL-01",),
                "A draft for the user to send once the first trusted upload has worked; Magpie sends nothing.",
                token_admin_request(inputs, repository),
            )
        )
    return drafts


def _settings_drafts(profile: str, inputs: PublishInputs, repository: str) -> list[Draft]:
    if profile == "asf":
        return [
            Draft(
                ".asf.yaml",
                "asf-yaml-fragment",
                "Environment and tag-update ruleset to merge into .asf.yaml",
                ("H-RL-08", "H-RL-11"),
                "Merge into the existing file in the same pull request; nothing in it names a team.",
                asf_yaml_fragment(inputs),
            ),
            Draft(
                "infra-ticket.md",
                "infra-ticket",
                "INFRA ticket: release-managers team and tag-creation ruleset",
                ("H-RL-08",),
                "A draft for the user to file; Magpie files nothing.",
                infra_ticket(inputs, repository),
            ),
        ]
    if profile == "self-admin":
        return [
            Draft(
                "settings-steps.md",
                "by-hand-steps",
                "Environment, team and tag rulesets",
                ("H-RL-08", "H-RL-11"),
                "The update ruleset goes through repo-hardening-apply-settings; the rest is by hand.",
                self_admin_steps(inputs, repository),
            )
        ]
    return [
        Draft(
            "admin-request.md",
            "admin-request",
            "Request to the repository admins",
            ("H-RL-08", "H-RL-11"),
            "A draft for the user to send; Magpie sends nothing.",
            admin_request(inputs, repository),
        )
    ]


# --- plan --------------------------------------------------------------------------------------


def _gaps(summary: Mapping[str, Any], wanted: set[str] | None) -> tuple[str, ...]:
    gaps = []
    for row in summary["results"]:
        measure = row["id"]
        if wanted is not None and measure not in wanted:
            continue
        if measure in UPLOAD_MEASURES and row["status"] == "GAP":
            gaps.append(measure)
    return tuple(gaps)


def plan_publish_drafts(
    summary: Mapping[str, Any],
    inputs: PublishInputs,
    *,
    repository: str,
    measures: Iterable[str] | None = None,
    skill_dir: Path | None = None,
) -> PublishPlan:
    """Draft the workflows and settings for the summary's registry-upload gaps."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", repository):
        raise InputError(f"repository {repository!r}: owner/name")
    checked = check_inputs(inputs)
    profile = str(summary["profile"])
    gaps = _gaps(summary, set(measures) if measures is not None else None)
    if not gaps:
        raise InputError("no H-RL-08 to H-RL-13 GAP in the summary matches the selection")
    directory = skill_dir or SKILL_DIR
    plan = PublishPlan(profile=profile, repository=repository, registry=checked.registry, measures=gaps)
    plan.workflows = _workflow_drafts(checked, directory)
    plan.settings = _settings_drafts(profile, checked, repository) + _owner_drafts(
        profile, checked, repository
    )
    if checked.voted_url is None:
        plan.notes.append(
            "No voted files URL: the upload workflow does not compare final releases with voted files, "
            "so H-RL-13 stays a GAP; a project that does not vote on its artefacts opts out of it."
        )
    plan.notes.append(
        "Register the trusted publisher for each package before the first upload (owner-steps.md, with the "
        "registration script for many packages); retire the stored token only after the first trusted "
        "upload has worked."
    )
    if not checked.packages:
        plan.notes.append("No --package: owner-steps.md asks for the PyPI projects to register.")
    return plan


def _pr_body(plan: PublishPlan, inputs: PublishInputs) -> str:
    title = REGISTRIES[plan.registry]
    lines = [
        "## Summary",
        "",
        f"Uploads to {title} move to trusted publishing from signed release tags, for the "
        + ", ".join(plan.measures)
        + " gaps of the repository-hardening audit.",
        "",
        (
            f"- `start-{inputs.name}-publish.yml` runs on `{inputs.default_branch}`: it checks that the tag is signed "
            f"by a key in KEYS and on `{inputs.default_branch}`, then starts the upload on the tag."
        ),
        (
            f"- `publish-{inputs.name}.yml` builds from the tag with no registry identity, compares a final release "
            "with the voted files, and uploads from a job in the "
            f"`{inputs.environment}` environment that a second release manager approves."
        ),
        "",
        "## Before the first upload",
        "",
        "1. Run `Start " + title + " publish` with `dry_run` on (the default) for an existing release tag: "
        "it checks, builds and compares, and uploads nothing.",
        (
            f"2. Register the trusted publisher for each package: workflow `publish-{inputs.name}.yml`, "
            f"environment `{inputs.environment}` (package owners; a browser script does many packages at once)."
        ),
        "3. Put the settings below in place.",
        "4. Retire the stored registry token after the first trusted upload has worked.",
        "",
        "## Settings",
        "",
    ]
    for draft in plan.settings:
        lines.append(f"- {draft.title}: {draft.notes}")
    if plan.notes:
        lines += ["", "## Notes", ""]
        lines += [f"- {note}" for note in plan.notes]
    lines.append("")
    return "\n".join(lines)


def _commit_message(plan: PublishPlan, inputs: PublishInputs) -> str:
    title = REGISTRIES[plan.registry]
    lines = [
        f"ci(release): publish to {title} from signed release tags",
        "",
        f"Add start-{inputs.name}-publish.yml and publish-{inputs.name}.yml for "
        + ", ".join(plan.measures)
        + ": the upload runs on a signed tag of the default branch, builds without a registry identity, "
        "and uploads with trusted publishing after a second release manager approves.",
    ]
    if plan.profile == "asf":
        lines += ["", "The upload environment and the tag-update ruleset are in .asf.yaml."]
    lines.append("")
    return "\n".join(lines)


def write_publish_drafts(plan: PublishPlan, inputs: PublishInputs, drafts_dir: Path) -> list[str]:
    """Write the drafts and the review notes under ``drafts_dir``."""
    checked = check_inputs(inputs)
    root = Path(drafts_dir)
    root.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for draft in plan.workflows:
        target = root / draft.target
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(draft.content, encoding="utf-8")
        written.append(draft.target)
    for draft in plan.settings:
        name = "asf-yaml-fragment.yml" if draft.kind == "asf-yaml-fragment" else draft.target
        (root / name).write_text(draft.content, encoding="utf-8")
        written.append(name)
    paths = [d.target for d in plan.workflows] + (
        [".asf.yaml"] if any(d.kind == "asf-yaml-fragment" for d in plan.settings) else []
    )
    extras = {
        "paths.txt": "".join(f"{p}\n" for p in paths),
        "commit-message.txt": _commit_message(plan, checked),
        "pr-body.md": _pr_body(plan, checked),
    }
    for name, text in extras.items():
        (root / name).write_text(text, encoding="utf-8")
    written.extend(extras)
    return written


# --- command line ------------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-hardening-apply-publish",
        description="Draft trusted-publishing workflows and settings for the H-RL-08 to H-RL-13 gaps.",
    )
    parser.add_argument("command", choices=("plan",))
    parser.add_argument(
        "--summary", type=Path, required=True, help="repo-hardening-report --out summary JSON"
    )
    parser.add_argument("--repository", required=True, help="owner/name")
    parser.add_argument("--registry", choices=sorted(REGISTRIES), default="pypi")
    parser.add_argument("--name", default="", help="workflow name (default: the registry)")
    parser.add_argument("--keys-url", required=True, help="the project's KEYS file (keys_file_url)")
    parser.add_argument("--build-command", required=True, help="the artefact's stage_command, one line")
    parser.add_argument("--dist-dir", default="dist", help="where the build command writes the files")
    parser.add_argument("--tag-regex", required=True, help="regular expression of a release tag name")
    parser.add_argument("--rc-regex", default=r"rc[0-9]+$", help="regular expression of a candidate tag name")
    parser.add_argument("--release-tag", action="append", default=[], help="release tag pattern, e.g. v*")
    parser.add_argument("--voted-url", help="URL of the voted files; '{tag}' is replaced with the tag")
    parser.add_argument("--environment", default="", help="upload environment (default: <registry>-publish)")
    parser.add_argument("--reviewer", action="append", default=[], help="release manager login (2 to 6)")
    parser.add_argument("--default-branch", default="main")
    parser.add_argument("--release-managers-team", help="slug of an existing visible release-managers team")
    parser.add_argument("--admin-contact", help="where admin requests go (delegated)")
    parser.add_argument("--package", action="append", default=[], help="PyPI project the workflow uploads")
    parser.add_argument(
        "--token-secret", action="append", default=[], help="secret holding the stored token, to retire"
    )
    parser.add_argument("--measure", action="append", help="restrict to this measure ID (repeatable)")
    parser.add_argument("--drafts-dir", type=Path, required=True, help="write drafts and review notes here")
    parser.add_argument("--out", type=Path, help="write the plan JSON here")
    return parser


def inputs_from_args(args: argparse.Namespace) -> PublishInputs:
    return PublishInputs(
        registry=args.registry,
        keys_url=args.keys_url,
        build_command=args.build_command,
        tag_regex=args.tag_regex,
        release_tags=tuple(args.release_tag),
        reviewers=tuple(args.reviewer),
        name=args.name,
        rc_regex=args.rc_regex,
        voted_url=args.voted_url,
        environment=args.environment,
        default_branch=args.default_branch,
        dist_dir=args.dist_dir,
        release_managers_team=args.release_managers_team,
        admin_contact=args.admin_contact,
        packages=tuple(args.package),
        token_secrets=tuple(args.token_secret),
    )


def run(argv: Sequence[str] | None = None) -> tuple[dict[str, Any], int]:
    args = _parser().parse_args(argv)
    try:
        summary = load_summary(args.summary)
        inputs = inputs_from_args(args)
        plan = plan_publish_drafts(summary, inputs, repository=args.repository, measures=args.measure)
        written = write_publish_drafts(plan, inputs, args.drafts_dir)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(plan.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except InputError as exc:
        return {"ok": False, "error": str(exc)}, EXIT_INPUT
    payload = plan.to_dict()
    payload.update(
        {"drafts_dir": str(args.drafts_dir), "out": str(args.out) if args.out else None, "written": written}
    )
    return payload, EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    payload, code = run(argv)
    sys.stdout.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
