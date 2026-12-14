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

"""The reminder about the plugin a project's security-model implementation needs.

The security family's model skills write and check a threat model through the
implementation of the security-model contract (`tools/security-model/`) that
the project names in `<project-config>/security-model.md`
(`security_model.implementation`).  `built-in` needs no plugin, and is what a
project that names none gets, so the pre-flight recommends nothing then.  An
implementation backed by a Claude Code plugin (`IMPLEMENTATIONS`) gets, for
the model and triage skills only, one of three cases:

* **`missing`** — Claude Code has no install of the implementation's plugin
  that applies here (user scope, or project or local scope for this checkout).
* **`stale`** — the installed version or commit differs from the local
  clone of its marketplace.
* **`rubric-changed`** — the threat model's §1.1 header records the rubric it
  was written against (`Rubric | <implementation> <version> @ <commit>`),
  names this implementation, and the installed copy is another one.

Offline and read-only: it reads Claude Code's plugin records, the
marketplace clone and the model file, and nothing else.  On any other
harness, or when a file it needs is unreadable or malformed, it says
nothing: a reminder it cannot ground is noise.  An absent plugin record
is not unreadable: Claude Code has no plugins installed, so the plugin
is missing.

Shown once per state.  `record-reminder` stores a fingerprint of the facts in
the personal layer's `reconciled.json` under `threat_model_companion`; the
same facts are not reported again until something changes.

Run as a module:

    python3 -m setup_preflight.threat_model_companion due --skill model-verify
    python3 -m setup_preflight.threat_model_companion record-reminder
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from .layers import config_layers, main_worktree, merged_stamp, own_stamp, stamp_dir, write_stamp

if TYPE_CHECKING:
    from .core import Finding

BLOCK = "threat_model_companion"
SECTION = "threat-model-companion"
CONFIG_FILE = "security-model.md"
DEFAULT_IMPLEMENTATION = "built-in"

#: Implementations of the security-model contract backed by a Claude Code
#: plugin: the plugin, its marketplace, and the name its rubric pin starts
#: with.  One without an entry (`built-in`, or one this version does not
#: know) needs no plugin, so there is nothing to remind about.
IMPLEMENTATIONS: dict[str, dict[str, str]] = {
    "alpha-omega": {
        "plugin": "threat-model@threat-model",
        "marketplace": "threat-model",
        "marketplace_source": "alpha-omega-security/threat-model",
        "plugin_name": "threat-model",
        "pin": "Alpha-Omega threat-model",
    },
}

#: The skills the reminder is for, by frontmatter `name:` and by the
#: `magpie-security-<name>` mirror name a pinned-snapshot install uses.
SKILLS = frozenset(
    name
    for base in ("model-prepare", "model-verify", "model-update", "issue-triage", "issue-invalidate")
    for name in (base, f"magpie-security-{base}")
)

#: Where a project's threat model is looked for, first match wins.
MODEL_PATHS = (
    Path("docs") / "security" / "threat-model.md",
    Path("docs") / "threat-model.md",
    Path("threat-model.md"),
)

_RUBRIC_ROW = re.compile(r"^\|\s*Rubric\s*\|(?P<value>.*)\|\s*$", re.MULTILINE)
_RUBRIC_PIN = re.compile(
    r"^\s*(?P<name>\S.*?)\s+(?P<version>[0-9A-Za-z][\w.+-]*)\s*@\s*(?P<commit>[0-9a-f]{7,40})\b"
)
_SECURITY_MODEL_BLOCK = re.compile(r"^security_model:[ \t]*\n(?P<body>(?:[ \t]+.*\n?)*)", re.MULTILINE)
_IMPLEMENTATION = re.compile(r"^[ \t]+implementation:[ \t]*(?P<value>[A-Za-z0-9_-]+)", re.MULTILINE)
_SHA = re.compile(r"^[0-9a-f]{40}$")


# --- reading what is configured -----------------------------------------------------


def implementation(root: Path) -> str:
    """The implementation `security-model.md` names, personal layer first; `built-in` when none does."""
    for layer in config_layers(root):
        try:
            text = (layer / CONFIG_FILE).read_text(encoding="utf-8")
        except OSError:
            continue
        block = _SECURITY_MODEL_BLOCK.search(text)
        value = _IMPLEMENTATION.search(block.group("body")) if block else None
        return value.group("value") if value else DEFAULT_IMPLEMENTATION
    return DEFAULT_IMPLEMENTATION


# --- reading what is installed ------------------------------------------------------


def claude_dir(env: Mapping[str, str] | None = None) -> Path:
    """Claude Code's configuration directory: `CLAUDE_CONFIG_DIR`, else `~/.claude`."""
    value = (os.environ if env is None else env).get("CLAUDE_CONFIG_DIR")
    return Path(value).expanduser() if value else Path.home() / ".claude"


def _json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def _same_dir(a: object, b: Path) -> bool:
    if not isinstance(a, str) or not a:
        return False
    try:
        return Path(a).resolve() == b.resolve()
    except OSError:
        return False


def installed(root: Path, config: Path, plugin: str) -> dict[str, str]:
    """The install that applies to `root`: `{"version", "commit", "scope"}`; `{}` when there is none.

    A project or local install for this checkout (or its main checkout)
    wins over a user install.  An absent record means no plugin is
    installed, so `{}`.  Raises `OSError` / `ValueError` when the record
    exists but cannot be read or parsed, which the caller turns into silence.
    """
    try:
        data = _json(config / "plugins" / "installed_plugins.json")
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("plugins"), dict):
        raise ValueError("installed_plugins.json has no plugins map")
    entries = data["plugins"].get(plugin) or []
    if not isinstance(entries, list):
        raise ValueError(f"{plugin} is not a list")
    projects = [root, main_worktree(root) or root]
    chosen: dict[str, object] | None = None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        scope = entry.get("scope")
        if scope in ("project", "local") and any(_same_dir(entry.get("projectPath"), p) for p in projects):
            chosen = entry
            break
        if scope == "user" and chosen is None:
            chosen = entry
    if chosen is None:
        return {}
    return {
        "version": str(chosen.get("version") or ""),
        "commit": str(chosen.get("gitCommitSha") or ""),
        "scope": str(chosen.get("scope") or ""),
    }


def _git_head(clone: Path) -> str | None:
    """The commit `clone`'s HEAD names, read from the files; `None` when it cannot be told."""
    git = clone / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if _SHA.match(head):
        return head
    if not head.startswith("ref: "):
        return None
    ref = head[5:].strip()
    try:
        value = (git / ref).read_text(encoding="utf-8").strip()
        return value if _SHA.match(value) else None
    except OSError:
        pass
    try:
        for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
            sha, _, name = line.partition(" ")
            if name.strip() == ref and _SHA.match(sha):
                return sha
    except OSError:
        return None
    return None


def marketplace(config: Path, name: str, plugin_name: str) -> dict[str, str] | None:
    """The local marketplace clone's `{"version", "commit"}`; `None` when it cannot be read."""
    try:
        known = _json(config / "plugins" / "known_marketplaces.json")
        entry = known.get(name) if isinstance(known, dict) else None
        location = entry.get("installLocation") if isinstance(entry, dict) else None
        if not isinstance(location, str) or not location:
            return None
        manifest = _json(Path(location) / ".claude-plugin" / "marketplace.json")
    except OSError, ValueError:
        return None
    version = None
    if isinstance(manifest, dict):
        for plugin in manifest.get("plugins") or []:
            if isinstance(plugin, dict) and plugin.get("name") == plugin_name and plugin.get("version"):
                version = str(plugin["version"])
        if version is None:
            meta = manifest.get("metadata")
            version = str(meta.get("version")) if isinstance(meta, dict) and meta.get("version") else None
        if version is None and manifest.get("version"):
            version = str(manifest["version"])
    return {"version": version or "", "commit": _git_head(Path(location)) or ""}


def recorded_rubric(root: Path) -> dict[str, str] | None:
    """The rubric the model's §1.1 header records: `{"path", "name", "version", "commit"}`; `None` without a pin."""
    for rel in MODEL_PATHS:
        try:
            text = (root / rel).read_text(encoding="utf-8")
        except OSError:
            continue
        row = _RUBRIC_ROW.search(text)
        if row is None:
            return None
        pin = _RUBRIC_PIN.search(row.group("value"))
        if pin is None:
            return None
        return {
            "path": rel.as_posix(),
            "name": pin.group("name"),
            "version": pin.group("version"),
            "commit": pin.group("commit"),
        }
    return None


# --- the finding ------------------------------------------------------------------------


def state(root: Path, config: Path) -> dict[str, object] | None:
    """The facts of a reminder, or `None` when there is nothing to say or it cannot be told."""
    name = implementation(root)
    impl = IMPLEMENTATIONS.get(name)
    if impl is None:
        return None
    try:
        have = installed(root, config, impl["plugin"])
    except OSError, ValueError:
        return None
    if not have:
        return {
            "case": "missing",
            "implementation": name,
            "plugin": impl["plugin"],
            "marketplace": impl["marketplace_source"],
            "install": [
                f"/plugin marketplace add {impl['marketplace_source']}",
                f"/plugin install {impl['plugin']}",
            ],
        }
    market = marketplace(config, impl["marketplace"], impl["plugin_name"])
    if market is not None:
        version_moved = bool(market["version"] and have["version"] and market["version"] != have["version"])
        commit_moved = bool(market["commit"] and have["commit"] and market["commit"] != have["commit"])
        if version_moved or commit_moved:
            return {
                "case": "stale",
                "implementation": name,
                "plugin": impl["plugin"],
                "installed": have,
                "marketplace": market,
            }
    pin = recorded_rubric(root)
    if pin is not None and pin["name"] == impl["pin"]:
        version_differs = bool(have["version"]) and pin["version"] != have["version"]
        commit_differs = bool(have["commit"]) and not have["commit"].startswith(pin["commit"])
        if version_differs or commit_differs:
            return {
                "case": "rubric-changed",
                "implementation": name,
                "plugin": impl["plugin"],
                "installed": have,
                "model": pin,
            }
    return None


def fingerprint(facts: Mapping[str, object]) -> str:
    return hashlib.sha256(json.dumps(facts, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def findings(
    root: Path,
    skill: str,
    harness: str | None,
    config: Path | None = None,
) -> list[Finding]:
    """The reminder for `skill`, at most one finding; empty off Claude Code or for other skills."""
    from .core import Finding

    if harness != "claude" or skill not in SKILLS:
        return []
    facts = state(root, config or claude_dir())
    if facts is None:
        return []
    block = merged_stamp(root).get(BLOCK)
    if isinstance(block, dict) and block.get("acknowledged") == fingerprint(facts):
        return []
    return [Finding("end-of-run", f"threat-model-{facts['case']}", SECTION, facts)]


def record_reminder(root: Path, config: Path | None = None) -> dict[str, object]:
    """Record that the current reminder was shown, so the same facts are not repeated."""
    facts = state(root, config or claude_dir())
    stamp = own_stamp(root)
    raw = stamp.get(BLOCK)
    block: dict[str, object] = dict(raw) if isinstance(raw, dict) else {}
    if facts is None:
        block.pop("acknowledged", None)
    else:
        block["acknowledged"] = fingerprint(facts)
    stamp[BLOCK] = block
    write_stamp(stamp_dir(root), stamp)
    return block


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="setup_preflight.threat_model_companion", description=__doc__.split("\n")[0]
    )
    parser.add_argument("action", choices=["due", "record-reminder"])
    parser.add_argument("--skill", default="model-verify")
    parser.add_argument("--project-root", default=".", type=Path)
    args = parser.parse_args(argv)
    root: Path = args.project_root
    if args.action == "due":
        facts = state(root, claude_dir())
        print(json.dumps({"due": facts if args.skill in SKILLS else None}, indent=2, sort_keys=True))
        return 0
    print(json.dumps({"recorded": record_reminder(root)}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
