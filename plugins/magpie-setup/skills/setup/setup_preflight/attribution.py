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

"""Claude Code's commit attribution, set to the project's convention.

Claude Code writes the trailer it asks the model to add to a commit from
its own `attribution.commit` setting.  Magpie's convention lives in
`commit-attribution.toml` (`docs/setup/commit-attribution.md`), so the
`setup-upgrade` skill keeps the two in step by writing that one key into
the worktree's gitignored `.claude/settings.local.json`.

Where Claude Code's built-in `sec-default` mod is seated, it answers the
`attribution.text` event ahead of every installed plugin, so the
`magpie-utilities` hook on that event never runs and Claude Code prints a
"hook was skipped" line.  `merge --hook-off` then also turns the hook off
through the plugin's `attribution_hook` option
(`pluginConfigs["magpie-utilities@apache-magpie"].options`).  Without that
mod the hook stays: it answers with the same trailer.

The value is one of a fixed set of trailers, never text read from a file:
the setting reaches the model as an instruction, so a `custom` template is
reported (`status: custom`) and left to the user to set themselves.

    python3 -m setup_preflight.attribution check --project-root <worktree> [--settings <file>|-]
    python3 -m setup_preflight.attribution merge --project-root <worktree> --out <file> [--hook-off] [--settings <file>|-]

`check` prints the resolved convention, the wanted value and whether the
settings file already holds it.  `--settings` passes the file's content
when the caller had to read it outside the sandbox (`-` for stdin).
`merge` writes the settings file with `attribution.commit` set, every
other key kept, to `--out` and prints its SHA-256, for the plan's
checksummed copy.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from . import layers

ATTRIBUTION_FILE = "commit-attribution.toml"
DEFAULT = "generated-by"
CONTRIBUTOR_CHOICE = "contributor-choice"
AGENT = "Claude Code"

#: The trailer Claude Code is told to add, per convention; `""` adds none.
TRAILERS: dict[str, str] = {
    "generated-by": f"Generated-by: {AGENT}",
    "assisted-by": f"Assisted-by: {AGENT}",
    "co-authored-by": f"Co-authored-by: {AGENT} <noreply@anthropic.com>",
    "none": "",
}
CONVENTIONS = {*TRAILERS, "custom"}

SETTINGS_FILE = Path(".claude") / "settings.local.json"
PLUGIN = "magpie-utilities@apache-magpie"
HOOK_OPTION = "attribution_hook"


def _convention_in(path: Path) -> str | None:
    """`convention` of one file; `None` when absent; `ValueError` when unreadable."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"{path}: {exc}") from exc
    import tomllib

    try:
        value = tomllib.loads(text).get("convention")
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{path}: convention must be a string")
    return value.strip().lower()


def resolve(root: Path) -> str:
    """The convention in force for `root`, as `docs/setup/commit-attribution.md` resolves it.

    The project's choice wins unless it is `contributor-choice`; then the
    first personal layer holding the file decides.  Anything unreadable or
    unknown fails closed to `generated-by`.
    """
    try:
        project = _convention_in(root / layers.OVERRIDES_DIR / ATTRIBUTION_FILE)
        if project is not None and project != CONTRIBUTOR_CHOICE:
            return project if project in CONVENTIONS else DEFAULT
        personal = None
        for layer in layers.personal_layers(root):
            personal = _convention_in(layer / ATTRIBUTION_FILE)
            if personal is not None:
                break
    except ValueError:
        return DEFAULT
    return personal if personal in CONVENTIONS else DEFAULT


def _load(root: Path, supplied: str | None) -> dict | None:
    """The settings file as a dict; `None` when it does not exist."""
    if supplied is None:
        try:
            supplied = (root / SETTINGS_FILE).read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
    data = json.loads(supplied) if supplied.strip() else {}
    if not isinstance(data, dict):
        raise ValueError(f"{SETTINGS_FILE} is not a JSON object")
    return data


def _hook_option(data: dict) -> object:
    """The plugin's `attribution_hook` value; `None` when unset (the hook is on)."""
    configs = data.get("pluginConfigs")
    entry = configs.get(PLUGIN) if isinstance(configs, dict) else None
    options = entry.get("options") if isinstance(entry, dict) else None
    return options.get(HOOK_OPTION) if isinstance(options, dict) else None


def check(root: Path, supplied: str | None = None) -> dict:
    """What the settings file holds against what the convention wants."""
    convention = resolve(root)
    answer: dict = {"convention": convention, "settings": str(root / SETTINGS_FILE)}
    if convention == "custom":
        return {**answer, "status": "custom", "wanted": None}
    wanted = TRAILERS[convention]
    answer["wanted"] = wanted
    try:
        data = _load(root, supplied)
    except PermissionError:
        return {**answer, "status": "unreadable"}
    block = (data or {}).get("attribution")
    current = block.get("commit") if isinstance(block, dict) else None
    answer["current"] = current
    answer["hook_option"] = _hook_option(data or {})
    if data is None or current is None:
        answer["status"] = "missing"
    elif current == wanted:
        answer["status"] = "in-sync"
    else:
        answer["status"] = "differs"
    return answer


def merge(root: Path, out: Path, supplied: str | None = None, *, hook_off: bool = False) -> dict:
    """Write the settings with `attribution.commit` set to `out`; return its checksum.

    `hook_off` also sets the plugin's `attribution_hook` option to false.
    """
    convention = resolve(root)
    if convention == "custom":
        raise ValueError("a custom convention is the user's to set; nothing merged")
    data = _load(root, supplied) or {}
    block = data.get("attribution")
    block = dict(block) if isinstance(block, dict) else {}
    block["commit"] = TRAILERS[convention]
    data["attribution"] = block
    if hook_off:
        configs = data.get("pluginConfigs")
        configs = dict(configs) if isinstance(configs, dict) else {}
        entry = configs.get(PLUGIN)
        entry = dict(entry) if isinstance(entry, dict) else {}
        options = entry.get("options")
        options = dict(options) if isinstance(options, dict) else {}
        options[HOOK_OPTION] = False
        entry["options"] = options
        configs[PLUGIN] = entry
        data["pluginConfigs"] = configs
    text = json.dumps(data, indent=2) + "\n"
    out.write_text(text, encoding="utf-8")
    return {
        "convention": convention,
        "out": str(out),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "target": str(root / SETTINGS_FILE),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="setup_preflight.attribution", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "merge"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--project-root", type=Path, default=Path.cwd())
        cmd.add_argument(
            "--settings",
            help="the settings file's content, read by the caller ('-' for stdin)",
        )
        if name == "merge":
            cmd.add_argument("--out", type=Path, required=True)
            cmd.add_argument(
                "--hook-off",
                action="store_true",
                help="also turn off the magpie-utilities attribution.text hook",
            )
    args = parser.parse_args(argv)
    supplied = None
    if args.settings == "-":
        supplied = sys.stdin.read()
    elif args.settings is not None:
        supplied = Path(args.settings).read_text(encoding="utf-8")
    try:
        if args.command == "check":
            answer = check(args.project_root, supplied)
        else:
            answer = merge(args.project_root, args.out, supplied, hook_off=args.hook_off)
    except (ValueError, OSError) as exc:
        print(f"attribution: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(answer, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
