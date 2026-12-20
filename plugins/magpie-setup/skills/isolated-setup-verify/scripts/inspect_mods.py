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
    r"""(?:"""
    r"""(?:import|export)\s+[^'"]*?\s+from\s+"""
    r"""|import\s+(?=['"])"""
    r"""|(?:import|require)\s*\(\s*"""
    r""")(['"])(\.[^'"]+)\1"""
)
_BANNED_MODULE_IMPORT_RE = re.compile(
    r"""(?:import\s+[^'"]*?\s+from\s+|import\s*\(\s*|require\s*\(\s*)(['"])(?:node:)?(child_process|http|https|net)\1"""
)

_PROCESS_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("$.process", re.compile(r"\$\s*\.\s*process\s*\.\s*[A-Za-z_]\w*")),
    ("Bun.spawn", re.compile(r"\bBun\s*\.\s*spawn(?:Sync)?\b")),
    ("Deno.Command", re.compile(r"\bDeno\s*\.\s*Command\b")),
    ("process.dlopen", re.compile(r"\bprocess\s*\.\s*dlopen\b")),
)

_NETWORK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("$.http", re.compile(r"\$\s*\.\s*http\s*\.\s*[A-Za-z_]\w*")),
    ("http.fetch", re.compile(r"\bhttp\s*\.\s*fetch\b")),
    ("fetch()", re.compile(r"(?:(?<![.\w$])|\b(?:globalThis|window|self)\s*\.\s*)fetch\s*\(")),
    ("XMLHttpRequest", re.compile(r"\bXMLHttpRequest\b")),
    ("WebSocket", re.compile(r"\bWebSocket\b")),
)

_MAGPIE_WRAPPER_CALL_RE = re.compile(r"\bexecuteMagpie(?:Status|ModDoctor|PythonCommand)\s*\(")
# The public-surface-scrub mod's runner: it runs only that mod's own pinned `git` and `gh api`
# lookups and rejects any other argv. Vetted only as this exact call, in that mod's own file,
# which defines the function.
_SCRUB_LOOKUP_CALL = "scrubLookupRunner((argv,init)=>$.process.run(argv,init))"
_SCRUB_LOOKUP_CALL_RE = re.compile(r"\bscrubLookupRunner\s*\(")
_SCRUB_LOOKUP_DEFINITION_RE = re.compile(r"\bfunction\s+scrubLookupRunner\s*\(")
_MAGPIE_PYTHON_STRING_RE = re.compile(r"""(['"])(?:[^'"\\]|\\.)*magpie-python\1""")
_REGEX_PREFIX_KEYWORDS = frozenset(
    {
        "return",
        "throw",
        "case",
        "delete",
        "void",
        "typeof",
        "await",
        "yield",
        "in",
        "instanceof",
        "new",
        "else",
        "do",
        "of",
    }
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


def _consume_regex_literal(source: str, i: int, out: list[str]) -> int:
    """Blank a JS/TS regex literal `/pattern/flags` while preserving newlines."""
    n = len(source)
    out.append(" ")
    i += 1
    in_class = False
    while i < n:
        c = source[i]
        if c == "\n":
            return i
        if c == "\\":
            out.append(" ")
            if i + 1 < n and source[i + 1] != "\n":
                out.append(" ")
                i += 2
            else:
                i += 1
            continue
        if c == "[" and not in_class:
            in_class = True
        elif c == "]" and in_class:
            in_class = False
        elif c == "/" and not in_class:
            out.append(" ")
            i += 1
            while i < n and source[i].isalpha():
                out.append(" ")
                i += 1
            return i
        out.append(" ")
        i += 1
    return i


def _strip_segment(source: str, i: int, out: list[str], *, stop_on_brace: bool = False) -> int:
    """Strip comments, regex literals, and string literals from source[i:]."""
    n = len(source)
    brace_depth = 0
    can_start_regex = True
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""

        if stop_on_brace:
            if ch == "{":
                brace_depth += 1
                can_start_regex = True
            elif ch == "}":
                if brace_depth == 0:
                    out.append(" ")
                    return i + 1
                brace_depth -= 1
                can_start_regex = False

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

        # Regex literal vs division operator
        if ch == "/":
            if can_start_regex:
                i = _consume_regex_literal(source, i, out)
                can_start_regex = False
                continue
            out.append("/")
            i += 1
            can_start_regex = True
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
            can_start_regex = False
            continue

        # Template literal (preserves `${...}` expressions)
        if ch == "`":
            i = _consume_template_literal(source, i, out)
            can_start_regex = False
            continue

        # Identifiers / keywords
        if ch.isalpha() or ch in ("_", "$"):
            start = i
            while i < n and (source[i].isalnum() or source[i] in ("_", "$")):
                out.append(source[i])
                i += 1
            can_start_regex = source[start:i] in _REGEX_PREFIX_KEYWORDS
            continue

        # Numeric literals
        if ch.isdigit():
            while i < n and (source[i].isalnum() or source[i] in (".", "_")):
                out.append(source[i])
                i += 1
            can_start_regex = False
            continue

        # Postfix ++ / --
        if ch in ("+", "-") and nxt == ch:
            out.append(ch)
            out.append(nxt)
            i += 2
            can_start_regex = False
            continue

        # Arrow =>
        if ch == "=" and nxt == ">":
            out.append("=>")
            i += 2
            can_start_regex = True
            continue

        if ch in (")", "]"):
            can_start_regex = False
        elif ch in (
            "(",
            "[",
            "{",
            ",",
            ";",
            ":",
            "?",
            "=",
            "!",
            "&",
            "|",
            "^",
            "~",
            "+",
            "-",
            "*",
            "%",
            "<",
            ">",
        ):
            can_start_regex = True

        out.append(ch)
        i += 1
    return i


def strip_comments_and_strings(source: str) -> str:
    """Replace JS/TS comments and string literals with spaces, preserving `${...}` and newlines."""
    out: list[str] = []
    _strip_segment(source, 0, out)
    return "".join(out)


def _is_magpie_plugin_file(
    repo_root: Path,
    file_path: Path,
    claude_dir: Path | None = None,
) -> bool:
    """Return True when file_path is inside an official Magpie plugin directory."""
    try:
        resolved = file_path.resolve()
        repo_plugins = (repo_root / "plugins").resolve()
        if resolved.is_relative_to(repo_plugins):
            rel = resolved.relative_to(repo_plugins)
            if len(rel.parts) >= 2 and rel.parts[0].startswith("magpie-"):
                return True
        if claude_dir is not None:
            for base in (
                claude_dir / "plugins" / "cache" / "apache-magpie",
                claude_dir / "plugins" / "marketplaces" / "apache-magpie" / "plugins",
            ):
                base_resolved = base.resolve()
                if resolved.is_relative_to(base_resolved):
                    rel = resolved.relative_to(base_resolved)
                    if len(rel.parts) >= 2 and rel.parts[0].startswith("magpie-"):
                        return True
    except OSError, ValueError:
        return False
    return False


def _find_matching_paren(stripped: str, open_idx: int) -> int | None:
    """Return index of the matching `)` for `stripped[open_idx] == '('`, or None."""
    depth = 0
    for idx in range(open_idx, len(stripped)):
        ch = stripped[idx]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return idx
    return None


def _split_top_level_args(stripped: str, open_idx: int, close_idx: int) -> list[tuple[int, int]]:
    """Split `stripped[open_idx+1:close_idx]` on top-level commas."""
    args: list[tuple[int, int]] = []
    start = open_idx + 1
    paren = 0
    bracket = 0
    brace = 0
    for idx in range(open_idx + 1, close_idx):
        ch = stripped[idx]
        if ch == "(":
            paren += 1
        elif ch == ")" and paren > 0:
            paren -= 1
        elif ch == "[":
            bracket += 1
        elif ch == "]" and bracket > 0:
            bracket -= 1
        elif ch == "{":
            brace += 1
        elif ch == "}" and brace > 0:
            brace -= 1
        elif ch == "," and paren == 0 and bracket == 0 and brace == 0:
            args.append((start, idx))
            start = idx + 1
    args.append((start, close_idx))
    return args


def _has_magpie_python_string_in_span(source: str, stripped: str, start: int, end: int) -> bool:
    """Return True if a `magpie-python` string literal (not a comment) lies in [start, end)."""
    for m in _MAGPIE_PYTHON_STRING_RE.finditer(source, start, end):
        # In `stripped`, a real string literal has `' '` at m.start() and m.end() - 1,
        # whereas a comment is also spaces; ensure the opening quote was not inside a comment
        # by checking that `source[m.start()]` is a quote and not preceded by `//` on the line.
        line_start = source.rfind("\n", 0, m.start()) + 1
        before_quote = stripped[line_start : m.start()]
        # If a `//` comment started earlier on this line, `stripped` already blanked `//`
        # AND `source[line_start:m.start()]` has `//` at an index where `stripped` is spaces.
        comment_idx = source.find("//", line_start, m.start())
        if comment_idx != -1 and stripped[comment_idx : comment_idx + 2] == "  " and not before_quote.strip():
            continue
        return True
    return False


def _is_scrub_mod_file(file_label: str) -> bool:
    """Return True when file_label is the magpie-security plugin's public-surface-scrub mod."""
    parts = Path(file_label).parts
    return parts[-2:] == ("hooks", "public-surface-scrub.ts") and "magpie-security" in parts[:-2]


def _is_vetted_magpie_launcher_call(
    source: str, stripped: str, match: re.Match[str], *, is_scrub_mod: bool = False
) -> bool:
    """Return True when a `$.process.run` match is a verifiable `magpie-python` launcher call,
    or the scrub mod's exact `scrubLookupRunner` call in its own file."""
    compact = re.sub(r"\s+", "", match.group(0))
    if compact != "$.process.run":
        return False

    # Case 1: direct `$.process.run(['sh', '.../magpie-python', ...])`
    after = match.end()
    while after < len(stripped) and stripped[after].isspace():
        after += 1
    if after < len(stripped) and stripped[after] == "(":
        close_idx = _find_matching_paren(stripped, after)
        if close_idx is not None and _has_magpie_python_string_in_span(
            source, stripped, after, close_idx + 1
        ):
            return True

    # Case 2: callback passed as 1st arg to `executeMagpieStatus/ModDoctor/PythonCommand`
    # with `magpie-python` launcher path as the 2nd arg.
    for wrap in _MAGPIE_WRAPPER_CALL_RE.finditer(stripped):
        open_idx = wrap.end() - 1
        if open_idx >= match.start():
            break
        close_idx = _find_matching_paren(stripped, open_idx)
        if close_idx is None or match.start() >= close_idx:
            continue
        args = _split_top_level_args(stripped, open_idx, close_idx)
        if (
            len(args) >= 2
            and args[0][0] <= match.start() < args[0][1]
            and _has_magpie_python_string_in_span(source, stripped, args[1][0], args[1][1])
        ):
            return True

    # Case 3: the scrub mod's own call, exactly `scrubLookupRunner((argv, init) => $.process.run(argv, init))`
    # (whitespace aside), in that mod's file, which defines `scrubLookupRunner` itself.
    if is_scrub_mod and _SCRUB_LOOKUP_DEFINITION_RE.search(stripped):
        for wrap in _SCRUB_LOOKUP_CALL_RE.finditer(stripped):
            open_idx = wrap.end() - 1
            if open_idx >= match.start():
                break
            close_idx = _find_matching_paren(stripped, open_idx)
            if close_idx is None or match.start() >= close_idx:
                continue
            if re.sub(r"\s+", "", stripped[wrap.start() : close_idx + 1]) == _SCRUB_LOOKUP_CALL:
                return True

    return False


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

    # Check banned module imports across the full source (handles multi-line imports).
    for match in _BANNED_MODULE_IMPORT_RE.finditer(source):
        # Verify the `import` / `require` keyword at match.start() is executable code,
        # not inside a comment or string literal on an otherwise non-empty line.
        if not stripped.startswith(("import", "require"), match.start()):
            continue
        lineno = source[: match.start()].count("\n") + 1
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

    for pat_name, regex in _PROCESS_PATTERNS:
        for match in regex.finditer(stripped):
            lineno = stripped[: match.start()].count("\n") + 1
            raw_line = raw_lines[lineno - 1] if lineno - 1 < len(raw_lines) else match.group(0)
            is_vetted = (
                is_magpie_plugin
                and pat_name == "$.process"
                and _is_vetted_magpie_launcher_call(
                    source, stripped, match, is_scrub_mod=_is_scrub_mod_file(file_label)
                )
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
        for match in regex.finditer(stripped):
            lineno = stripped[: match.start()].count("\n") + 1
            raw_line = raw_lines[lineno - 1] if lineno - 1 < len(raw_lines) else match.group(0)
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

        is_magpie = _is_magpie_plugin_file(repo_root, file_path, claude_dir=claude_dir)
        all_findings.extend(audit_mod_source(source, label, is_magpie_plugin=is_magpie))

        # Follow relative imports within the same plugin/mod root (executable code only)
        stripped = strip_comments_and_strings(source)
        for match in _RELATIVE_IMPORT_RE.finditer(source):
            if not stripped.startswith(("import", "export", "require"), match.start()):
                continue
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
