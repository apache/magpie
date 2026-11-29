# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0

"""Deterministic reference implementation of the issue-reassess-stats dashboard.

Reads ``<campaign-dir>/<KEY>/verdict.json`` files, computes the aggregates
per ``issue-reassess-stats/aggregate.md``, and emits self-contained HTML
(inline CSS, no JS, no external assets) per ``issue-reassess-stats/render.md``.

Python 3.11+ standard library only; no install step.

Invocation:
    magpie-python reference.py <campaign-dir> [--output <file>]
"""

from __future__ import annotations

import json
import sys
from html import escape
from pathlib import Path
from typing import Any

CLASSIFY_BUCKETS: dict[str, tuple[str, ...]] = {
    "fixed": ("fixed-on-master",),
    "still-failing": ("still-fails-same", "still-fails-different"),
    "closed-as-intended": ("intended-behaviour",),
    "closed-as-duplicate": ("duplicate-of-resolved",),
    "unrun": (
        "cannot-run-extraction",
        "cannot-run-environment",
        "cannot-run-dependency",
        "timeout",
        "needs-separate-workspace",
    ),
}

STYLE = """
body { font-family: -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif; max-width: 1100px; margin: 24px auto; padding: 0 16px; background:#fff; color:#1f2328; }
h1, h2 { border-bottom: 1px solid #d0d7de; padding-bottom: 6px; }
.hero { display: flex; gap: 12px; margin: 16px 0; }
.card { flex: 1; padding: 16px; border-radius: 8px; background: #f6f8fa; }
.card.red    { background: #ffe9e6; }
.card.amber  { background: #fff8c5; }
.card.green  { background: #dafbe1; }
.card .label { font-size: 11px; color: #57606a; text-transform: uppercase; }
.card .value { font-size: 28px; font-weight: 600; }
.rating { padding: 12px 16px; border-radius: 8px; margin: 12px 0; font-weight: 600; }
.rating.red   { background: #cf222e; color: #fff; }
.rating.amber { background: #bf8700; color: #fff; }
.rating.green { background: #2da44e; color: #fff; }
table { width: 100%; border-collapse: collapse; margin: 12px 0; }
th, td { padding: 6px 8px; text-align: left; border-bottom: 1px solid #d0d7de; font-size: 13px; }
tr:nth-child(even) { background: #f6f8fa; }
details summary { cursor: pointer; padding: 8px 0; }
.footer { font-size: 12px; color: #57606a; margin-top: 24px; padding-top: 12px; border-top: 1px solid #d0d7de; }
@media (prefers-color-scheme: dark) {
    body { background: #0d1117; color: #e6edf3; }
    .card { background: #161b22; }
    .footer { color: #8b949e; }
}
"""


def usage_error(message: str) -> None:
    print(message, file=sys.stderr)
    sys.exit(2)


def text(value: Any) -> str:
    """Render a value as escaped HTML text; ``None`` renders empty."""
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        value = json.dumps(value, ensure_ascii=False)
    return escape(str(value))


def bucket_of(classification: Any) -> str:
    for bucket, members in CLASSIFY_BUCKETS.items():
        if classification in members:
            return bucket
    return "unknown"


def sort_key(verdict: dict[str, Any]) -> str:
    return str(verdict.get("key") or "")


def load_verdicts(
    campaign_dir: Path,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    verdicts: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    # Sorted so the output does not depend on directory-listing order.
    for entry in sorted(p for p in campaign_dir.iterdir() if p.is_dir()):
        path = entry / "verdict.json"
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append({"path": str(path), "error": str(exc)})
            continue
        if not isinstance(data, dict):
            errors.append(
                {"path": str(path), "error": "top-level JSON value is not an object"}
            )
            continue
        verdicts.append(data)
    return verdicts, errors


def aggregate(verdicts: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(verdicts)
    buckets = dict.fromkeys([*CLASSIFY_BUCKETS, "unknown"], 0)
    for v in verdicts:
        buckets[bucket_of(v.get("classification"))] += 1

    def is_partial_fix(v: dict[str, Any]) -> bool:
        cases = v.get("cases")
        if not isinstance(cases, list):
            return False
        matches = [c.get("match_on_master") for c in cases if isinstance(c, dict)]
        return True in matches and False in matches

    partial_fix = [v for v in verdicts if is_partial_fix(v)]

    new_issue_candidates = []
    for v in verdicts:
        for family, field in (
            ("cross-type", "cross_type_probe"),
            ("operator-variants", "operator_variants_probe"),
        ):
            probe = v.get(field)
            findings = probe.get("findings") if isinstance(probe, dict) else None
            if findings:
                new_issue_candidates.append(
                    {"key": v.get("key"), "family": family, "findings": findings}
                )

    still_failing = buckets["still-failing"]
    unrun = buckets["unrun"]
    still_failing_pct = still_failing * 100.0 / total if total else 0.0
    unrun_pct = unrun * 100.0 / total if total else 0.0

    if still_failing_pct < 5 and unrun_pct < 20:
        rating = "Healthy"
    elif still_failing_pct < 20 and unrun_pct < 40:
        rating = "Needs attention"
    else:
        rating = "Action needed"

    def tier(pct: float, red: float, amber: float) -> str:
        return "red" if pct > red else "amber" if pct > amber else "green"

    bug = "bug-as-advertised"
    return {
        "total": total,
        "buckets": buckets,
        "partial_fix": partial_fix,
        "new_issue_candidates": new_issue_candidates,
        "still_failing": still_failing,
        "unrun": unrun,
        "rating": rating,
        "rating_color": {"Healthy": "green", "Action needed": "red"}.get(
            rating, "amber"
        ),
        "hero": [
            ("Candidates", total, "neutral"),
            ("Still failing", still_failing, tier(still_failing_pct, 20, 5)),
            ("Fixed on master", buckets["fixed"], "green"),
            ("Partial fix", len(partial_fix), "amber" if partial_fix else "green"),
            ("Unrun", unrun, tier(unrun_pct, 50, 30)),
        ],
        "action": sorted(
            (
                v
                for v in verdicts
                if v.get("classification") in CLASSIFY_BUCKETS["still-failing"]
                and v.get("nature") == bug
            ),
            key=sort_key,
        ),
        "closure": sorted(
            (
                v
                for v in verdicts
                if v.get("classification") == "fixed-on-master"
                and v.get("nature") == bug
            ),
            key=sort_key,
        ),
        "hygiene": sorted(
            (
                v
                for v in verdicts
                if v.get("nature") == "feature-request-disguised-as-bug"
            ),
            key=sort_key,
        ),
    }


def bullet_section(
    out: list[str], heading: str, tag: str, items: list[str], empty: str
) -> None:
    out.append(f"<h2>{escape(heading)}</h2>")
    if not items:
        out.append(f"<p>{escape(empty)}</p>")
        return
    out.append(f"<{tag}>")
    out.extend(f"  <li>{item}</li>" for item in items)
    out.append(f"</{tag}>")


def render(
    campaign: str, verdicts: list[dict[str, Any]], errors: list[dict[str, str]]
) -> str:
    agg = aggregate(verdicts)
    name = escape(campaign)
    out = [
        "<!DOCTYPE html>",
        "<html>",
        "<head>",
        '<meta charset="UTF-8">',
        f"<title>Reassessment dashboard — {name}</title>",
        f"<style>{STYLE}</style>",
        "</head>",
        "<body>",
        f"<h1>Reassessment dashboard — {name}</h1>",
        '<div class="hero">',
    ]
    for label, value, color in agg["hero"]:
        out.append(
            f'  <div class="card {color}"><div class="label">{escape(label)}</div>'
            f'<div class="value">{value}</div></div>'
        )
    out.append("</div>")
    out.append(
        f'<div class="rating {agg["rating_color"]}">Health: {agg["rating"]}</div>'
    )

    bullet_section(
        out,
        "Action candidates",
        "ol",
        [
            f"<b>{text(v.get('key'))}</b> — "
            f"<span>classification={text(v.get('classification'))}; nature={text(v.get('nature'))}</span>"
            f"<br><small>Next: /issue-fix-workflow {text(v.get('key'))}</small>"
            for v in agg["action"]
        ],
        "No still-failing × bug-as-advertised candidates in this campaign.",
    )
    bullet_section(
        out,
        "Closure candidates",
        "ul",
        [
            f"{text(v.get('key'))} — fixed-on-master ({text(v.get('rev'))}); confirm and close"
            for v in agg["closure"]
        ],
        "No fixed-on-master × bug-as-advertised candidates.",
    )
    bullet_section(
        out,
        "New-issue candidates",
        "ul",
        [
            f"{text(c['key'])} ({text(c['family'])}): {text(c['findings'])}"
            for c in agg["new_issue_candidates"]
        ],
        "No probes surfaced new-issue candidates.",
    )
    bullet_section(
        out,
        "Tracker hygiene",
        "ul",
        [
            f"{text(v.get('key'))} — re-type as Improvement (feature-request-disguised-as-bug)"
            for v in agg["hygiene"]
        ],
        "No feature-request-disguised-as-bug verdicts.",
    )

    out += [
        "<details>",
        "<summary>Per-issue table (collapsible)</summary>",
        "<table>",
        "<thead><tr>"
        + "".join(f"<th>{h}</th>" for h in ("Key", "Class", "Nature", "Shape", "Rev"))
        + "</tr></thead>",
        "<tbody>",
    ]
    for v in sorted(verdicts, key=sort_key):
        cells = (v.get(f) for f in ("key", "classification", "nature", "shape", "rev"))
        out.append("  <tr>" + "".join(f"<td>{text(c)}</td>" for c in cells) + "</tr>")
    out += ["</tbody>", "</table>", "</details>"]

    out += [
        '<div class="footer">',
        f"<p>Campaign: {name}</p>",
        f"<p>Candidates: {agg['total']} | Parse errors: {len(errors)}</p>",
    ]
    if errors:
        out.append("<ul>")
        out.extend(f"  <li>{text(e['path'])}: {text(e['error'])}</li>" for e in errors)
        out.append("</ul>")
    out += ["</div>", "</body>", "</html>"]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        usage_error("usage: magpie-python reference.py <campaign-dir> [--output <file>]")
    campaign_dir = Path(args[0])
    if not campaign_dir.is_dir():
        usage_error(f"error: not a directory: {campaign_dir}")

    output: Path | None = None
    i = 1
    while i < len(args):
        if args[i] == "--output" and i + 1 < len(args):
            output = Path(args[i + 1])
            i += 2
        else:
            i += 1

    verdicts, errors = load_verdicts(campaign_dir)
    if not verdicts:
        usage_error(f"error: no verdict.json files found under {campaign_dir}")

    html = render(campaign_dir.resolve().name, verdicts, errors)
    if output is None:
        sys.stdout.write(html)
    else:
        output.write_text(html, encoding="utf-8")
        print(f"wrote {output} ({len(html.encode('utf-8'))} bytes)", file=sys.stderr)


if __name__ == "__main__":
    main()
