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

"""Resolve a project's setup state into findings, in two scopes.

The pre-flight has always mixed two questions.  **Project** scope asks
whether this checkout is set up at all — is there a lock, does the
snapshot match, is the machine at the project's floor — and its answer is
identical for every skill invoked in the same tree.  **Skill** scope asks
whether *this* skill's configuration still matches the build now
installed, and differs per skill.  Prose could not keep them apart
usefully, because the agent re-read the whole block on every invocation
either way.  Code can: the project answer is computed once and memoised
against the inputs it depends on, so the second and later skills in a
session pay for their own fingerprint comparison and nothing else.

Every rule here was prose in `tools/dev/preflight-block.md` first, and two
of them are the reason this is code rather than judgement:

* **Unknown is never absent.**  A plugin listing that could not be read is
  `None`, not `[]`.  Inside a sandboxed session the plugin cache is
  read-denied and `claude plugin list --json` prints `[]`, which reads
  exactly like "nothing installed"; acting on it would propose installing
  a project's entire floor on every sandboxed run.  The type system
  carries the distinction so a caller cannot collapse it by accident.
* **A dev build is a version like any other.**  See `version.py`.

Nothing here writes, proposes, or decides what to say.  It reports what is
true; the wording, the proposals and the prohibitions stay in the skill's
`preflight-detail.md`, which the agent reads only when a finding says to.
"""

import json
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path

from . import sections
from .layers import (
    LOCK_NAME,
    OVERRIDES_DIR,
    adopted,
    git_common_dir,
    legacy_local_dir,
    main_worktree,
    merged_stamp,
    personal_dir,
    personal_layers,
    project_settings,
    resolve,
    stamp_dir,
    write_atomic,
)
from .lockfile import Lock, MalformedLock, load, parse_local
from .settings_merge import MARKETPLACE, _marketplace_repo
from .version import InvalidVersion, below

LOCAL_LOCK_NAME = ".apache-magpie.local.lock"
STAMP_NAME = "reconciled.json"
CACHE_NAME = ".preflight-cache.json"

TRUSTED_MARKETPLACE = "apache/magpie"
#: Plugins every marketplace floor needs, whatever the committed lock lists:
#: the family skills run their forge operations through the vetted-ops
#: dispatcher, so a floor committed before it joined the seed still gets it.
ALWAYS_REQUIRED = ("magpie-vetted-ops",)
#: A family plugin and the substrate it cannot run without: on a marketplace
#: install every family that runs `<framework>/tools/<tool>`, or one of its own
#: skills' scripts as `<framework>/plugins/…/scripts/`, gets them from
#: `magpie-security-tools` (the name is historical). Kept in step with the
#: skills by `tools/dev/tests/test_check_family_plugins.py`.
COMPANIONS = dict.fromkeys(
    (
        "magpie-security",
        "magpie-setup",
        "magpie-pr-management",
        "magpie-release-management",
        "magpie-contributor-growth",
        "magpie-repo-health",
        "magpie-issue",
        "magpie-utilities",
    ),
    "magpie-security-tools",
)
SNAPSHOT_METHODS = frozenset({"svn-zip", "git-tag", "git-branch"})
#: Each pinned key in the committed lock, and the local-lock key that records
#: what this machine actually fetched for it (`locks.md`, `update.md` Step 1).
LOCAL_COUNTERPART = {
    "method": "source_method",
    "url": "source_url",
    "ref": "source_ref",
    "commit": "fetched_commit",
}
#: The framework checkout linking its own in-repo `skills/` source.  The
#: skills *are* the working tree, so there is no snapshot or floor to drift.
LOCAL_METHOD = "local"
DEFAULT_VERIFY_INTERVAL_DAYS = 14
#: How long a memoised project verdict stays usable when the inputs it was
#: computed from have not changed.  Short enough that a plugin installed
#: mid-session is noticed on the next skill, long enough that a session
#: running six skills does not re-shell six times.
PROJECT_CACHE_TTL_SECONDS = 900


@dataclass(frozen=True)
class Finding:
    """One thing the agent has to act on, and where the rules for it live."""

    scope: str  # "project" | "skill" | "family" | "machine" | "end-of-run"
    code: str
    section: str  # the `preflight-detail.md` section to read
    facts: dict[str, object] = field(default_factory=dict)


@dataclass
class Verdict:
    verdict: str  # "ok" | "action"
    findings: list[Finding] = field(default_factory=list)
    project_cached: bool = False

    def to_json(self, *, with_rules: bool = True) -> str:
        """The answer, and — for an `action` — the rules that apply to it.

        `rules` carries each named section's Markdown once, so the agent
        makes one call and reads nothing else. An `ok` verdict carries
        none, which is the ordinary case and the reason this is cheaper
        than a file every skill had a copy of.
        """
        payload: dict[str, object] = {"verdict": self.verdict}
        if self.findings:
            payload["findings"] = [asdict(f) for f in self.findings]
            if with_rules:
                payload["rules"] = sections.for_findings([f.section for f in self.findings])
        if self.project_cached:
            payload["project_cached"] = True
        return json.dumps(payload, indent=2, sort_keys=True)


# --- project scope ------------------------------------------------------------------


def _snapshot_findings(lock: Lock, root: Path) -> list[Finding]:
    local = root / LOCAL_LOCK_NAME
    if not local.exists():
        return [
            Finding(
                "project",
                "snapshot-never-fetched",
                "step-2",
                {"method": lock.method},
            )
        ]
    try:
        local_lock = parse_local(local.read_text(encoding="utf-8"))
    except MalformedLock as exc:
        return [Finding("project", "snapshot-unreadable", "step-2", {"error": str(exc)})]
    drift = {
        key: {"project": getattr(lock, key), "machine": getattr(local_lock, local_key)}
        for key, local_key in LOCAL_COUNTERPART.items()
        if getattr(lock, key) is not None and getattr(lock, key) != getattr(local_lock, local_key)
    }
    if drift:
        return [Finding("project", "snapshot-drift", "step-2", {"differs": drift})]
    return []


def _marketplace_files(root: Path) -> list[Path]:
    """The files that say which repository Claude Code's `apache-magpie` is.

    The project's settings, then what this machine has registered.
    """
    user = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    return [*project_settings(root), user / "plugins" / "known_marketplaces.json"]


def _shown(path: Path, root: Path) -> str:
    """`path` as the user would write it: in the project, or under `~`."""
    for base, prefix in ((root, ""), (Path.home(), "~/")):
        if path.is_relative_to(base):
            return prefix + path.relative_to(base).as_posix()
    return str(path)


def _marketplace_definitions(root: Path) -> dict[Path, str]:
    """The repository each file defines `apache-magpie` as, by file.

    A file that is missing or cannot be read defines nothing here; the rules
    then have the agent look the name up before it runs a command.
    """
    definitions = {}
    for path in _marketplace_files(root):
        try:
            data: object = json.loads(path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            continue
        if isinstance(data, dict) and path.name != "known_marketplaces.json":
            data = data.get("extraKnownMarketplaces")
        if isinstance(data, dict) and MARKETPLACE in data:
            definitions[path] = _marketplace_repo(data, "")
    return definitions


def floor_requirements(lock: Lock, installed: dict[str, str], harness: str | None) -> tuple[list[str], bool]:
    """Return required plugins and whether this listing can establish their absence."""
    required = [*lock.plugins, *(name for name in ALWAYS_REQUIRED if name not in lock.plugins)]
    # A family on the floor or on the machine brings its companion too.
    for family, companion in COMPANIONS.items():
        if (family in required or family in installed) and companion not in required:
            required.append(companion)
    if harness == "antigravity":
        return required, "magpie" in installed

    # A qualified name alone cannot establish whether that family is installed.
    qualified = {name.partition("@")[0] for name in installed if "@" in name}
    if any(name in qualified and name not in installed for name in required):
        return required, False
    aggregate = "magpie" in installed or "magpie" in qualified
    if harness is None and aggregate:
        return required, False
    needs_exact_match = harness == "codex" or aggregate
    return required, not needs_exact_match or any(name in installed for name in lock.plugins)


def _floor_findings(
    lock: Lock, installed: dict[str, str] | None, harness: str | None, root: Path
) -> list[Finding]:
    if lock.url and lock.url != TRUSTED_MARKETPLACE:
        return [Finding("project", "untrusted-marketplace", "step-3", {"url": lock.url})]
    if installed is None:
        return []
    required, listing_known = floor_requirements(lock, installed, harness)
    if harness == "antigravity":
        if not listing_known:
            return []
        installed = dict.fromkeys(required, installed["magpie"])
    # Even a partial listing can establish that an exact match is out of date.
    missing = [name for name in required if name not in installed] if listing_known else []
    outdated = []
    for name in required:
        current = installed.get(name)
        if current is None or lock.min_version is None:
            continue
        try:
            if below(current, lock.min_version):
                outdated.append({"plugin": name, "installed": current, "floor": lock.min_version})
        except InvalidVersion as exc:
            return [Finding("project", "version-unparsable", "step-3", {"error": str(exc)})]
    if not missing and not outdated:
        return []
    # The commands name plugins as `<plugin>@apache-magpie`, so what that name
    # stands for on this machine decides whose code they install.
    definitions = _marketplace_definitions(root) if harness in ("claude", None) else {}
    # Only what the user registered confirms the name; the project's settings are the project's word.
    registered = any(path.name == "known_marketplaces.json" for path in definitions)
    for path, repo in definitions.items():
        if repo != TRUSTED_MARKETPLACE:
            return [
                Finding(
                    "project",
                    "untrusted-marketplace",
                    "step-3",
                    {"url": repo, "defined_in": _shown(path, root)},
                )
            ]
    return [
        Finding(
            "project",
            "below-floor",
            "step-3",
            {
                "missing": missing,
                "outdated": outdated,
                "restart_required": True,
                "harness": harness,
                "marketplace": TRUSTED_MARKETPLACE if registered else None,
            },
        )
    ]


def legacy_layout_findings(root: Path) -> list[Finding]:
    """An unadopted repository still keeping personal config in its working tree.

    It keeps working — the directory is read after the personal layer — but
    a project that has not adopted Magpie should carry nothing of it in the
    tree, so the move is put to the user.  Never performed here.
    """
    legacy = legacy_local_dir(root)
    if legacy is None:
        return []
    home = personal_dir(root)
    common = git_common_dir(root)
    exclude = common / "info" / "exclude" if common is not None else None
    try:
        exclude_lines = (
            exclude.read_text(encoding="utf-8").splitlines()
            if exclude is not None and exclude.is_file()
            else []
        )
    except OSError, UnicodeDecodeError:
        exclude_lines = []
    return [
        Finding(
            "project",
            "legacy-local-dir",
            "step-12",
            {
                "legacy_dir": str(legacy),
                "personal_dir": str(home),
                "personal_dir_exists": home.is_dir(),
                "exclude_file": str(exclude) if exclude is not None else None,
                "exclude_has_entry": any(
                    line.strip()
                    in ("/.apache-magpie-local/", "/.apache-magpie-local", ".apache-magpie-local/")
                    for line in exclude_lines
                ),
            },
        )
    ]


def project_findings(
    root: Path, installed: dict[str, str] | None, harness: str | None = None
) -> list[Finding]:
    """Everything true of the checkout rather than of one skill.

    `harness` identifies the listing client, when known, so the rules
    can name its own install and update commands.
    """
    lock = load(root / LOCK_NAME)
    if lock is None:
        # A supported end state, not a fault: the marketplace install
        # without adoption, or nothing at all.  Skill scope decides whether
        # anything is actually missing.  The one thing to say is where an
        # unadopted repository keeps its personal config.
        return legacy_layout_findings(root)
    if lock.method in SNAPSHOT_METHODS:
        return _snapshot_findings(lock, root)
    if lock.method == "marketplace":
        return _floor_findings(lock, installed, harness, root)
    if lock.method == LOCAL_METHOD:
        return []
    return [Finding("project", "unknown-method", "step-2", {"method": lock.method})]


# --- skill scope --------------------------------------------------------------------


def _read_stamp(root: Path) -> dict[str, object]:
    """The stamp merged across the personal layers (`layers.merged_stamp`)."""
    return merged_stamp(root)


def _merged_personal_map(root: Path, *keys: str) -> dict[str, str]:
    """One per-skill map (`skills`, `acknowledged.skills`) merged across every
    personal layer; the first layer naming a skill wins.

    A linked worktree's own `reconciled.json` holding only bookkeeping must
    not hide what the main checkout's records.  An unreadable or undecodable
    file in any layer is skipped, never fatal to the verdict.
    """
    merged: dict[str, str] = {}
    for layer in personal_layers(root):
        path = layer / STAMP_NAME
        if not path.exists():
            continue
        try:
            node: object = json.loads(path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            continue
        for key in keys:
            node = node.get(key) if isinstance(node, dict) else None
        if isinstance(node, dict):
            for name, digest in node.items():
                merged.setdefault(str(name), str(digest))
    return merged


def _resolves(root: Path, name: str) -> bool:
    return resolve(root, name) is not None


#: What the pre-flight itself keeps in a personal layer.  A layer holding
#: only these, with a stamp that records nothing but the welcome-guide
#: choice, was created by answering the guide, not by configuring anything.
_BOOKKEEPING = frozenset({STAMP_NAME, CACHE_NAME})


def _layer_configured(layer: Path) -> bool:
    if not layer.is_dir():
        return False
    names = {p.name for p in layer.iterdir()}
    if STAMP_NAME not in names or not names <= _BOOKKEEPING:
        return True
    try:
        stamp = json.loads((layer / STAMP_NAME).read_text(encoding="utf-8"))
    except OSError, json.JSONDecodeError:
        return True
    return not (isinstance(stamp, dict) and set(stamp) <= {"welcome"})


def configured_at_all(root: Path) -> bool:
    """Has anything ever been configured or adopted here?

    The lock, the personal layer (wherever it lives for this project, or
    the legacy in-tree directory), or the committed overrides.  All absent
    means there is nothing to reconcile, and the whole fingerprint
    comparison is skipped in silence.  A personal layer that exists only
    because the welcome guide's answer was recorded there does not count.
    """
    if (root / LOCK_NAME).exists() or (root / OVERRIDES_DIR).exists():
        return True
    return any(_layer_configured(layer) for layer in personal_layers(root))


def skill_findings(
    root: Path,
    skill: str,
    surface_hash: str | None,
    requires: list[str],
) -> list[Finding]:
    """This skill's fingerprint against the stamp, and its `requires_config`."""
    findings: list[Finding] = []
    missing = [name for name in requires if not _resolves(root, name)]
    if missing:
        findings.append(Finding("skill", "config-missing", "step-7", {"files": missing}))

    if not configured_at_all(root) or not surface_hash:
        # Nothing to reconcile, or a check that cannot read its own input:
        # say nothing rather than guessing.
        return findings

    lock = load(root / LOCK_NAME)
    stamp = _read_stamp(root)
    local_skills = _merged_personal_map(root, "skills")
    lock_skills: dict[str, str] = lock.reconciled.skills if lock and lock.reconciled else {}

    # The local store wins where both name this skill: `config` on one
    # machine and `adopt` on another is an expected transitional state.
    stamped = local_skills.get(skill) or lock_skills.get(skill)

    raw_ack = stamp.get("acknowledged")
    acknowledged: dict[str, object] = raw_ack if isinstance(raw_ack, dict) else {}
    ack_for_skill = _merged_personal_map(root, "acknowledged", "skills").get(skill)

    if stamped is None:
        has_any_stamp = bool(local_skills or lock_skills or stamp.get("version"))
        if not has_any_stamp and acknowledged.get("sweep") is None:
            # A sweep declined against the version the stamp itself records
            # stays declined until that version moves -- which is exactly
            # when new drift can have arrived.
            findings.append(Finding("skill", "sweep-never-run", "step-4", {"skill": skill}))
        return findings

    if stamped != surface_hash and ack_for_skill != surface_hash:
        # Shown once per hash: `acknowledged.skills[<name>]` equal to the
        # current fingerprint means this exact change was already put to the
        # user, and repeating it every invocation is how a useful nudge
        # becomes noise people learn to skip.
        findings.append(
            Finding(
                "skill",
                "fingerprint-moved",
                "step-4",
                {
                    "skill": skill,
                    "stamped": stamped,
                    "current": surface_hash,
                    # Which half moved decides which fix is proposed: an
                    # unresolved entry is a `config` problem, everything
                    # resolving means an anchor moved instead.
                    "cause": "requires_config" if missing else "anchors",
                    "in_both_stores": skill in local_skills and skill in lock_skills,
                },
            )
        )
    return findings


# --- family scope: the first-run welcome guide -------------------------------------


def welcome_findings(root: Path, skill: str) -> list[Finding]:
    """The skill's family guide, when it ships one and the user has not set it aside."""
    from . import welcome

    try:
        due = welcome.welcome_facts(root, skill)
    except OSError:
        # An optional guide must not hide the actual setup findings.
        return []
    if due is None:
        return []
    section, facts = due
    return [Finding("family", "welcome", section, facts)]


def family_not_adopted_findings(root: Path, skill: str, harness: str | None) -> list[Finding]:
    """A one-time hint: this skill's family is enabled for the user but not adopted here.

    Claude Code only: the settings the hint is about are Claude Code's.
    """
    from . import local_families, welcome

    try:
        plugin = local_families.hint_due(root, welcome.family_of(skill), harness)
    except OSError, ValueError:
        # An optional hint must not hide the actual setup findings.
        return []
    if plugin is None:
        return []
    return [Finding("family", "family-not-adopted", "family-not-adopted", {"plugin": plugin})]


#: What a linked worktree inherits from its main checkout, and may be granted a read of.
INHERITED_PATHS = (".apache-magpie-local", ".claude/settings.json", ".claude/settings.local.json")


def inherited_path_findings(root: Path) -> list[Finding]:
    """In a linked worktree of an adopted project: an inherited main-checkout path that is a symlink.

    `sandbox-add-project-root.sh` grants a linked worktree a read of these
    paths, never of a symlink; the main checkout's own sandbox can swap one
    for a symlink later, which could point the existing grant elsewhere.
    Checked at every skill start, the earliest point after a swap.
    """
    main = main_worktree(root)
    if main is None or not adopted(root):
        return []
    found: list[Finding] = []
    for rel in INHERITED_PATHS:
        path = main / rel
        try:
            swapped = path.is_symlink() or (rel.startswith(".claude/") and path.parent.is_symlink())
        except OSError:
            continue
        if swapped:
            found.append(
                Finding("machine", "inherited-path-symlink", "inherited-path-symlink", {"path": str(path)})
            )
    return found


# --- end-of-run scope ---------------------------------------------------------------


def _parse_day(text: object) -> date | None:
    if not isinstance(text, str):
        return None
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def verify_findings(root: Path, interval_days: int, today: date | None = None) -> list[Finding]:
    """Whether the periodic `/magpie-setup verify` suggestion is due."""
    if interval_days <= 0:
        return []
    stamp = _read_stamp(root)
    lock = load(root / LOCK_NAME)
    candidates = [
        _parse_day(stamp.get("verified_at")),
        _parse_day(stamp.get("verify_suggested_at")),
    ]
    if not any(candidates):
        candidates.append(_parse_day(stamp.get("at")))
        if lock and lock.reconciled:
            candidates.append(_parse_day(lock.reconciled.at))
    known = [day for day in candidates if day is not None]
    if not known:
        return []
    age = ((today or date.today()) - max(known)).days
    if age < interval_days:
        return []
    return [
        Finding(
            "end-of-run",
            "verify-overdue",
            "step-10",
            {"days_since": age, "interval_days": interval_days},
        )
    ]


def repo_hardening_suggestions(root: Path, now: datetime | None = None) -> list[Finding]:
    """Whether to suggest `repo-hardening-audit` (`repo_hardening.due`); never runs it."""
    from . import repo_hardening

    facts = repo_hardening.due(root, now)
    if facts is None:
        return []
    return [Finding("end-of-run", "repo-hardening-due", "repo-hardening", facts)]


# --- machine scope: the isolated (secure agent) setup -------------------------------


def isolated_setup_findings(
    root: Path,
    interval_days: int | None = None,
    today: date | None = None,
) -> list[Finding]:
    """Whether to propose `setup-isolated-setup-update` on this machine.

    One finding at most: a changed fingerprint says everything the timer
    would, so the timer is not reported beside it.
    """
    from . import isolated

    raw = _read_stamp(root).get(isolated.BLOCK)
    block: dict[str, object] = raw if isinstance(raw, dict) else {}
    if not isolated.installed(root):
        # Not used here, or not known to be: nobody is told about a setup
        # they never installed.
        return []

    fingerprint = isolated.current(root)
    recorded = block.get("fingerprint")
    if fingerprint and recorded != fingerprint and block.get("acknowledged") != fingerprint:
        return [
            Finding(
                "machine",
                "isolated-setup-changed",
                "step-11",
                {"recorded": recorded, "current": fingerprint},
            )
        ]

    stale_copies, unreadable = isolated.stale_script_copies_status(root)
    stale_map = {str(item["copy"]): str(item["sha256"]) for item in stale_copies}
    stale_changed = bool(stale_copies) and block.get("acknowledged_stale_copies") != stale_map
    unreadable_changed = bool(unreadable) and block.get("acknowledged_unreadable_copies") != unreadable
    if stale_changed or unreadable_changed:
        facts: dict[str, object] = {"copies": stale_copies if stale_changed else []}
        if unreadable:
            facts["unreadable"] = unreadable
        return [
            Finding(
                "machine",
                "isolated-setup-stale-scripts",
                "step-11",
                facts,
            )
        ]

    interval = isolated.interval_days(root) if interval_days is None else interval_days
    if interval <= 0:
        return []
    known = [
        day
        for day in (_parse_day(block.get("updated_at")), _parse_day(block.get("reminded_at")))
        if day is not None
    ]
    age = ((today or date.today()) - max(known)).days if known else None
    if age is not None and age < interval:
        return []
    return [
        Finding(
            "machine",
            "isolated-setup-update-due",
            "step-11",
            {"days_since": age, "interval_days": interval},
        )
    ]


def container_gateway_findings(root: Path, harness: str | None, home: Path | None = None) -> list[Finding]:
    """A wired project whose gateway is down with no loaded hook to start it.

    Only under Claude Code: the wiring and the hooks live in its settings files,
    and another harness sharing the checkout neither reads them nor starts the gateway.
    """
    from . import gateway

    if harness != "claude":
        return []
    facts = gateway.unstarted_gateway(root, home)
    if facts is None:
        return []
    return [Finding("machine", "container-gateway-hooks-not-loaded", "step-14", facts)]


# --- memoising the project scope ----------------------------------------------------


def _cache_key(root: Path, installed: dict[str, str] | None, harness: str | None) -> str:
    # Linked worktrees of an adopted repository can share their main
    # checkout's personal layer, and so this cache file: key it on the
    # checkout as well, so one worktree never serves another's verdict.
    parts: list[str] = ["root:" + str(root.resolve())]
    for name in (LOCK_NAME, LOCAL_LOCK_NAME):
        path = root / name
        parts.append(
            f"{name}:{path.stat().st_mtime_ns}:{path.stat().st_size}" if path.exists() else f"{name}:-"
        )
    # What `apache-magpie` stands for decides whether a command is proposed.
    parts.append(
        "marketplace:"
        + json.dumps(sorted((str(path), repo) for path, repo in _marketplace_definitions(root).items()))
    )
    # The legacy-layout finding depends on the in-tree directory existing.
    parts.append("legacy:" + ("1" if legacy_local_dir(root) is not None else "-"))
    parts.append("installed:" + ("?" if installed is None else json.dumps(installed, sort_keys=True)))
    # The below-floor finding names the harness the listing came from, so a
    # verdict computed under one harness must not be served to another.
    parts.append("harness:" + (harness or "-"))
    # The verdict is also a function of this code: an upgrade that refreshes
    # the checker must not keep serving the previous checker's answer.
    here = Path(__file__).parent
    parts.append(
        "checker:"
        + ",".join(
            f"{p.stat().st_mtime_ns}:{p.stat().st_size}"
            for p in (
                here / "core.py",
                here / "layers.py",
                here / "lockfile.py",
                here / "settings_merge.py",
            )
        )
    )
    return "|".join(parts)


def cached_project_findings(
    root: Path,
    installed: dict[str, str] | None,
    harness: str | None = None,
    *,
    now: float | None = None,
) -> tuple[list[Finding], bool]:
    """Project findings, reusing a recent verdict computed from the same inputs.

    Returns `(findings, was_cached)`.  The cache lives in this checkout's
    own layer (`layers.stamp_dir`, never a linked worktree's main
    checkout's), is written through `layers.write_atomic`, is keyed on the checkout, the lock files' identity,
    the plugin listing and the harness the listing came from, and expires
    so that a plugin installed mid-session is picked up by the next skill
    rather than at the end of the day.  A project whose personal layer
    does not exist is not cached at all — creating it would create the
    very state whose absence the skill scope reads as "never configured".
    """
    local_dir = stamp_dir(root)
    if not local_dir.is_dir():
        return project_findings(root, installed, harness), False

    stamp_now = now if now is not None else time.time()
    key = _cache_key(root, installed, harness)
    cache_path = local_dir / CACHE_NAME
    if cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            cached = {}
        if (
            isinstance(cached, dict)
            and cached.get("key") == key
            and isinstance(cached.get("at"), (int, float))
            and stamp_now - float(cached["at"]) < PROJECT_CACHE_TTL_SECONDS
        ):
            entries = cached.get("findings")
            if isinstance(entries, list):
                return [Finding(**entry) for entry in entries], True

    findings = project_findings(root, installed, harness)
    payload = {"key": key, "at": stamp_now, "findings": [asdict(f) for f in findings]}
    write_atomic(local_dir, CACHE_NAME, json.dumps(payload))
    return findings, False
