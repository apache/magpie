#!/usr/bin/env magpie-python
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
"""Collect the apache-magpie adoption state of a repo as JSON.

Read-only. Enumerates the on-disk adoption artefacts —
the two lock files, the framework-skill symlinks across every
agent target, the snapshot, the config layers (the committed
.apache-magpie-overrides/ and the personal layer — .apache-magpie-local/
in an adopted repo, <git-common-dir>/apache-magpie/ otherwise), the
post-checkout hook, and the .gitignore coverage — and emits a single JSON document the
``setup-status`` skill renders into a dashboard.

The script never fetches over the network and never writes: the
upstream-tip drift check and any remediation belong to
``setup verify`` / ``setup update``.

Usage::

    python3 collect_status.py [--repo <path>] [--pretty]

``--repo`` defaults to the git top-level of the current directory,
falling back to the current directory when git is unavailable.
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

# The agent-target registry is owned by plugins/magpie-setup/skills/setup/agents.md
# ("## The registry") — the single source of truth. At runtime the
# collector PARSES that table (see load_agent_targets), so adding a
# vendor row there automatically flows into this dashboard with no
# edit here. The list below is only a FALLBACK used when agents.md
# cannot be located or parsed (e.g. a partial snapshot). Keep it a
# faithful mirror so the fallback degrades gracefully. The first
# entry is the canonical home every other target relays into;
# `reads` names the agents that read each directory (per-user
# global paths like ~/.codex/skills/ are out of scope — adoption is
# project-scope only).
_FALLBACK_TARGETS = [
    (
        "universal",
        ".agents/skills",
        "canonical",
        (
            "Codex, Cursor, Antigravity, GitHub Copilot, OpenCode, Pi, Goose, "
            "Cline, Zed, Warp, Amp, and the rest of the shared-path cluster"
        ),
    ),
    ("claude-code", ".claude/skills", "relay", "Claude Code"),
    ("github", ".github/skills", "relay", "GitHub's skill loader"),
    ("windsurf", ".windsurf/skills", "relay", "Windsurf"),
    ("goose", ".goose/skills", "relay", "Goose"),
]


def _strip_md(cell: str) -> str:
    """Drop backticks and bold markers from a table cell."""
    return cell.replace("`", "").replace("**", "").strip()


def load_agent_targets() -> tuple[list[tuple[str, str, str, str]], str]:
    """Parse the registry table from the sibling setup skill's
    agents.md, the single source of truth. Returns (targets,
    source) where source is "agents.md" on success or "fallback".

    Located relative to this script (`../../setup/agents.md`),
    which holds in both the framework-source and snapshot layouts
    since the skill dir structure is identical in each.
    """
    agents_md = Path(__file__).resolve().parent / ".." / ".." / "setup" / "agents.md"
    try:
        text = agents_md.read_text(encoding="utf-8")
    except OSError:
        return _FALLBACK_TARGETS, "fallback"

    targets: list[tuple[str, str, str, str]] = []
    in_table = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            in_table = False
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 4:
            continue
        header = _strip_md(cells[0]).lower()
        if header in ("target id", ""):
            in_table = header == "target id" or in_table
            continue
        if set(_strip_md(cells[0])) <= {"-", ":"}:  # the |---| divider
            continue
        if not in_table:
            continue
        target_id = _strip_md(cells[0])
        skills_dir = _strip_md(cells[1]).rstrip("/")
        kind = "canonical" if "canonical" in cells[2].lower() else "relay"
        reads = _strip_md(cells[3])
        if target_id and skills_dir:
            targets.append((target_id, skills_dir, kind, reads))

    if not targets:
        return _FALLBACK_TARGETS, "fallback"
    return targets, "agents.md"


# Opt-in families the lock can record. Membership is read from each
# skill's ``family:`` frontmatter key (see skills/setup/SKILL.md
# Golden rule 8), NOT the name prefix — families like ``repo-health``
# and ``contributor-growth`` span several prefixes. ``setup`` and
# ``utilities`` are always-on; anything with no readable family lands
# in "other".
OPT_IN_FAMILIES = [
    "security",
    "pr-management",
    "issue",
    "release-management",
    "repo-health",
    "pairing",
    "mentoring",
    "contributor-growth",
]
ALWAYS_ON_FAMILIES = ["setup", "utilities"]


def repo_root(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).resolve()
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=True,
        )
        return Path(out.stdout.strip()).resolve()
    except subprocess.CalledProcessError, FileNotFoundError:
        return Path.cwd().resolve()


def parse_lock(path: Path) -> dict[str, Any] | None:
    """Parse a ``key: value`` lock file, dropping comments/blanks.

    One shape needs more than a flat key/value pair: a
    ``method: marketplace`` lock's ``plugins:`` key has no inline
    value and is instead followed by a ``- name`` list (the floor).
    A bare ``key:`` line is looked ahead for such a block and, when
    found, stored as a list; every other key stays a plain string.
    """
    if not path.is_file():
        return None
    lines = path.read_text(encoding="utf-8").splitlines()
    data: dict[str, Any] = {}
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i].strip()
        i += 1
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        if value:
            data[key] = value
            continue
        items: list[str] = []
        while i < n:
            nxt = lines[i].strip()
            if nxt.startswith("- "):
                items.append(nxt[2:].strip())
                i += 1
                continue
            if not nxt or nxt.startswith("#"):
                i += 1
                continue
            break
        data[key] = items if items else value
    return data


def read_family(skill_dir: Path) -> str:
    """Read the ``family:`` frontmatter key from a skill's SKILL.md.

    Returns the declared family, or ``"other"`` when the SKILL.md is
    absent / unreadable or declares no family. Membership is never
    inferred from the name prefix (Golden rule 8)."""
    skill_md = skill_dir / "SKILL.md"
    try:
        text = skill_md.read_text(encoding="utf-8")
    except OSError, UnicodeDecodeError:
        return "other"
    if not text.startswith("---"):
        return "other"
    end = text.find("\n---", 3)
    frontmatter = text[3:end] if end != -1 else text
    for raw in frontmatter.splitlines():
        line = raw.strip()
        if line.startswith("family:"):
            return line.partition(":")[2].strip() or "other"
    return "other"


def link_info(entry: Path, root: Path) -> dict:
    """Describe one ``magpie-*`` directory entry."""
    name = entry.name
    skill = name[len("magpie-") :]
    info: dict = {"name": name, "skill": skill}
    if not entry.is_symlink():
        info.update(is_symlink=False, resolves=False, raw_target=None)
        # A non-symlink magpie-* (e.g. the committed magpie-setup
        # copy in an adopter repo) still resolves if it holds a
        # SKILL.md.
        info["resolves"] = (entry / "SKILL.md").is_file()
        info["kind"] = "copy" if info["resolves"] else "broken"
        info["family"] = read_family(entry)
        return info
    raw = os.readlink(entry)
    info["raw_target"] = raw
    info["is_symlink"] = True
    resolved = (entry.parent / raw).resolve() if not os.path.isabs(raw) else Path(raw)
    info["resolves"] = (resolved / "SKILL.md").is_file()
    # Family comes from the target skill's frontmatter (Golden rule 8),
    # not the symlink name. A relay points at the canonical entry, which
    # itself points at the skill dir — resolve() collapses both hops.
    info["family"] = read_family(resolved)
    # Relay links point back at the canonical .agents/skills home;
    # canonical links point at the snapshot or the in-repo source.
    if ".agents/skills/magpie-" in raw:
        info["kind"] = "relay"
    elif ".apache-magpie/" in raw:
        info["kind"] = "canonical-snapshot"
    else:
        info["kind"] = "canonical-source"
    return info


def collect_targets(root: Path, registry: list[tuple]) -> list[dict]:
    targets = []
    for target_id, rel, expected_kind, reads in registry:
        d = root / rel
        rec: dict = {
            "id": target_id,
            "dir": rel,
            "expected_kind": expected_kind,
            "reads": reads,
            "present": d.is_dir(),
            "entries": [],
        }
        if d.is_dir():
            entries = sorted(p for p in d.iterdir() if p.name.startswith("magpie-"))
            rec["entries"] = [link_info(p, root) for p in entries]
        rec["magpie_count"] = len(rec["entries"])
        rec["live_count"] = sum(1 for e in rec["entries"] if e["resolves"])
        rec["dangling"] = [e["name"] for e in rec["entries"] if not e["resolves"]]
        targets.append(rec)
    return targets


def families_installed(canonical_entries: list[dict]) -> dict:
    """Group the canonical (universal) entries by family."""
    fam: dict[str, list[str]] = {}
    for e in canonical_entries:
        if not e["resolves"]:
            continue
        fam.setdefault(e["family"], []).append(e["skill"])
    for v in fam.values():
        v.sort()
    summary = {
        "opt_in": {f: sorted(fam.get(f, [])) for f in OPT_IN_FAMILIES},
        "always_on": {f: sorted(fam.get(f, [])) for f in ALWAYS_ON_FAMILIES},
        "other": sorted(fam.get("other", [])),
    }
    summary["opt_in_present"] = [f for f in OPT_IN_FAMILIES if fam.get(f)]
    summary["opt_in_absent"] = [f for f in OPT_IN_FAMILIES if not fam.get(f)]
    return summary


def compute_drift(committed: dict | None, local: dict | None) -> dict:
    if committed is None:
        return {"checked": False, "reason": "not adopted (no committed lock)"}
    if committed.get("method") == "local":
        return {"checked": False, "reason": "method:local — no remote snapshot to drift against"}
    if committed.get("method") == "marketplace":
        return {
            "checked": False,
            "reason": "method:marketplace — installed via the plugin manager, "
            "no snapshot or local lock to drift against",
        }
    if local is None:
        return {"checked": False, "reason": "local lock absent — snapshot not fetched on this machine"}
    pairs = [
        ("method", committed.get("method"), local.get("source_method")),
        ("url", committed.get("url"), local.get("source_url")),
        ("ref", committed.get("ref"), local.get("source_ref")),
    ]
    mismatches = [
        {"field": field, "committed": committed, "local": local}
        for field, committed, local in pairs
        if committed is not None and local is not None and committed != local
    ]
    return {
        "checked": True,
        "in_sync": not mismatches,
        "mismatches": mismatches,
        "note": "upstream-tip check for git-branch needs network — run setup verify",
    }


# --- where Magpie config lives ------------------------------------------------
# A copy of `setup/setup_preflight/layers.py`, inlined because this file runs
# as a plain script.  Keep `git_common_dir` identical to that copy;
# `tools/setup-preflight/tests/test_layers.py` checks every copy.

LOCK_NAME = ".apache-magpie.lock"
LOCAL_DIR = ".apache-magpie-local"
OVERRIDES_DIR = ".apache-magpie-overrides"
GIT_HOME_NAME = "apache-magpie"


def _absolute(path: Path) -> Path:
    return Path(os.path.normpath(os.path.abspath(path)))


def git_common_dir(root: Path) -> Path | None:
    """The repository's common git directory, or `None` when `root` is not a repo.

    `<root>/.git` a directory → that directory.  A file reading
    `gitdir: <path>` (a linked worktree, or a submodule) → that worktree git
    directory, and then the directory its `commondir` file names (relative
    to the worktree git directory), when it has one.  Relative paths resolve
    against the file that holds them.
    """
    dotgit = _absolute(root) / ".git"
    if dotgit.is_dir():
        return dotgit
    if not dotgit.is_file():
        return None
    try:
        first = dotgit.read_text(encoding="utf-8").splitlines()[0].strip()
    except OSError, UnicodeDecodeError, IndexError:
        return None
    if not first.startswith("gitdir:"):
        return None
    target = first.removeprefix("gitdir:").strip()
    if not target:
        return None
    gitdir = _absolute(dotgit.parent / target)
    if not gitdir.is_dir():
        return None
    commondir = gitdir / "commondir"
    if not commondir.is_file():
        return gitdir
    try:
        common = commondir.read_text(encoding="utf-8").strip()
    except OSError, UnicodeDecodeError:
        return None
    if not common:
        return gitdir
    resolved = _absolute(gitdir / common)
    return resolved if resolved.is_dir() else None


def adopted(root: Path) -> bool:
    """Whether the project has adopted Magpie: a committed lock exists."""
    return (root / LOCK_NAME).is_file()


def main_worktree(root: Path) -> Path | None:
    """The main checkout of the linked worktree `root`, or `None`.

    `<root>/.git` a file whose common git directory is named `.git` and is
    the `.git` directory of its parent (a non-bare main checkout) → that
    parent.  `None` for the main checkout itself, a bare repository, a
    submodule, or no repository.  Reads files only, never spawns `git`.

    The main checkout is located from the worktree's `.git` file, which an
    agent able to write the worktree can rewrite.  That only selects
    configuration the agent could already write into the worktree's own
    `.apache-magpie-local/`, so following it grants no new capability.
    """
    if not (_absolute(root) / ".git").is_file():
        return None
    common = git_common_dir(root)
    if common is None or common.name != ".git":
        return None
    main = common.parent
    return main if (main / ".git").is_dir() else None


def svn_admin_dir(root: Path) -> Path | None:
    """`<root>/.svn` when `root` is the root of a Subversion working copy, else `None`.

    Subversion keeps one `.svn`, holding a `wc.db`, at the root of a working
    copy.  Only `root`'s own is accepted, as with `.git`: following one in an
    ancestor would let any directory above the project redirect where its
    configuration is read and written.  Reads files only, never spawns `svn`.
    """
    admin = _absolute(root) / ".svn"
    return admin if (admin / "wc.db").is_file() else None


def unadopted_home(root: Path) -> Path:
    """Where an unadopted project keeps personal configuration; never created here.

    `<git-common-dir>/apache-magpie` in a git repository, else
    `<.svn>/apache-magpie` in a Subversion working copy: both inside the
    VCS's own directory, so never committed.  With no VCS at all there is
    nothing to commit it to, so it is the in-tree `<root>/.apache-magpie-local`.

    A VCS directory is trusted as the home only when it is this user's and
    the only one at the root.  With both a `.git` and a Subversion working
    copy there, one may be versioned content of the other's checkout
    (Subversion versions a `.git/`, git a `.svn/`), so a crafted tree could
    supply configuration where nobody looks; and a directory another user
    owns is one git itself would not trust (`safe.directory`).  Either way
    the home is the in-tree `<root>/.apache-magpie-local`, in plain sight.
    """
    common = git_common_dir(root)
    svn = svn_admin_dir(root)
    admin = common if svn is None else svn if common is None else None
    if admin is None:
        return root / LOCAL_DIR
    getuid = getattr(os, "getuid", None)
    try:
        if getuid is not None and os.stat(admin).st_uid != getuid():
            return root / LOCAL_DIR
    except OSError:
        return root / LOCAL_DIR
    return admin / GIT_HOME_NAME


def personal_dir(root: Path) -> Path:
    """Where this user's configuration for `root` is written; never created here.

    Adopted → `<root>/.apache-magpie-local`, except in a linked worktree
    that has none while its main checkout has one: then the main
    checkout's, so a worktree writes where it already reads.  Not adopted →
    `unadopted_home`.  May not exist yet.
    """
    if adopted(root):
        own = root / LOCAL_DIR
        main = main_worktree(root)
        if _holds_config(own) or main is None or not (main / LOCAL_DIR).is_dir():
            return own
        return main / LOCAL_DIR
    return unadopted_home(root)


#: Personal-layer entries that are bookkeeping, never configuration: the
#: stamp, the pre-flight cache, the container gateway's run directory and a
#: checker copy.  Dot-files (temporary files among them) never count either.
BOOKKEEPING = frozenset(
    {"reconciled.json", "repo-health-state.json", ".preflight-cache.json", "run", "setup_preflight"}
)


def _holds_config(layer: Path) -> bool:
    """Whether `layer` holds any configuration, not only bookkeeping.

    A layer that exists but cannot be listed counts as holding some, so
    configuration is never redirected away from it on a read error.
    """
    try:
        names = [entry.name for entry in layer.iterdir()]
    except FileNotFoundError, NotADirectoryError:
        return False
    except OSError:
        return True
    return any(name not in BOOKKEEPING and not name.startswith(".") for name in names)


def personal_layers(root: Path) -> list[Path]:
    """Every personal directory a config file is looked up in, first match wins.

    Adopted → `<root>/.apache-magpie-local`, then, in a linked worktree,
    the main checkout's when it exists: `.apache-magpie-local/` is
    gitignored, so a new worktree has none, and a file missing from its own
    is found in the main checkout's.  Not adopted → `unadopted_home`
    (in git, already shared by every worktree), then a legacy in-tree
    `.apache-magpie-local/`.
    """
    if adopted(root):
        found = [root / LOCAL_DIR]
        main = main_worktree(root)
        if main is not None and (main / LOCAL_DIR).is_dir():
            found.append(main / LOCAL_DIR)
        return found
    found = [unadopted_home(root)]
    legacy = root / LOCAL_DIR
    if legacy.is_dir() and legacy not in found:
        found.append(legacy)
    return found


def config_layers(root: Path) -> list[Path]:
    """Every directory a config file is looked up in, first match wins."""
    return [*personal_layers(root), root / OVERRIDES_DIR]


def gitignore_coverage(root: Path, targets: list[dict]) -> dict:
    gi = root / ".gitignore"
    text = gi.read_text(encoding="utf-8") if gi.is_file() else ""
    lines = {ln.strip() for ln in text.splitlines()}
    cov: dict[str, Any] = {
        "present": gi.is_file(),
        "snapshot_ignored": "/.apache-magpie/" in lines,
        "local_lock_ignored": "/.apache-magpie.local.lock" in lines,
        # Only an adopted repo keeps its personal layer in the working tree;
        # elsewhere it lives inside the git directory and needs no entry.
        "local_overrides_ignored": ("/.apache-magpie-local/" in lines) if adopted(root) else None,
        "settings_local_ignored": "/.claude/settings.local.json" in lines,
        "targets": {},
    }
    for t in targets:
        if not t["present"]:
            continue
        glob = f"/{t['dir']}/magpie-*"
        keep_setup = f"!/{t['dir']}/magpie-setup"
        keep_all = f"!/{t['dir']}/magpie-*"
        cov["targets"][t["id"]] = {
            # normal-adopter pattern: ignore the relayed/snapshot
            # symlinks, un-ignore only the committed bootstrap.
            "glob_ignored": glob in lines,
            "setup_unignored": keep_setup in lines,
            # self-adoption pattern: every magpie-* symlink is
            # committed, so the whole glob is un-ignored.
            "all_unignored": keep_all in lines,
        }
    return cov


def override_dir_status(d: Path | None) -> dict:
    """Describe one override directory (committed or personal)."""
    if d is None or not d.is_dir():
        return {"present": False, "has_readme": False, "skill_count": 0}
    skill_files = [p for p in d.iterdir() if p.is_file() and p.suffix == ".md" and p.name != "README.md"]
    return {
        "present": True,
        "has_readme": (d / "README.md").is_file(),
        "skill_count": len(skill_files),
    }


def personal_layer_status(root: Path) -> dict:
    """Where this user's personal layer is, what it holds, and any legacy copy."""
    home = personal_dir(root)
    if adopted(root):
        # A linked worktree with no `.apache-magpie-local/` of its own uses
        # its main checkout's.
        location = "in-tree" if home == root / LOCAL_DIR else "main-checkout"
    elif git_common_dir(root) is not None:
        location = "git-dir"
    elif svn_admin_dir(root) is not None:
        location = "svn-dir"
    else:
        # No version control: the in-tree directory is the personal layer.
        location = "in-tree"
    status = override_dir_status(home)
    status["path"] = str(home)
    status["location"] = location
    status["layers"] = [str(p) for p in personal_layers(root)]
    legacy = root / LOCAL_DIR
    status["legacy_in_tree"] = (not adopted(root)) and legacy.is_dir() and legacy != home
    return status


def display_path(root: Path, path: str | None) -> str:
    if path is None:
        return "none (not a git repository)"
    try:
        return Path(path).relative_to(root).as_posix() + "/"
    except ValueError:
        return path + "/"


def hook_status(root: Path) -> dict:
    common = git_common_dir(root)
    hook = (common if common is not None else root / ".git") / "hooks" / "post-checkout"
    if not hook.is_file():
        return {"present": False}
    content = hook.read_text(encoding="utf-8", errors="replace")
    return {
        "present": True,
        "executable": os.access(hook, os.X_OK),
        "has_sandbox_helper": "sandbox-add-project-root.sh" in content,
        # The hook template dropped `<slash-command> verify --auto-fix-symlinks`
        # long ago (a slash command is not shell-callable, so it errored on
        # every checkout). A hook still carrying it is stale — `setup update`
        # re-installs the current template.
        "has_stale_verify_line": "--auto-fix-symlinks" in content,
    }


def verdict(d: dict) -> str:
    """A one-line health verdict, computed deterministically."""
    if not d["adopted"]:
        return "❌ not adopted"
    bad = warn = False
    for t in d["agent_targets"]:
        if t["present"] and t["dangling"]:
            bad = True
        if t["present"] and t["magpie_count"] == 0:
            warn = True
    dr = d["drift"]
    if dr.get("checked") and not dr.get("in_sync"):
        fields = {m["field"] for m in dr.get("mismatches", [])}
        if fields & {"method", "url"}:
            bad = True
        elif fields:
            warn = True
    if bad:
        return "❌ action needed"
    if warn:
        return "⚠️ needs attention"
    return "✅ healthy"


def render_markdown(d: dict) -> str:
    """Render the deterministic dashboard as GitHub-flavoured
    Markdown: a pipe table for the agent-target matrix (narrow
    columns only) plus a `serves` bullet legend for the wide
    agents-served text. Keeping that one wide field out of the table
    is what stops the table from wrapping and breaking."""
    repo = os.path.basename(d["repo"].rstrip("/")) or d["repo"]
    cl = d["committed_lock"] or {}
    if d["mode"] == "marketplace":
        # A marketplace lock is a floor, never a pin (locks.md) — do not
        # label its `url` as "pinned".
        pin = f"floor ≥{cl.get('min_version', '—')}"
    else:
        pin = cl.get("ref") or cl.get("source") or cl.get("url") or "—"
    mode = d["mode"] or "—"
    if d["self_adopted"]:
        mode += " (self-adopted)"

    out: list[str] = []
    out.append(f"## apache-magpie adoption — {repo}")
    out.append("")
    out.append(f"**mode:** {mode} · **pinned:** {pin} · **verdict:** {verdict(d)}")
    out.append("")

    # Adoption floor (method: marketplace only) — offline-safe: this
    # collector never calls `claude plugin list`, so it can report the
    # committed floor but never what is actually installed. That
    # comparison is `setup verify`'s job, not this dashboard's.
    if d["mode"] == "marketplace":
        # A hand-edited lock can carry `plugins` as an inline scalar rather
        # than a list; iterating that would walk its characters and render a
        # garbage table with no error, so anything but a list is no floor.
        raw_plugins = cl.get("plugins")
        plugins = raw_plugins if isinstance(raw_plugins, list) else []
        out.append(f"### Adoption floor (`min_version` {cl.get('min_version', '—')})")
        out.append("")
        # `url` is a security boundary (locks.md) — the pre-flight only acts
        # unasked when it is `apache/magpie`, so the one read-only "what did
        # this repo adopt" surface has to show it.
        out.append(f"**marketplace `url`:** `{cl.get('url', '—')}`")
        out.append("")
        out.append("| Floor |")
        out.append("|---|")
        for p in plugins:
            out.append(f"| {p} |")
        if raw_plugins is not None and not isinstance(raw_plugins, list):
            out.append("| ⚠️ `plugins` in the lock is not a list — fix the lock |")
        out.append("")
        out.append(
            "`status` does not know what is installed on this machine — "
            "that needs `claude plugin list`, which this offline check "
            "never runs. Run `/magpie-setup verify` for the "
            "floor-vs-installed comparison."
        )
        out.append("")

    # Agent targets — a Markdown pipe table (narrow columns); the
    # wide agents-served text goes in the bullet legend below.
    out.append("### Agent targets")
    out.append("")
    out.append("| Target | Dir | Kind | Skills | Status |")
    out.append("|---|---|---|---|---|")
    for t in d["agent_targets"]:
        if not t["present"]:
            status, skills = "⚪ absent", "—"
        elif t["magpie_count"] == 0:
            status, skills = "⚠️ unwired", "0"
        elif t["dangling"]:
            status, skills = f"❌ {len(t['dangling'])} broken", str(t["magpie_count"])
        else:
            status, skills = "✅ wired", str(t["magpie_count"])
        kind = (sorted({e["kind"] for e in t["entries"]}) or [t["expected_kind"]])[0]
        out.append(f"| {t['id']} | `{t['dir']}` | {kind} | {skills} | {status} |")
    out.append("")
    out.append("**serves** (which agents read each target dir):")
    out.append("")
    for t in d["agent_targets"]:
        out.append(f"- `{t['id']}` — {t['reads']}")
    if d["registry_source"] != "agents.md":
        out.append("- ⚠️ registry from built-in fallback (agents.md unreadable) — may be stale")
    out.append("")

    # Skill families — a Markdown table.
    fam = d["families"]
    out.append("### Skill families")
    out.append("")
    out.append("| Family | Type | Installed |")
    out.append("|---|---|---|")
    for f in OPT_IN_FAMILIES:
        n = len(fam["opt_in"][f])
        out.append(f"| {f} | opt-in | {'✅ ' + str(n) if n else '— none'} |")
    out.append(f"| setup | always-on | {len(fam['always_on']['setup'])} |")
    out.append(f"| utilities | always-on | {len(fam['always_on']['utilities'])} |")
    out.append(f"| other | — | {len(fam['other'])} |")
    out.append("")

    # Drift & integrity.
    dr = d["drift"]
    if dr.get("in_sync"):
        drift_line = "✅ in sync"
    elif not dr.get("checked"):
        drift_line = f"n/a ({dr.get('reason', '')})"
    else:
        drift_line = "⚠️ drift → `setup update`"
    if d["self_adopted"]:
        snap = "in-repo source (local)"
    elif d["mode"] == "marketplace":
        snap = "n/a (installed via the plugin manager)"
    elif d["snapshot"]["present"]:
        snap = "present"
    else:
        snap = "❌ missing"
    out.append("### Drift & integrity")
    out.append("")
    out.append(f"- **drift:** {drift_line} · **snapshot:** {snap}")
    ov = d["overrides"]
    local_ov = d["local_overrides"]
    ov_text = f"present ({ov['skill_count']} skill(s))" if ov["present"] else "—"
    local_ov_text = f"present ({local_ov['skill_count']} skill(s))" if local_ov["present"] else "—"
    out.append(
        f"- **shared overrides** (`.apache-magpie-overrides/`): {ov_text} · "
        f"**personal overrides** (`{display_path(Path(d['repo']), local_ov.get('path'))}`): {local_ov_text}"
    )
    if local_ov.get("location") == "main-checkout":
        out.append(
            "- **personal layer from the main checkout** — this linked worktree has no "
            "`.apache-magpie-local/` of its own, so it reads and writes its main checkout's"
        )
    if local_ov.get("legacy_in_tree"):
        out.append(
            "- ⚠️ **legacy `.apache-magpie-local/` in the working tree** — this repo has not adopted "
            "Magpie, so personal config belongs in the git directory; the pre-flight proposes the move"
        )
    out.append(f"- **hook:** {'installed' if d['post_checkout_hook']['present'] else '—'}")
    out.append("- → deep check (integrity, permissions, worktrees): `setup verify`")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=None, help="repo root (default: git top-level)")
    parser.add_argument(
        "--format",
        choices=["json", "md"],
        default="md",
        help="md (default, the deterministic dashboard) or json (machine-readable)",
    )
    parser.add_argument("--pretty", action="store_true", help="indent the JSON output")
    args = parser.parse_args(argv)

    root = repo_root(args.repo)
    committed = parse_lock(root / ".apache-magpie.lock")
    local = parse_lock(root / ".apache-magpie.local.lock")

    registry, registry_source = load_agent_targets()
    targets = collect_targets(root, registry)
    canonical = next(
        (t for t in targets if t["expected_kind"] == "canonical"),
        targets[0] if targets else {"entries": []},
    )

    snapshot = root / ".apache-magpie"
    method = committed.get("method") if committed else None

    result = {
        "repo": str(root),
        "adopted": committed is not None,
        "mode": method,
        "self_adopted": method == "local",
        "committed_lock": committed,
        "local_lock": local,
        "snapshot": {
            "present": snapshot.exists(),
            "is_symlink": snapshot.is_symlink(),
        },
        "drift": compute_drift(committed, local),
        "registry_source": registry_source,
        "agent_targets": targets,
        "active_target_ids": [t["id"] for t in targets if t["present"]],
        "families": families_installed(canonical["entries"]),
        "overrides": override_dir_status(root / OVERRIDES_DIR),
        "local_overrides": personal_layer_status(root),
        "post_checkout_hook": hook_status(root),
        "gitignore": gitignore_coverage(root, targets),
    }

    if args.format == "md":
        sys.stdout.write(render_markdown(result))
    else:
        json.dump(result, sys.stdout, indent=2 if args.pretty else None, sort_keys=False)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
