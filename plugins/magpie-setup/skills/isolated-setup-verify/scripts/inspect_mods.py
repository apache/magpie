# SPDX-License-Identifier: Apache-2.0
#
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
"""Read-only static auditor for Claude Code mods (family:setup)."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

# Strip ANSI CSI/OSC escape sequences and Unicode BiDi overrides (CWE-150).
_ANSI_ESCAPE_RE = re.compile(r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
_BIDI_CONTROL_RE = re.compile(r"[\u202a-\u202e\u2066-\u2069\u200e\u200f\u061c]")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_RELATIVE_IMPORT_RE = re.compile(
    r"""(?:import\s+[^'"]*?\s+from\s+|import\s*\(\s*|require\s*\(\s*)(['"])(\.[^'"]+)\1"""
)
_BANNED_MODULE_IMPORT_RE = re.compile(
    r"""(?:import\s+[^'"]*?\s+from\s+|import\s*\(\s*|require\s*\(\s*)(['"])(?:node:)?(child_process|http|https|net)\1"""
)

_PROCESS_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("$.process", re.compile(r"\$\.process\.[A-Za-z_]\w*")),
    ("Bun.spawn", re.compile(r"\bBun\.spawn(?:Sync)?\b")),
    ("Deno.Command", re.compile(r"\bDeno\.Command\b")),
    ("process.dlopen", re.compile(r"\bprocess\.dlopen\b")),
)

_NETWORK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("$.http", re.compile(r"\$\.http\.[A-Za-z_]\w*")),
    ("http.fetch", re.compile(r"\bhttp\.fetch\b")),
    ("fetch()", re.compile(r"(?:(?<![.\w$])|\b(?:globalThis|window|self)\.)fetch\s*\(")),
    ("XMLHttpRequest", re.compile(r"\bXMLHttpRequest\b")),
    ("WebSocket", re.compile(r"\bWebSocket\b")),
)

_TEST_FILE_RE = re.compile(r"\.test\.(?:ts|tsx|js|jsx|mts|mjs)$")
_MODULE_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mts", ".mjs")
_SKIP_WALK_DIRS = {".git", "node_modules", "__pycache__", ".venv", "dist", "build"}


@dataclass(frozen=True)
class ModFinding:
    """Single static-audit finding in a mod file."""

    file: str
    line: int
    category: str
    pattern: str
    snippet: str
    severity: str  # "flagged" | "info"


@dataclass(frozen=True)
class ModDoctorReport:
    """Aggregated read-only audit report."""

    verdict: str  # "clean" | "flagged"
    scanned_files: int
    findings: list[ModFinding]
    warnings: list[str]


def sanitize_text(value: str, max_len: int = 160) -> str:
    """Remove terminal escape sequences, BiDi overrides, and control chars."""
    cleaned = _ANSI_ESCAPE_RE.sub("", value)
    cleaned = _BIDI_CONTROL_RE.sub("", cleaned)
    cleaned = _CONTROL_CHAR_RE.sub("", cleaned)
    cleaned = cleaned.replace("\r", " ").replace("\n", " ").strip()
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3] + "..."
    return cleaned


def _consume_template_literal(source: str, i: int, out: list[str]) -> int:
    """Blank template literal text while preserving `${...}` expressions as code."""
    n = len(source)
    out.append(" ")
    i += 1
    while i < n:
        c = source[i]
        if c == "\\":
            out.append(" ")
            if i + 1 < n:
                out.append("\n" if source[i + 1] == "\n" else " ")
                i += 2
            else:
                i += 1
            continue
        if c == "`":
            out.append(" ")
            return i + 1
        if c == "$" and i + 1 < n and source[i + 1] == "{":
            out.append("  ")
            i += 2
            i = _strip_segment(source, i, out, stop_on_brace=True)
            continue
        out.append("\n" if c == "\n" else " ")
        i += 1
    return i


def _strip_segment(source: str, i: int, out: list[str], *, stop_on_brace: bool = False) -> int:
    """Strip comments and string literals from source[i:], optionally stopping at matching `}`."""
    n = len(source)
    brace_depth = 0
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""

        if stop_on_brace:
            if ch == "{":
                brace_depth += 1
            elif ch == "}":
                if brace_depth == 0:
                    out.append(" ")
                    return i + 1
                brace_depth -= 1

        # Single-line comment
        if ch == "/" and nxt == "/":
            out.append("  ")
            i += 2
            while i < n and source[i] != "\n":
                out.append(" ")
                i += 1
            continue

        # Block comment
        if ch == "/" and nxt == "*":
            out.append("  ")
            i += 2
            while i < n:
                if source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                    out.append("  ")
                    i += 2
                    break
                out.append("\n" if source[i] == "\n" else " ")
                i += 1
            continue

        # Single or double quoted string literal
        if ch in ("'", '"'):
            quote = ch
            out.append(" ")
            i += 1
            while i < n:
                c = source[i]
                if c == "\\":
                    out.append(" ")
                    if i + 1 < n:
                        out.append("\n" if source[i + 1] == "\n" else " ")
                        i += 2
                    else:
                        i += 1
                    continue
                if c == quote:
                    out.append(" ")
                    i += 1
                    break
                out.append("\n" if c == "\n" else " ")
                i += 1
            continue

        # Template literal (preserves `${...}` expressions)
        if ch == "`":
            i = _consume_template_literal(source, i, out)
            continue

        out.append(ch)
        i += 1
    return i


def strip_comments_and_strings(source: str) -> str:
    """Replace JS/TS comments and string literals with spaces, preserving `${...}` and newlines."""
    out: list[str] = []
    _strip_segment(source, 0, out)
    return "".join(out)


def _is_magpie_plugin_file(repo_root: Path, file_path: Path) -> bool:
    """Return True when file_path is inside <repo_root>/plugins/magpie-*."""
    try:
        rel = file_path.resolve().relative_to(repo_root.resolve())
    except OSError, ValueError:
        return False
    parts = rel.parts
    return len(parts) >= 3 and parts[0] == "plugins" and parts[1].startswith("magpie-")


def _has_nearby_magpie_python(raw_lines: list[str], lineno: int, window: int = 5) -> bool:
    """Return True if `magpie-python` appears within ±window lines of lineno."""
    start = max(0, lineno - 1 - window)
    end = min(len(raw_lines), lineno + window)
    return any("magpie-python" in line for line in raw_lines[start:end])


def audit_mod_source(
    source: str,
    file_label: str,
    *,
    is_magpie_plugin: bool = False,
) -> list[ModFinding]:
    """Scan a single JS/TS mod source string for process and network calls."""
    findings: list[ModFinding] = []
    raw_lines = source.splitlines()
    stripped = strip_comments_and_strings(source)
    stripped_lines = stripped.splitlines()

    # Check banned module imports across the full source (handles multi-line imports).
    for match in _BANNED_MODULE_IMPORT_RE.finditer(source):
        lineno = source[: match.start()].count("\n") + 1
        code_only = stripped_lines[lineno - 1] if lineno - 1 < len(stripped_lines) else ""
        if not code_only.strip():
            continue
        mod_name = match.group(2)
        category = "process" if mod_name == "child_process" else "network"
        raw_line = raw_lines[lineno - 1] if lineno - 1 < len(raw_lines) else match.group(0)
        findings.append(
            ModFinding(
                file=sanitize_text(file_label, 240),
                line=lineno,
                category=category,
                pattern=f"import {mod_name}",
                snippet=sanitize_text(raw_line),
                severity="flagged",
            )
        )

    for lineno, code_line in enumerate(stripped_lines, start=1):
        if not code_line.strip():
            continue
        raw_line = raw_lines[lineno - 1] if lineno - 1 < len(raw_lines) else code_line

        for pat_name, regex in _PROCESS_PATTERNS:
            if regex.search(code_line):
                is_vetted = (
                    is_magpie_plugin
                    and pat_name == "$.process"
                    and "$.process.run" in code_line
                    and _has_nearby_magpie_python(raw_lines, lineno)
                )
                findings.append(
                    ModFinding(
                        file=sanitize_text(file_label, 240),
                        line=lineno,
                        category="process",
                        pattern=pat_name,
                        snippet=sanitize_text(raw_line),
                        severity="info" if is_vetted else "flagged",
                    )
                )

        for pat_name, regex in _NETWORK_PATTERNS:
            if regex.search(code_line):
                findings.append(
                    ModFinding(
                        file=sanitize_text(file_label, 240),
                        line=lineno,
                        category="network",
                        pattern=pat_name,
                        snippet=sanitize_text(raw_line),
                        severity="flagged",
                    )
                )

    return findings


def _resolve_confined_module(root: Path, base_dir: Path, spec: str) -> Path | None:
    """Resolve a relative module specifier within root, rejecting traversal and symlinks."""
    candidate_base = base_dir / spec
    candidates: list[Path] = []
    if candidate_base.suffix == ".js":
        # TypeScript ESM imports use `.js` for `.ts`/`.tsx` source files.
        candidates.extend(
            (candidate_base.with_suffix(".ts"), candidate_base.with_suffix(".tsx"), candidate_base)
        )
    elif candidate_base.suffix == ".mjs":
        candidates.extend((candidate_base.with_suffix(".mts"), candidate_base))
    elif candidate_base.suffix in _MODULE_EXTENSIONS:
        candidates.append(candidate_base)
    else:
        for ext in _MODULE_EXTENSIONS:
            candidates.append(Path(f"{candidate_base}{ext}"))

    root_resolved = root.resolve()
    for cand in candidates:
        try:
            if cand.is_symlink():
                continue
            resolved = cand.resolve()
            if not resolved.is_relative_to(root_resolved):
                return None
            if resolved.is_file():
                return resolved
        except OSError:
            continue
    return None


def _collect_from_hooks_json(
    hooks_json: Path,
    root: Path,
    warnings: list[str],
) -> list[tuple[Path, Path]]:
    """Parse hooks.json `modules` and return (root, module_file) pairs."""
    if hooks_json.is_symlink():
        warnings.append(f"Skipped symlink hooks manifest: {sanitize_text(str(hooks_json), 200)}")
        return []
    try:
        data = json.loads(hooks_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        warnings.append(
            f"Could not read {sanitize_text(str(hooks_json), 200)}: {sanitize_text(str(exc), 120)}"
        )
        return []

    modules = data.get("modules")
    if not isinstance(modules, list):
        return []

    discovered: list[tuple[Path, Path]] = []
    hooks_dir = hooks_json.parent
    for entry in modules:
        if not isinstance(entry, str) or not entry.strip():
            continue
        if not entry.startswith("./") and not entry.startswith("../"):
            warnings.append(
                f"Ignored non-relative module entry {sanitize_text(entry, 120)} in {hooks_json.name}"
            )
            continue
        resolved = _resolve_confined_module(root, hooks_dir, entry)
        if resolved is None:
            warnings.append(
                f"Rejected or missing module path {sanitize_text(entry, 120)} in {sanitize_text(str(hooks_json), 180)}"
            )
            continue
        discovered.append((root, resolved))
    return discovered


def _safe_walk_hooks_json(base_dir: Path, warnings: list[str]) -> list[tuple[Path, Path]]:
    """Safely find hooks.json manifests under base_dir without following symlinks."""
    results: list[tuple[Path, Path]] = []
    try:
        if not base_dir.exists() or base_dir.is_symlink():
            return results
        for root_str, dirs, files in os.walk(base_dir, followlinks=False):
            dirs[:] = [
                d for d in sorted(dirs) if d not in _SKIP_WALK_DIRS and not (Path(root_str) / d).is_symlink()
            ]
            if "hooks.json" in files:
                hooks_path = Path(root_str) / "hooks.json"
                plugin_root = (
                    hooks_path.parent.parent if hooks_path.parent.name == "hooks" else hooks_path.parent
                )
                results.extend(_collect_from_hooks_json(hooks_path, plugin_root, warnings))
    except OSError as exc:
        warnings.append(
            f"Skipped unreadable directory {sanitize_text(str(base_dir), 180)}: {sanitize_text(str(exc), 120)}"
        )
    return results


def _safe_walk_loose_mods(mod_dir: Path, warnings: list[str]) -> list[tuple[Path, Path]]:
    """Collect loose .ts/.js mod files under a user hooks/mods directory."""
    results: list[tuple[Path, Path]] = []
    try:
        if not mod_dir.exists() or mod_dir.is_symlink() or not mod_dir.is_dir():
            return results
        for child in sorted(mod_dir.iterdir()):
            if child.is_symlink() or not child.is_file():
                continue
            if child.suffix in _MODULE_EXTENSIONS and not _TEST_FILE_RE.search(child.name):
                results.append((mod_dir, child.resolve()))
    except OSError as exc:
        warnings.append(
            f"Skipped unreadable directory {sanitize_text(str(mod_dir), 180)}: {sanitize_text(str(exc), 120)}"
        )
    return results


def run_mod_doctor(repo_root: Path, claude_dir: Path | None = None) -> ModDoctorReport:
    """Audit workspace plugin mods and user Claude Code mods."""
    warnings: list[str] = []
    queue: list[tuple[Path, Path]] = []

    # 1. Workspace plugins (plugins/*/hooks/hooks.json)
    plugins_dir = repo_root / "plugins"
    if plugins_dir.exists() and not plugins_dir.is_symlink():
        try:
            for plugin_entry in sorted(plugins_dir.iterdir()):
                if plugin_entry.is_symlink() or not plugin_entry.is_dir():
                    continue
                hooks_json = plugin_entry / "hooks" / "hooks.json"
                if hooks_json.exists():
                    queue.extend(_collect_from_hooks_json(hooks_json, plugin_entry, warnings))
        except OSError as exc:
            warnings.append(f"Could not list workspace plugins: {sanitize_text(str(exc), 120)}")

    # 2. Workspace .claude local hooks/mods
    for rel_hooks in (Path(".claude/hooks.json"), Path(".claude/hooks/hooks.json")):
        candidate = repo_root / rel_hooks
        if candidate.exists():
            queue.extend(_collect_from_hooks_json(candidate, repo_root / ".claude", warnings))
    for rel_dir in (Path(".claude/mods"), Path(".claude/hooks")):
        queue.extend(_safe_walk_loose_mods(repo_root / rel_dir, warnings))

    # 3. User-level ~/.claude mods (gracefully skipped if sandboxed)
    if claude_dir is not None:
        queue.extend(_safe_walk_hooks_json(claude_dir / "plugins", warnings))
        queue.extend(_safe_walk_loose_mods(claude_dir / "mods", warnings))
        queue.extend(_safe_walk_loose_mods(claude_dir / "hooks", warnings))

    seen: set[Path] = set()
    all_findings: list[ModFinding] = []
    scanned_files = 0

    while queue:
        root, file_path = queue.pop(0)
        if file_path in seen:
            continue
        if file_path.is_symlink() or not file_path.is_file():
            continue
        if _TEST_FILE_RE.search(file_path.name):
            continue
        seen.add(file_path)

        try:
            source = file_path.read_text(encoding="utf-8")
        except OSError as exc:
            warnings.append(
                f"Could not read {sanitize_text(str(file_path), 180)}: {sanitize_text(str(exc), 120)}"
            )
            continue

        scanned_files += 1
        try:
            label = str(file_path.relative_to(repo_root.resolve()))
        except ValueError:
            label = str(file_path)

        is_magpie = _is_magpie_plugin_file(repo_root, file_path)
        all_findings.extend(audit_mod_source(source, label, is_magpie_plugin=is_magpie))

        # Follow relative imports within the same plugin/mod root
        for match in _RELATIVE_IMPORT_RE.finditer(source):
            spec = match.group(2)
            dep = _resolve_confined_module(root, file_path.parent, spec)
            if dep is None and (spec.startswith("./") or spec.startswith("../")):
                if ".." in Path(spec).parts:
                    warnings.append(
                        f"Rejected parent-traversal import {sanitize_text(spec, 120)} in {sanitize_text(label, 160)}"
                    )
            elif dep is not None and dep not in seen:
                queue.append((root, dep))

    has_flagged = any(f.severity == "flagged" for f in all_findings)
    return ModDoctorReport(
        verdict="flagged" if has_flagged else "clean",
        scanned_files=scanned_files,
        findings=all_findings,
        warnings=warnings,
    )


def format_markdown(report: ModDoctorReport) -> str:
    """Format a ModDoctorReport as concise Markdown."""
    flagged = [f for f in report.findings if f.severity == "flagged"]
    info = [f for f in report.findings if f.severity == "info"]
    icon = "✔" if report.verdict == "clean" else "✗"

    lines = [
        f"## Apache Magpie Mod Doctor — {icon} {report.verdict}",
        "",
        f"- **Scanned mod files:** {report.scanned_files}",
        f"- **Flagged calls:** {len(flagged)}",
        f"- **Vetted launcher calls:** {len(info)}",
    ]

    if flagged:
        lines.append("")
        lines.append("### Flagged Calls")
        for f in flagged:
            lines.append(f"- `{f.file}:{f.line}` [{f.category}] `{f.pattern}` — `{f.snippet}`")

    if info:
        lines.append("")
        lines.append("### Vetted Launcher Calls (Info)")
        for f in info:
            lines.append(f"- `{f.file}:{f.line}` [{f.category}] `{f.pattern}` — `{f.snippet}`")

    if report.warnings:
        lines.append("")
        lines.append("### Warnings")
        for w in report.warnings:
            lines.append(f"- {w}")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only static auditor for Claude Code mods.")
    parser.add_argument("--repo", default=".", help="Workspace repository root.")
    parser.add_argument("--claude-dir", default="~/.claude", help="User Claude config directory.")
    parser.add_argument("--format", choices=("md", "json"), default="md", help="Output format.")
    parser.add_argument("--pretty", action="store_true", help="Pretty-print JSON output.")
    args = parser.parse_args(argv)

    repo_root = Path(args.repo).expanduser()
    claude_dir = Path(args.claude_dir).expanduser() if args.claude_dir else None
    report = run_mod_doctor(repo_root, claude_dir=claude_dir)

    if args.format == "json":
        payload = asdict(report)
        print(json.dumps(payload, indent=2 if args.pretty else None))
    else:
        print(format_markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
