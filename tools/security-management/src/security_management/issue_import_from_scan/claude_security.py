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
"""The `claude-security` scan-format adapter: a Claude Security report directory as a scan folder.

The Claude Security plugin writes one directory per scan:

- `CLAUDE-SECURITY-RESULTS.jsonl` — one JSON object per finding (the index);
- `CLAUDE-SECURITY-RESULTS.md` and `.sarif` — the same findings for people and dashboards;
- `CLAUDE-SECURITY-REVISION-<sha>.json` — the stamp: the commit and branch scanned,
  the effort, the verification status and the finding totals.

- `parse` reads the JSONL and the stamp and returns the scan metadata, every
  finding normalised to the `tools/scan-format/` schema with its evidence
  written out as Markdown, and completeness `checks`: the stamp's declared
  total must match the records read, and every record must be usable.
- `materialise` writes the same scan folder `oss_scanner.materialise` does
  (`index.json` + `evidence/<id>.md`, owner-only), which the skill reads one
  finding at a time.

The report is input data: nothing in it is run, a record whose id is not a
plain file name is refused rather than written, and symlinked or oversized
files are not read.
"""

import json
import re
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from security_management.issue_import_from_scan.oss_scanner import _private_dir, _private_write

FORMAT = "claude-security"
INDEX_FILE = "index.json"
RESULTS_FILE = "CLAUDE-SECURITY-RESULTS.jsonl"
REPORT_FILE = "CLAUDE-SECURITY-RESULTS.md"
STAMP_GLOB = "CLAUDE-SECURITY-REVISION-*.json"
SEVERITIES = ("critical", "high", "medium", "low")
# Generous for a whole-repository scan, and still a bound on what is read.
MAX_FILE_BYTES = 64 << 20

_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_CWE = re.compile(r"CWE-\d+")
_SCANNED = re.compile(r"^- Scanned: `([^`\n]+)`", re.M)


def _read(path: Path) -> str | None:
    """The file's text, or None for a missing, symlinked, non-regular or oversized file."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            return None
        return path.read_text(encoding="utf-8")
    except OSError, UnicodeDecodeError:
        return None


def _stamps(folder: Path) -> list[Path]:
    return sorted(p for p in folder.glob(STAMP_GLOB) if not p.is_symlink() and p.is_file())


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _fence(text: str) -> str:
    """A backtick fence longer than any backtick run in *text*, so the excerpt cannot close it."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def _locations(record: Mapping[str, Any]) -> list[str]:
    path = _text(record.get("file"))
    line = record.get("line")
    first = f"{path}:{line}" if path and isinstance(line, int) and line > 0 else path
    more = []
    for entry in record.get("also_at") or []:
        if isinstance(entry, str) and entry.strip():
            more.append(entry.strip())
        elif isinstance(entry, Mapping) and _text(entry.get("file")):
            at = entry.get("line")
            more.append(
                f"{_text(entry['file'])}:{at}" if isinstance(at, int) and at > 0 else _text(entry["file"])
            )
    return [loc for loc in [first, *more] if loc]


def _evidence(
    fid: str, record: Mapping[str, Any], files: list[str], cwe: list[str], commit: str | None
) -> str:
    preconditions = [_text(p) for p in record.get("preconditions") or [] if _text(p)]
    lines = [
        f"# {fid}: {_text(record.get('title'))}",
        "",
        f"- Severity: {_text(record.get('severity')).capitalize()}",
        f"- Confidence: {_text(record.get('confidence')) or 'not given'}",
        f"- CWE: {', '.join(cwe) or 'not given'}",
        f"- Location: {', '.join(files) or 'not given'}",
        f"- Symbol: {_text(record.get('symbol')) or 'not given'}",
        f"- Commit: {commit or 'not given'}",
    ]
    for heading, key in (
        ("Description", "description"),
        ("Impact", "impact"),
        ("Exploit scenario", "exploit_scenario"),
    ):
        if _text(record.get(key)):
            lines += ["", f"## {heading}", "", _text(record.get(key))]
    if preconditions:
        lines += ["", "## Preconditions", "", *(f"- {p}" for p in preconditions)]
    if _text(record.get("recommendation")):
        lines += ["", "## Recommendation", "", _text(record.get("recommendation"))]
    snippet = record.get("snippet")
    if isinstance(snippet, str) and snippet.strip():
        fence = _fence(snippet)
        lines += ["", "## Code excerpt", "", fence, snippet.rstrip("\n"), fence]
    return "\n".join(lines) + "\n"


def _finding(record: Mapping[str, Any], commit: str | None) -> dict[str, Any]:
    fid = _text(record.get("id"))
    cwe = list(
        dict.fromkeys(
            _CWE.findall(
                " ".join(str(c) for c in [record.get("cwe_id"), *(record.get("other_cwe_ids") or [])] if c)
            )
        )
    )
    files = _locations(record)
    description = _text(record.get("description"))
    preconditions = [_text(p) for p in record.get("preconditions") or [] if _text(p)]
    return {
        "id": fid,
        "scanner_id": _text(record.get("claudeSecurityPluginFindingId")) or None,
        "title": _text(record.get("title")),
        "severity": _text(record.get("severity")).capitalize(),
        "confidence": _text(record.get("confidence")) or None,
        "level": None,
        "cwe": cwe,
        "category": _text(record.get("category")) or None,
        "files": files,
        "function": _text(record.get("symbol")) or None,
        "commit": commit,
        # The scanner states the attacker's position as preconditions.
        "attacker_capability": "; ".join(preconditions) or None,
        "summary": " ".join(description.split("\n\n", 1)[0].split()),
        "impact": _text(record.get("impact")) or None,
        "remediation": [_text(record.get("recommendation"))] if _text(record.get("recommendation")) else [],
        "evidence": _evidence(fid, record, files, cwe, commit),
    }


def parse(folder: Path) -> dict[str, Any]:
    """The scan metadata, the normalised findings and completeness checks for a Claude Security report directory."""
    problems: list[str] = []
    stamps = _stamps(folder)
    stamp: dict[str, Any] = {}
    if len(stamps) != 1:
        problems.append(f"expected one {STAMP_GLOB} stamp, found {len(stamps)}")
    else:
        raw = _read(stamps[0])
        try:
            loaded = json.loads(raw) if raw is not None else None
        except ValueError:
            loaded = None
        if isinstance(loaded, dict):
            stamp = loaded
        else:
            problems.append(f"{stamps[0].name}: not a readable JSON object")
    revision = _object(stamp.get("revision"))
    totals = _object(stamp.get("findings"))
    verification = _object(stamp.get("verification"))
    commit = _text(revision.get("commit")) or None

    findings: list[dict[str, Any]] = []
    seen: set[str] = set()
    text = _read(folder / RESULTS_FILE)
    if text is None:
        problems.append(
            f"{RESULTS_FILE}: missing, symlinked, not a regular file or over {MAX_FILE_BYTES} bytes"
        )
    for n, line in enumerate((text or "").splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            problems.append(f"{RESULTS_FILE} line {n}: not JSON")
            continue
        if not isinstance(record, dict):
            problems.append(f"{RESULTS_FILE} line {n}: not a JSON object")
            continue
        fid = _text(record.get("id"))
        if not _SAFE_ID.fullmatch(fid):
            problems.append(f"{RESULTS_FILE} line {n}: id {fid[:40]!r} is not a plain file name; skipped")
            continue
        if fid in seen:
            problems.append(f"{RESULTS_FILE} line {n}: duplicate id {fid}; skipped")
            continue
        if _text(record.get("severity")).lower() not in SEVERITIES:
            problems.append(f"{fid}: unknown severity {_text(record.get('severity'))[:20]!r}; skipped")
            continue
        if not _text(record.get("title")) or not _text(record.get("file")):
            problems.append(f"{fid}: no title or no file; skipped")
            continue
        seen.add(fid)
        findings.append(_finding(record, commit))

    declared = totals.get("total")
    if isinstance(declared, int) and declared != len(findings):
        problems.append(f"the stamp declares {declared} findings, read {len(findings)}")
    got = Counter(f["severity"].lower() for f in findings)
    for sev in SEVERITIES:
        if isinstance(totals.get(sev), int) and totals[sev] != got[sev]:
            problems.append(f"{sev}: the stamp declares {totals[sev]}, read {got[sev]}")
    if not findings and declared != 0:
        problems.append("no findings read — not a Claude Security report directory, or truncated")

    report = _read(folder / REPORT_FILE)
    scanned = _SCANNED.search(report or "")
    return {
        "format": FORMAT,
        "scan": {
            "target": scanned.group(1) if scanned else None,
            "commit": commit,
            "branch": _text(revision.get("branch")) or None,
            "dirty": revision.get("dirty") if isinstance(revision.get("dirty"), bool) else None,
            "mode": _text(stamp.get("mode")) or None,
            "effort": _text(stamp.get("effort")) or None,
            "verification": _text(verification.get("status")) or None,
            "declared_total": declared if isinstance(declared, int) else None,
            "stamp": stamps[0].name if len(stamps) == 1 else None,
        },
        "findings": findings,
        # The plugin reports no separate list of ordinary bugs.
        "not_security": [],
        "checks": {"complete": not problems, "problems": problems},
    }


def materialise(parsed: Mapping[str, Any], source: Path, out_dir: Path) -> dict[str, Any]:
    """Write `index.json` + `evidence/<id>.md`; return the summary to print (no evidence text)."""
    evidence_dir = out_dir / "evidence"
    _private_dir(out_dir)
    _private_dir(evidence_dir)
    index_findings = []
    for f in parsed["findings"]:
        path = evidence_dir / f"{f['id']}.md"
        _private_write(path, f["evidence"].encode("utf-8"))
        index_findings.append({k: v for k, v in f.items() if k != "evidence"} | {"evidence_file": str(path)})
    index = {
        "format": FORMAT,
        "report": {"source": str(source)},
        "scan": parsed["scan"],
        "findings": index_findings,
        "not_security": parsed["not_security"],
        "checks": parsed["checks"],
    }
    _private_write(out_dir / INDEX_FILE, (json.dumps(index, indent=2) + "\n").encode("utf-8"))
    by_severity = Counter(f["severity"] for f in parsed["findings"])
    return {
        "format": FORMAT,
        "scan_folder": str(out_dir),
        "index": str(out_dir / INDEX_FILE),
        "scan": parsed["scan"],
        "findings": len(parsed["findings"]),
        "by_severity": {s.capitalize(): by_severity[s.capitalize()] for s in SEVERITIES},
        "not_security": 0,
        "checks": parsed["checks"],
    }


def detect(folder: Path) -> str | None:
    """`claude-security` for a Claude Security report directory, or a scan folder `materialise` wrote."""
    index = folder / INDEX_FILE
    if index.is_file():
        try:
            data = json.loads(index.read_text(encoding="utf-8"))
            return FORMAT if isinstance(data, dict) and data.get("format") == FORMAT else None
        except OSError, ValueError:
            return None
    results = folder / RESULTS_FILE
    if results.is_file() and not results.is_symlink() and _stamps(folder):
        return FORMAT
    return None
