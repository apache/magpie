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

"""Draft Terraform or OpenTofu changes for the cloud gaps of a hardening summary.

``repo-hardening-apply-cloud`` reads the ``--out`` summary of a hardening audit
and, for every GAP measure in the H-CL category, writes the draft recipes for
the chosen provider under ``--drafts-dir``.  Each recipe lives in
``plugins/magpie-repo-health/skills/hardening-apply/recipes/cloud/<provider>.md``
and names its layer (access or workload), target path, format and notes.

Access layer drafts come first in the apply order; an administrator applies
them through single sign-on before the workflow change that relies on them.
Workload layer drafts follow, applied by the reviewed plan-and-apply workflow.
The tool writes drafts only: it starts no process, makes no network call and
never runs ``plan`` or ``apply``.  Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from repo_hardening.apply_settings import InputError, load_summary

SCHEMA = 1
PLAN_KIND = "repo-hardening-cloud-drafts"
PROVIDERS = ("aws", "gcp", "azure")
TOOLS = ("terraform", "opentofu")
LAYERS = ("access", "workload")
FORMATS = ("hcl", "yaml")
MEASURE_IDS = tuple(f"H-CL-{number:02d}" for number in range(1, 13))

EXIT_OK = 0
EXIT_INPUT = 2

_RECIPES_RELATIVE = Path("plugins/magpie-repo-health/skills/hardening-apply/recipes/cloud")


def _default_recipes_dir() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / _RECIPES_RELATIVE
        if (candidate / "aws.md").is_file():
            return candidate
    return Path(__file__).resolve().parents[4] / _RECIPES_RELATIVE


RECIPES_DIR = _default_recipes_dir()

_LICENSE = (
    "# Licensed to the Apache Software Foundation (ASF) under one\n"
    "# or more contributor license agreements.  See the NOTICE file\n"
    "# distributed with this work for additional information\n"
    "# regarding copyright ownership.  The ASF licenses this file\n"
    "# to you under the Apache License, Version 2.0 (the\n"
    '# "License"); you may not use this file except in compliance\n'
    "# with the License.  You may obtain a copy of the License at\n"
    "#\n"
    "#   http://www.apache.org/licenses/LICENSE-2.0\n"
    "#\n"
    "# Unless required by applicable law or agreed to in writing,\n"
    "# software distributed under the License is distributed on an\n"
    '# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY\n'
    "# KIND, either express or implied.  See the License for the\n"
    "# specific language governing permissions and limitations\n"
    "# under the License."
)

_SECTION = re.compile(r"^##\s+(H-CL-\d{2})\b(?:\s*[:\-]\s*|\s+)?(.*)$")
_META = re.compile(r"^(Layer|Target|Format):\s*(\S+)\s*$")
_SAFE_PATH = re.compile(r"^[A-Za-z0-9._/-]+$")

_LAYER_INSTRUCTION = {
    "access": (
        "An administrator applies the access layer from their own machine through single sign-on, "
        "after review and before the workflow change that relies on it."
    ),
    "workload": (
        "The reviewed plan-and-apply workflow applies the workload layer after approval in the apply "
        "environment."
    ),
}


@dataclass(frozen=True)
class Recipe:
    """One draft recipe parsed from a provider recipe file."""

    measure: str
    provider: str
    layer: str
    target: str
    format: str
    title: str
    notes: str
    code: str
    source: str


@dataclass(frozen=True)
class Draft:
    """One ordered draft ready to write under the drafts directory."""

    order: int
    measure: str
    provider: str
    layer: str
    target: str
    format: str
    title: str
    notes: str
    content: str
    source: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "order": self.order,
            "measure": self.measure,
            "provider": self.provider,
            "layer": self.layer,
            "target": self.target,
            "format": self.format,
            "title": self.title,
            "notes": self.notes,
            "source": self.source,
            "sha256": hashlib.sha256(self.content.encode("utf-8")).hexdigest(),
        }


@dataclass(frozen=True)
class CloudPlan:
    """The drafts and apply order for one summary and provider."""

    provider: str
    tool: str
    drafts: tuple[Draft, ...]
    apply_order: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": True,
            "schema": SCHEMA,
            "kind": PLAN_KIND,
            "provider": self.provider,
            "tool": self.tool,
            "drafts": [draft.to_dict() for draft in self.drafts],
            "apply_order": list(self.apply_order),
        }


def _checked_path(value: str, what: str) -> str:
    cleaned = value.strip()
    if (
        not cleaned
        or cleaned.startswith("/")
        or cleaned.endswith("/")
        or not _SAFE_PATH.fullmatch(cleaned)
        or ".." in cleaned.split("/")
    ):
        raise InputError(f"{what} {value!r}: use a relative path with letters, digits, '.', '_', '-' and '/'")
    return cleaned


def _recipe_error(source: Path, message: str) -> InputError:
    return InputError(f"{source}: {message}")


def _parse_section(source: Path, measure: str, title: str, lines: list[str]) -> Recipe:
    meta: dict[str, str] = {}
    notes: list[str] = []
    code: list[str] = []
    in_fence = False
    fence_format = ""
    for line in lines:
        if line.startswith("```"):
            if in_fence:
                in_fence = False
            else:
                in_fence = True
                fence_format = line[3:].strip().lower()
            continue
        if in_fence:
            code.append(line)
            continue
        match = _META.match(line)
        if match:
            meta[match.group(1).lower()] = match.group(2)
        else:
            notes.append(line)
    if measure not in MEASURE_IDS:
        raise _recipe_error(source, f"{measure} is not an H-CL measure")
    layer = meta.get("layer", "")
    if layer not in LAYERS:
        raise _recipe_error(source, f"{measure} {title}: layer must be access or workload, got {layer!r}")
    target = meta.get("target", "")
    if (
        not target
        or target.startswith("/")
        or "\\" in target
        or ".." in target.split("/")
        or not _SAFE_PATH.fullmatch(target)
    ):
        raise _recipe_error(source, f"{measure} {title}: target {target!r} is not a safe relative path")
    fmt = meta.get("format", "")
    if fmt not in FORMATS:
        raise _recipe_error(source, f"{measure} {title}: format must be hcl or yaml, got {fmt!r}")
    if fence_format and fence_format != fmt:
        raise _recipe_error(
            source, f"{measure} {title}: fence language {fence_format!r} differs from format {fmt!r}"
        )
    code_text = "\n".join(code).strip("\n")
    if not code_text.strip():
        raise _recipe_error(source, f"{measure} {title}: no code block")
    notes_text = "\n".join(line.strip() for line in notes if line.strip())
    if not notes_text:
        raise _recipe_error(source, f"{measure} {title}: no draft notes")
    return Recipe(
        measure=measure,
        provider=source.stem,
        layer=layer,
        target=target,
        format=fmt,
        title=title.strip() or measure,
        notes=notes_text,
        code=code_text,
        source=source.relative_to(RECIPES_DIR).as_posix()
        if source.is_relative_to(RECIPES_DIR)
        else source.name,
    )


def load_recipes(provider: str, recipes_dir: Path | None = None) -> dict[str, tuple[Recipe, ...]]:
    """Parse one provider's recipe file into recipes keyed by measure, in file order."""
    if provider not in PROVIDERS:
        raise InputError(f"provider {provider!r} is not aws, gcp or azure")
    directory = RECIPES_DIR if recipes_dir is None else recipes_dir
    source = directory / f"{provider}.md"
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        raise InputError(f"{source}: cannot read the {provider} recipes: {exc}") from exc
    by_measure: dict[str, list[Recipe]] = {}
    current_measure: str | None = None
    current_title = ""
    current_lines: list[str] = []
    seen_targets: set[str] = set()

    def flush() -> None:
        if current_measure is None:
            return
        recipe = _parse_section(source, current_measure, current_title, current_lines)
        if recipe.target in seen_targets:
            raise _recipe_error(source, f"duplicate target {recipe.target}")
        seen_targets.add(recipe.target)
        by_measure.setdefault(recipe.measure, []).append(recipe)

    for line in text.splitlines():
        match = _SECTION.match(line)
        if match:
            flush()
            current_measure = match.group(1)
            current_title = match.group(2).strip()
            current_lines = []
        elif current_measure is not None:
            current_lines.append(line)
    flush()
    if not by_measure:
        raise _recipe_error(source, "no H-CL recipes found")
    return {measure: tuple(recipes) for measure, recipes in by_measure.items()}


def _draft_content(recipe: Recipe) -> str:
    if recipe.code.lstrip().startswith("# Licensed"):
        return recipe.code if recipe.code.endswith("\n") else recipe.code + "\n"
    return f"{_LICENSE}\n\n{recipe.code}\n"


def _rewrite_target(target: str, access_path: str, workload_path: str) -> str:
    for prefix, replacement in (("cloud/access", access_path), ("cloud/workload", workload_path)):
        if target == prefix:
            return replacement
        if target.startswith(prefix + "/"):
            return replacement + target[len(prefix) :]
    return target


def _summary_rows(summary: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = summary.get("results") if isinstance(summary, Mapping) else None
    if not isinstance(rows, list):
        raise InputError("summary has no results list")
    checked: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("id"), str)
            or not isinstance(row.get("status"), str)
        ):
            raise InputError(f"summary results[{index}] has no id or status")
        checked.append(row)
    return checked


def _apply_order(drafts: tuple[Draft, ...]) -> tuple[dict[str, Any], ...]:
    groups: list[dict[str, Any]] = []
    for layer in LAYERS:
        layer_drafts = [draft for draft in drafts if draft.layer == layer]
        if not layer_drafts:
            continue
        groups.append(
            {
                "step": len(groups) + 1,
                "layer": layer,
                "instruction": _LAYER_INSTRUCTION[layer],
                "drafts": [draft.order for draft in layer_drafts],
                "targets": [draft.target for draft in layer_drafts],
                "measures": list(dict.fromkeys(draft.measure for draft in layer_drafts)),
            }
        )
    return tuple(groups)


def plan_cloud_drafts(
    summary: Mapping[str, Any],
    provider: str,
    *,
    tool: str = "opentofu",
    access_path: str = "cloud/access",
    workload_path: str = "cloud/workload",
    measures: Iterable[str] | None = None,
    recipes_dir: Path | None = None,
) -> CloudPlan:
    """Draft the provider's recipes for every H-CL GAP of the summary, in apply order."""
    if provider not in PROVIDERS:
        raise InputError(f"provider {provider!r} is not aws, gcp or azure")
    if tool not in TOOLS:
        raise InputError(f"tool {tool!r} is not terraform or opentofu")
    clean_access = _checked_path(access_path, "access path")
    clean_workload = _checked_path(workload_path, "workload path")
    recipes = load_recipes(provider, recipes_dir)
    wanted = set(measures) if measures is not None else None
    rows = _summary_rows(summary)
    row_order: dict[str, int] = {}
    selected: list[tuple[Recipe, int]] = []
    for index, row in enumerate(rows):
        measure = row["id"]
        if wanted is not None and measure not in wanted:
            continue
        if not measure.startswith("H-CL-") or row["status"] != "GAP":
            continue
        if measure not in recipes:
            raise InputError(f"no {provider} recipe covers {measure}")
        row_order.setdefault(measure, index)
        for recipe_index, recipe in enumerate(recipes[measure]):
            selected.append((recipe, recipe_index))
    selected.sort(key=lambda item: (LAYERS.index(item[0].layer), row_order[item[0].measure], item[1]))
    drafts: list[Draft] = []
    for order, (recipe, _index) in enumerate(selected, 1):
        drafts.append(
            Draft(
                order=order,
                measure=recipe.measure,
                provider=recipe.provider,
                layer=recipe.layer,
                target=_rewrite_target(recipe.target, clean_access, clean_workload),
                format=recipe.format,
                title=recipe.title,
                notes=recipe.notes,
                content=_draft_content(recipe),
                source=recipe.source,
            )
        )
    ordered = tuple(drafts)
    return CloudPlan(provider=provider, tool=tool, drafts=ordered, apply_order=_apply_order(ordered))


def _pr_body(plan: CloudPlan) -> str:
    lines = [
        "## Summary",
        "",
        (
            f"Cloud configuration drafts for the `{plan.provider}` gaps of the repository-hardening audit, "
            f"written for `{plan.tool}`."
        ),
        "",
        (
            "Magpie did not run plan or apply. An administrator applies the access layer through single sign-on "
            "before the workflow change that relies on it, and the reviewed plan-and-apply workflow applies the "
            "workload layer after approval."
        ),
        "",
        "## Drafts in apply order",
        "",
    ]
    if not plan.drafts:
        lines.append("No H-CL GAP measures were selected, so no drafts were produced.")
        lines.append("")
    for draft in plan.drafts:
        lines.append(f"{draft.order}. `{draft.target}` ({draft.layer} layer, {draft.measure}): {draft.title}")
        for note in draft.notes.splitlines():
            lines.append(f"   {note}")
    lines.extend(["", "## Apply order", ""])
    for group in plan.apply_order:
        lines.append(f"{group['step']}. **{group['layer']} layer**: {group['instruction']}")
        lines.append(f"   Targets: {', '.join(f'`{target}`' for target in group['targets'])}.")
    lines.extend(
        [
            "",
            "## Lock files",
            "",
            (
                f"After reviewing the drafts, generate and commit the lock file for each layer with `{plan.tool}` "
                "for the CI and maintainer platforms."
            ),
            "",
        ]
    )
    return "\n".join(lines)


def _commit_message(plan: CloudPlan) -> str:
    lines = [
        f"feat(repo-health): draft {plan.provider} cloud hardening changes",
        "",
        f"Write {len(plan.drafts)} {plan.tool} draft(s) for the H-CL GAP measures:",
    ]
    for draft in plan.drafts:
        lines.append(f"- {draft.measure} ({draft.layer} layer): {draft.target}")
    lines.extend(
        [
            "",
            (
                "Magpie did not run plan or apply. Apply the access layer first, then the workload layer through "
                "the reviewed plan-and-apply workflow."
            ),
            "",
        ]
    )
    return "\n".join(lines)


def write_cloud_drafts(plan: CloudPlan, drafts_dir: Path) -> list[str]:
    """Write the plan's draft files and review notes under ``drafts_dir``."""
    root = Path(drafts_dir)
    root.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for draft in plan.drafts:
        target = root / draft.target
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(draft.content, encoding="utf-8")
        written.append(draft.target)
    extras = {
        "paths.txt": "".join(f"{draft.target}\n" for draft in plan.drafts),
        "commit-message.txt": _commit_message(plan),
        "pr-body.md": _pr_body(plan),
    }
    for name, text in extras.items():
        (root / name).write_text(text, encoding="utf-8")
    written.extend(extras)
    return written


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-hardening-apply-cloud",
        description="Draft Terraform or OpenTofu changes for the H-CL gaps of a hardening summary.",
    )
    parser.add_argument("command", choices=("plan",), help="plan drafts for the GAP measures")
    parser.add_argument(
        "--summary", type=Path, required=True, help="repo-hardening-report --out summary JSON"
    )
    parser.add_argument("--provider", choices=PROVIDERS, required=True, help="cloud provider to draft for")
    parser.add_argument(
        "--tool", choices=TOOLS, default="opentofu", help="Terraform or OpenTofu (default: opentofu)"
    )
    parser.add_argument(
        "--drafts-dir", type=Path, required=True, help="write draft files and review notes here"
    )
    parser.add_argument("--out", type=Path, help="write the plan JSON here")
    parser.add_argument(
        "--access-path", default="cloud/access", help="access layer path in the infrastructure repo"
    )
    parser.add_argument(
        "--workload-path", default="cloud/workload", help="workload layer path in the infrastructure repo"
    )
    parser.add_argument("--measure", action="append", help="restrict to this measure ID (repeatable)")
    return parser


def run(argv: list[str] | None = None) -> tuple[dict[str, Any], int]:
    args = _parser().parse_args(argv)
    try:
        summary = load_summary(args.summary)
        plan = plan_cloud_drafts(
            summary,
            args.provider,
            tool=args.tool,
            access_path=args.access_path,
            workload_path=args.workload_path,
            measures=args.measure,
        )
        if not plan.drafts:
            raise InputError("no H-CL GAP measures in the summary match the selection")
        written = write_cloud_drafts(plan, args.drafts_dir)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(plan.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except InputError as exc:
        return {"ok": False, "error": str(exc)}, EXIT_INPUT
    payload = plan.to_dict()
    payload.update(
        {
            "drafts_dir": str(args.drafts_dir),
            "out": str(args.out) if args.out else None,
            "written": written,
            "count": len(plan.drafts),
        }
    )
    return payload, EXIT_OK


def main(argv: list[str] | None = None) -> int:
    payload, code = run(argv)
    sys.stdout.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
