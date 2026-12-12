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
"""Collect catalogue evidence from one local workflow-security-audit scan."""

import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from repo_health_config.hardening import HardeningConfig, Loaded, load
from repo_health_config.yamlish import Fence, loads, subtree, yaml_fences

from repo_hardening import load_catalogue, validate_document

RULES = {
    "injection": "template-injection",
    "excessive-permissions": "excessive-permissions",
    "unpinned-actions": "unpinned-uses",
    "fork-secrets": "dangerous-triggers",
}


def enabled_rules(project: Path, loaded: Loaded) -> set[str]:
    """Both opt-out layers need block headers. Only the first file, personal first, sets rule classes."""
    selected = loaded.personal or loaded.committed
    for source in (loaded.committed, loaded.personal):
        if not source:
            continue
        path = project / source
        fences = yaml_fences(path.read_text(encoding="utf-8"))
        for fence in fences:
            parent = subtree(fence, ("repo_health",))
            if parent and parent.body.partition(":")[2].lstrip().startswith("{"):
                raise ValueError(f"{path}: put repo_health: on its own line and indent the settings below it")
        if source == selected:
            return rule_classes(path, fences)
    return set(RULES)


def rule_classes(path: Path, fences: list[Fence]) -> set[str]:
    for fence in fences:
        part = subtree(fence, ("repo_health", "workflow_security_audit"))
        if part is None:
            continue
        block = loads(part.body, part.first_line)["workflow_security_audit"]
        if block is None or (isinstance(block, dict) and "enabled_rules" not in block):
            break
        rules = block.get("enabled_rules") if isinstance(block, dict) else None
        if not isinstance(rules, list) or not all(isinstance(r, str) and r in RULES for r in rules):
            raise ValueError(f"{path}: workflow_security_audit.enabled_rules must list known rule classes")
        return set(rules)
    return set(RULES)


def opt_outs(ids: set[str], config: HardeningConfig, today: date) -> dict[str, bool]:
    """Active opt-outs by measure, with the personal flag from the layer that opted out."""
    categories = {c.category: c.personal for c in config.opt_out_categories}
    result = {}
    for ident in ids:
        entry = config.opt_out.get(ident)
        category = ident.rsplit("-", 1)[0]
        if entry and not entry.expired(today):
            result[ident] = entry.personal and categories.get(category, True)
        elif category in categories:
            result[ident] = categories[category]
    return result


def diagnostic(raw: dict[str, Any], checkout: Path) -> dict[str, Any]:
    """Keep the primary location. Source fragments, comments and fixes stay out of the report."""
    audit = raw["ident"]
    severity = raw["determinations"]["severity"]
    if (
        not isinstance(audit, str)
        or not audit.strip()
        or not isinstance(severity, str)
        or not severity.strip()
    ):
        raise ValueError("missing audit or severity")
    primary = next(loc for loc in raw["locations"] if loc["symbolic"]["kind"] == "Primary")
    symbolic = primary["symbolic"]
    path = Path(symbolic["key"]["Local"]["verbatim_path"]).relative_to(checkout)
    row = primary["concrete"]["location"]["start_point"]["row"]
    if ".." in path.parts or not path.parts or type(row) is not int or row < 0:
        raise ValueError("invalid location")
    finding: dict[str, Any] = {"audit": audit, "severity": severity, "path": str(path), "line": row + 1}
    if audit == "dangerous-triggers":
        # The annotation names the event even for quoted keys and array triggers.
        trigger = symbolic["annotation"].split()[0]
        if trigger not in ("pull_request_target", "workflow_run"):
            raise ValueError("unrecognised trigger")
        finding["trigger"] = trigger
    return finding


def scan(checkout: Path, config: Path | None, errors: list[str]) -> list[dict[str, Any]]:
    """Keep usable findings even if collection or a later diagnostic fails."""
    options = ["--config", str(config)] if config else ["--no-config"]
    command = [
        "zizmor",
        "--offline",
        "--quiet",
        "--no-progress",
        "--no-ignores",
        "--persona",
        "pedantic",
        "--format",
        "json",
        *options,
        "--collect",
        "all",
        "--",
        str(checkout),
    ]
    label = "zizmor" if config else "zizmor trigger pass"
    try:
        # Do not inherit tokens, config overrides or a log filter that hides collection warnings.
        result = subprocess.run(
            command,
            env={"PATH": os.environ.get("PATH", os.defpath)},
            capture_output=True,
            timeout=300,
            check=False,
        )
        stdout, raw_stderr, code = result.stdout, result.stderr, result.returncode
    except subprocess.TimeoutExpired as exc:
        errors.append(f"{label}: timed out")
        stdout, raw_stderr, code = exc.output or b"", exc.stderr or b"", None
    if raw_stderr.strip():
        stderr = raw_stderr.decode(errors="replace").strip()
        print(stderr, file=sys.stderr)
        # The anchor advisory does not signal a skipped input. Keep unfamiliar warnings fail-closed.
        if any(
            not line.strip().startswith("WARN zizmor: one or more inputs contains YAML anchors;")
            for line in stderr.splitlines()
            if line.strip()
        ):
            errors.append(f"{label}: see stderr for possible incomplete collection")
    if code not in (0, 11, 12, 13, 14):
        if code is not None:
            errors.append(f"{label}: exit {code}")
        if not stdout.strip():
            return []
    try:
        rows = json.loads(stdout)
    except ValueError:
        rows = None
    if not isinstance(rows, list) or (not rows and code in (11, 12, 13, 14)):
        errors.append(f"{label}: invalid or inconsistent JSON output")
        return []
    if rows and code == 0:
        errors.append(f"{label}: exit 0 with findings")
    findings = []
    for index, row in enumerate(rows):
        try:
            finding = diagnostic(row, checkout)
        except KeyError, TypeError, ValueError, StopIteration, AttributeError, IndexError:
            errors.append(f"{label}: invalid diagnostic at index {index}")
            continue
        if config or finding.get("trigger") == "pull_request_target":
            findings.append(finding)
    return findings


def check_inputs(checkout: Path) -> None:
    """zizmor can follow individual YAML file symlinks in a local checkout."""
    if not checkout.is_dir():
        raise ValueError(f"not a checkout directory: {checkout}")

    def unreadable(error: OSError) -> None:
        raise error

    definitions = {"action", "dependabot", ".pre-commit-config", ".pre-commit-hooks"}
    for directory, _, files in checkout.walk(on_error=unreadable):
        workflows = directory.parts[-2:] == (".github", "workflows")
        for name in files:
            stem, ext = os.path.splitext(name.lower())
            if ext in (".yaml", ".yml") and (workflows or stem in definitions):
                path = directory / name
                if not path.is_file(follow_symlinks=False):
                    raise ValueError(f"refusing non-regular YAML input: {path}")


def audit(checkout: Path, project: Path, requested: set[str], scratch: Path | None) -> dict[str, Any]:
    if not project.is_dir():
        raise ValueError(f"not a project directory: {project}")
    catalogue = load_catalogue()
    problems = validate_document(catalogue)
    loaded = load(project)
    errors = [str(problem) for problem in problems] + loaded.errors
    if errors:
        return {"ok": False, "errors": errors, "warnings": loaded.warnings}
    requested = requested & enabled_rules(project, loaded)
    mapped = {
        m["id"]: m["zizmor_audits"]
        for m in catalogue["measure"]
        if m["applies_to"] == "all" and m["zizmor_audits"]
    }
    opted = opt_outs(set(mapped), loaded.config, datetime.now(UTC).date())
    active = {rule for ident, rules in mapped.items() if ident not in opted for rule in rules}
    disabled = {rule for ident in opted for rule in mapped[ident]} - active
    disabled.update(RULES[key] for key in RULES.keys() - requested)
    trigger_pass = False
    findings: list[dict[str, Any]] = []
    try:
        check_inputs(checkout)
        with TemporaryDirectory(dir=scratch) as tmp:
            config = Path(tmp) / "zizmor.yml"
            config.write_text(
                json.dumps({"rules": {r: {"disable": True} for r in sorted(disabled)}}), encoding="utf-8"
            )
            findings.extend(scan(checkout, config, errors))
            if "dangerous-triggers" in disabled:
                findings.extend(scan(checkout, None, errors))
                trigger_pass = True
    except (OSError, ValueError) as exc:
        errors.append(str(exc))

    for finding in findings:
        finding["measure_ids"] = [key for key, rules in mapped.items() if finding["audit"] in rules]
    return {
        "ok": not errors,
        "source": "zizmor",
        "checkout": str(checkout),
        "disabled": sorted(disabled),
        "trigger_pass": trigger_pass,
        "opted_out": {ident: {"personal": flag} for ident, flag in sorted(opted.items())},
        "findings": findings,
        "warnings": loaded.warnings,
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="one local repository to scan offline")
    parser.add_argument("--project-root", type=Path, default=Path(), help="Magpie config root (default: cwd)")
    parser.add_argument("--scratch", type=Path, help="parent of the temporary config directory")
    parser.add_argument(
        "--enabled-rules", nargs="*", choices=RULES, default=list(RULES), help="narrow the configured classes"
    )
    args = parser.parse_args(argv)
    try:
        result = audit(
            args.checkout.resolve(), args.project_root.resolve(), set(args.enabled_rules), args.scratch
        )
    except (OSError, ValueError) as exc:
        result = {"ok": False, "errors": [str(exc)]}
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
