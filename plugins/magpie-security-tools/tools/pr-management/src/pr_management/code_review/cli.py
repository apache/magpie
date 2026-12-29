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
"""`pr-management code-review …` — discovered by the main CLI.

Every subcommand reads saved files and prints JSON. When a decision needs a
read that is not saved yet, the result lists it under `needs` as
`{op, params, save}`; the skill runs `vetted-op-read --save <save> <op>
<params…>` and repeats the command. Commands the agent runs to post are
printed `shlex.join`-built from validated values.
"""

import argparse
import datetime as dt
import hashlib
import json
import re
import shlex
import subprocess
from pathlib import Path
from typing import Any

from .. import ci as shared_ci
from .. import config, mentions, model, people
from ..triage import guards as triage_guards
from . import body as review_body
from . import (
    codeowners,
    criteria,
    data,
    deps,
    disposition,
    licence_policy,
    lockdiff,
    pypi_licences,
    reviewers,
    runs,
    scans,
    selectors,
    session,
    slop,
)
from . import diff as difflib

FAMILY = "code-review"
CODEOWNERS_OPS = ("cr-codeowners-github", "cr-codeowners-root", "cr-codeowners-docs")
_PR = re.compile(r"^[0-9]{1,10}$")
_SHA = re.compile(r"[0-9a-f]{40}")


def _now(value: str | None) -> dt.datetime:
    if value:
        parsed = model.parse_time(value)
        if parsed is None:
            raise SystemExit(f"pr-management: --now {value!r} is not an ISO-8601 time")
        return parsed
    return dt.datetime.now(dt.UTC)


def _need(op: str, params: list[str], save: str, why: str) -> dict[str, Any]:
    return {"op": op, "params": params, "save": save, "why": why}


def _is_verified_fixup(pr: data.PR, head: str, reviewed: str, viewer: str) -> bool:
    """`head` is one commit whose only parent is `reviewed`, signed by the viewer with a valid signature.

    Author metadata alone is free text; the verified signature is what ties the commit to the viewer.
    """
    if not pr.head_commits:
        return False
    last = pr.head_commits[-1]
    authors = {a.lower() for a in last["author_logins"]}
    return (
        last["oid"] == head
        and last["parents"] == [reviewed]
        and (last["verified_signer"] or "").lower() == viewer.lower()
        and authors == {viewer.lower()}
    )


def _release_runs(args: argparse.Namespace) -> dict[str, Any]:
    for flag, sha in (("--head", args.head), ("--reviewed-head", args.reviewed_head)):
        if sha is not None and not _SHA.fullmatch(sha):
            raise SystemExit(f"pr-management: {flag} must be a full 40-character SHA")
    pr = data.load_pr(args.saved_dir / f"cr-pr-{args.pr}.json")
    # Releasing a held run executes the head's code in CI, which is what workflow approval guards.
    viewer = pr.viewer
    if not viewer:
        raise SystemExit("pr-management: the saved gql-cr-pr read has no viewer; refresh it")
    if args.viewer.lower() != viewer.lower():
        raise SystemExit(f"pr-management: --viewer {args.viewer!r} is not the saved read's viewer")
    if pr.head_sha != args.head:
        raise SystemExit(
            f"pr-management: the saved read of PR {args.pr} is at {pr.head_sha[:12] or 'no head'}, not "
            f"{args.head[:12]}; refresh gql-cr-pr after the push and re-run"
        )
    approved = {r.commit for r in pr.reviews if r.state == "APPROVED" and r.author.lower() == viewer.lower()}
    if args.head not in approved:
        reviewed = args.reviewed_head
        if not reviewed or reviewed not in approved:
            raise SystemExit(
                f"pr-management: {viewer} has no APPROVED review at {args.head[:12]}"
                + (f" or {reviewed[:12]}" if reviewed else "")
                + "; approve the head (refresh gql-cr-pr after posting) before releasing its runs"
            )
        if not _is_verified_fixup(pr, args.head, reviewed, viewer):
            raise SystemExit(
                f"pr-management: {args.head[:12]} is not a single commit on the approved {reviewed[:12]} "
                f"signed by {viewer} with a verified signature; review the new commits before releasing their runs"
            )
    save = f"runs-at-head-{args.pr}-{args.head[:12]}.json"
    pages = data.load_json(_file(args.saved_dir, save))
    if pages is None:
        return {
            "pr": args.pr,
            "head": args.head,
            "needs": [_need("runs-at-head", [args.head], save, "workflow runs held at the head")],
        }
    held = runs.held_runs(pages, args.head)
    return {"pr": args.pr, "head": args.head, "needs": [], "held": held, "plan": runs.release_plan(held)}


def _file(saved: Path, name: str) -> Path | None:
    path = saved / name
    return path if path.is_file() else None


def _no_codeowners_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--no-codeowners",
        action="store_true",
        help="cr-codeowners-github, -root and -docs all returned 404: the repository has no CODEOWNERS",
    )


PERMISSIONS = ("admin", "maintain", "write", "triage", "read")


def _permission_arg(value: str) -> str:
    """`--permission`: a repository role, so a stray value cannot silently pick the wrong footer."""
    role = value.strip().lower()
    if role not in PERMISSIONS:
        raise argparse.ArgumentTypeError(f"{value!r} is not one of {', '.join(PERMISSIONS)}")
    return role


def _permission(args: argparse.Namespace, pr: data.PR | None) -> str | None:
    """The viewer's role: `--permission`, else the saved `permission.txt`, else the saved PR read's."""
    if args.permission:
        return str(args.permission)
    saved: Path | None = getattr(args, "saved_dir", None)
    lines = data.load_lines(_file(saved, "permission.txt")) if saved else []
    if lines:
        return lines[0].lower()
    return ((pr.viewer_permission if pr else None) or "").lower() or None


def _codeowners(saved: Path) -> tuple[list[codeowners.Rule], str | None]:
    for op in CODEOWNERS_OPS:
        text = data.decode_content(_file(saved, f"{op}.json"))
        if text:
            return codeowners.parse(text), op
    return [], None


def _codeowners_needs(saved: Path, absent: bool) -> list[dict[str, Any]]:
    # A read that 404s saves nothing, so only the caller can say all three missed.
    if absent or any(_file(saved, f"{op}.json") for op in CODEOWNERS_OPS):
        return []
    return [
        _need(
            CODEOWNERS_OPS[0],
            [],
            f"{CODEOWNERS_OPS[0]}.json",
            "the ownership file (a 404 is fine: then try cr-codeowners-root, then cr-codeowners-docs; "
            "when all three 404, run the command again with --no-codeowners)",
        )
    ]


def _viewer_teams(
    saved: Path, rules: list[codeowners.Rule], viewer: str, org: str | None
) -> tuple[set[str], list[dict[str, Any]]]:
    teams: set[str] = set()
    needs = []
    for team in codeowners.teams(rules):
        team_org, _, slug = team.partition("/")
        if org and team_org.lower() != org.lower():
            continue  # team-members reads only the upstream organisation
        members = data.load_lines(_file(saved, f"team-{slug}.txt"))
        if not members and not _file(saved, f"team-{slug}.txt"):
            needs.append(_need("team-members", [slug], f"team-{slug}.txt", f"is the viewer in @{team}?"))
        elif viewer.lower() in (m.lower() for m in members):
            teams.add(team.lower())
    return teams, needs


# One cr-commit-files read per commit: an uncapped 30-day window on a busy
# committer runs to hundreds of reads, past the session's ~100-call budget.
MAX_TOUCHING_MINE_COMMITS = 30


def _active_set(
    saved: Path, prs: list[data.PR], viewer: str, sel: selectors.Selector, base: str, now: dt.datetime
) -> tuple[set[str], list[dict[str, Any]], int]:
    """The viewer's active files, the reads still needed, and how many commits the cap left out."""
    active = {f for pr in prs if pr.author.lower() == viewer.lower() for f in pr.files}
    if "touching-mine" not in sel.signals:
        return active, [], 0
    commits = data.load_json(_file(saved, "viewer-commits.json"))
    since = (now - dt.timedelta(days=sel.since_days)).date().isoformat()
    if commits is None:
        return (
            active,
            [
                _need(
                    "cr-viewer-commits",
                    [viewer, since, base],
                    "viewer-commits.json",
                    "touching-mine: the viewer's commits on the base branch",
                )
            ],
            0,
        )
    pages = commits if isinstance(commits, list) and commits and isinstance(commits[0], list) else [commits]
    # The commits API lists newest first, so the cap keeps the most recent ones.
    shas = [sha for page in pages for c in page or [] if (sha := str((c or {}).get("sha") or ""))]
    needs = []
    for sha in shas[:MAX_TOUCHING_MINE_COMMITS]:
        files = data.load_json(_file(saved, f"commit-files-{sha[:12]}.json"))
        if files is None:
            needs.append(_need("cr-commit-files", [sha], f"commit-files-{sha[:12]}.json", "touching-mine"))
        else:
            active.update(files.get("files") or [])
    return active, needs, max(0, len(shas) - MAX_TOUCHING_MINE_COMMITS)


def _queue(args: argparse.Namespace, cfg: config.Config) -> dict[str, Any]:
    sel = selectors.parse(args.selector)
    saved: Path = args.saved_dir
    now = _now(args.now)
    sweep = _file(saved, "cr-open.json")
    if sweep is None:
        return {
            "selector": sel.as_dict(),
            "needs": [_need("gql-cr-open", [], "cr-open.json", "the open-PR sweep")],
        }
    prs = data.load_open(sweep)
    rules, source = _codeowners(saved)
    codeowners_needs = (
        _codeowners_needs(saved, args.no_codeowners)
        if "codeowner" in sel.signals and sel.mode != "single-pr"
        else []
    )
    needs = list(codeowners_needs)
    org = (cfg.upstream_repo or "").split("/")[0] or None
    teams, team_needs = _viewer_teams(saved, rules, args.viewer, org)
    needs += team_needs
    active, active_needs, left_out = _active_set(saved, prs, args.viewer, sel, cfg.default_branch, now)
    needs += active_needs
    entries = selectors.queue(prs, sel, cfg, args.viewer, active, rules, teams, now)
    rows = []
    for entry in entries:
        pr = entry.pr
        rows.append(
            {
                "number": pr.number,
                "url": config.upstream_pr_url(cfg.upstream_repo, pr.number, pr.url),
                "title": pr.title,
                "author": pr.author,
                "association": pr.association,
                "chips": entry.chips,
                "skip": entry.skip,
                "ask": entry.ask,
                "real_ci": entry.real_ci,
                "updated": pr.updated.isoformat() if pr.updated else None,
            }
        )
    announcements = []
    # Only the CODEOWNERS reads decide this; an unrelated read still pending does not.
    if "codeowner" in sel.signals and not rules and not codeowners_needs:
        announcements.append(
            "No CODEOWNERS in the repository: the codeowner signal contributes nothing this session."
        )
    if "touching-mine" in sel.signals and not active and not active_needs:
        announcements.append(
            "The touching-mine active set is empty: that signal contributes nothing this session."
        )
    if left_out:
        announcements.append(
            f"touching-mine reads the files of your {MAX_TOUCHING_MINE_COMMITS} most recent commits "
            f"in the last {sel.since_days} days and leaves out {left_out} older ones; "
            "a shorter since: window leaves out fewer."
        )
    return {
        "selector": sel.as_dict(),
        "codeowners_source": source,
        "needs": needs,
        "queue": [r for r in rows if r["skip"] is None],
        "auto_skipped": [r for r in rows if r["skip"] is not None],
        "count": sum(1 for r in rows if r["skip"] is None),
        "not_open": [n for n in sel.pr_numbers if n not in {r["number"] for r in rows}],
        "empty_message": None
        if rows
        else f"No PRs match {' '.join(args.selector) or 'my reviews'}. Nothing to review.",
        "announcements": announcements,
        "docs": _queue_docs(sel, rows),
    }


def _queue_docs(sel: selectors.Selector, rows: list[dict[str, Any]]) -> list[str]:
    docs = []
    if sel.mode != "my-reviews":
        docs.append(f"classifications/selector-{sel.mode}.md")
    for row in rows:
        for reason in (row["skip"], row["ask"]):
            if reason and f"classifications/skip-{reason}.md" not in docs:
                docs.append(f"classifications/skip-{reason}.md")
    return docs


def _ci_line(pr: data.PR, real: bool) -> str:
    if pr.ci_outdated_query:
        return "CI: cannot verify (vetted-ops queries are out of date; upgrade vetted-ops)"
    state = pr.rollup_state or "none reported"
    if state == "SUCCESS" and not real:
        return "CI: no real CI has run (bot checks only)"
    return f"CI: {state}"


def _merge_line(pr: data.PR) -> str:
    if pr.mergeable == "CONFLICTING" or pr.merge_state == "DIRTY":
        return "Merge: conflicts with the base"
    if pr.mergeable == "UNKNOWN":
        return "Merge: not yet computed (re-read once; never report it clean)"
    return f"Merge: {pr.merge_state or pr.mergeable}"


def _context(args: argparse.Namespace, cfg: config.Config) -> dict[str, Any]:
    saved: Path = args.saved_dir
    n = args.pr
    needs = []
    pr_path = _file(saved, f"cr-pr-{n}.json")
    diff_path = _file(saved, f"diff-{n}.patch")
    if pr_path is None:
        needs.append(_need("gql-cr-pr", [str(n)], f"cr-pr-{n}.json", "the PR in full"))
    if diff_path is None:
        needs.append(_need("pr-diff", [str(n)], f"diff-{n}.patch", "the unified diff"))
    if _file(saved, "cr-pr-template.json") is None:
        needs.append(_need("cr-pr-template", [], "cr-pr-template.json", "the PR template (a 404 means none)"))
    if _file(saved, f"stack-{n}.json") is None:
        needs.append(
            _need("gql-cr-pr-stack", [str(n)], f"stack-{n}.json", "stack membership (an error means none)")
        )
    if pr_path is None or diff_path is None:
        return {"pr": n, "needs": needs}
    pr = data.load_pr(pr_path)
    files = difflib.parse(diff_path.read_text(encoding="utf-8", errors="replace"))
    template = data.decode_content(_file(saved, "cr-pr-template.json"))
    real = selectors.real_ci(pr, cfg)
    crit = criteria.load(args.project_root, args.config_dir)
    stack = ((data.load_json(_file(saved, f"stack-{n}.json")) or {}).get("data") or {}).get(
        "repository"
    ) or {}
    stack = (stack.get("pullRequest") or {}).get("stack")
    added = [f.path for f in files if f.is_new]
    sources = crit.applies(list(pr.files))
    agents = scans.agents_files(list(pr.files), args.repo_root)
    sources += [a for a in agents if a not in sources]
    slop_result = slop.scan(pr, files, cfg, template)
    security = scans.security_disclosure(pr)
    ai = scans.ai_disclosure(pr.body, template)
    findings = (
        scans.compiled_artifacts(added, set(args.in_release or []))
        + scans.third_party_licences(files)
        + scans.licence_headers(files, [c.name for c in pr.contexts])
        + lockdiff.action_pin_findings(files)
    )
    lockfiles = [f.path for f in files if lockdiff.lockfile_kind(f.path)]
    dependency_update = {"lockfiles": lockfiles, "bot": people.is_bot(pr.author)} if lockfiles else None
    if ai["finding"]:
        findings.append(
            {
                "file": None,
                "severity": "minor",
                "finding_category": "AI-generated code signals",
                "reason": "AI-authorship signals present but the project's required disclosure is "
                "missing or unchecked",
                "signals": ai["signals"],
            }
        )
    headline = [
        f"PR #{pr.number} — {pr.title}",
        f"  {config.upstream_pr_url(cfg.upstream_repo, pr.number, pr.url)}",
        f"  Author: {pr.author} ({pr.association})",
        f"  Base:   {pr.base}  •  Head: {pr.head_sha[:8]}"
        + (f"  •  Stack: #{stack.get('number')} of {stack.get('size')}" if stack else ""),
        f"  {_ci_line(pr, real)}  •  Threads: {pr.unresolved_threads} unresolved"
        + (f" ({len(pr.thread_details)} of {pr.threads_total} read)" if pr.threads_truncated else "")
        + f"  •  Reviews: {len(pr.reviews)}",
        f"  {_merge_line(pr)}",
        f"  Files:  {pr.changed_files} changed  +{pr.additions} \u2212{pr.deletions}",
        f"  Labels: {', '.join(pr.labels) or '—'}",
    ]
    docs = ["review-flow.md"]
    outcome = slop_result["outcome"]
    if outcome != "silent":
        docs.append(f"classifications/slop-{outcome}.md")
    if security["triggered"]:
        docs.append("classifications/security-disclosure.md")
    for f in findings:
        doc = f"criteria/{_doc_name(f.get('finding_category') or 'Quality signals to check')}.md"
        if doc not in docs:
            docs.append(doc)
    if scans.images(added):
        docs.append("criteria/image-ip.md")
    if crit.is_backport(pr.base):
        docs.append("classifications/backport.md")
    if dependency_update:
        docs.append("classifications/dependency-update.md")
    if stack:
        docs.append("classifications/stacked-layer.md")
    outdated = data.outdated_threads(pr)
    if outdated:
        docs.append("classifications/outdated-thread.md")
    return {
        "pr": n,
        "head_sha": pr.head_sha,
        "node_id": pr.node_id,
        "needs": needs,
        "headline": "\n".join(headline),
        "files_tab": f"{config.upstream_pr_url(cfg.upstream_repo, pr.number, pr.url)}/files",
        "ci": {"state": pr.rollup_state, "real_ci": real, "outdated_query": pr.ci_outdated_query},
        "mergeable": pr.mergeable,
        "merge_state": pr.merge_state,
        "stack": stack,
        "backport": crit.is_backport(pr.base),
        "sources_to_read": sources,
        "section_anchors": crit.anchors,
        "slop": slop_result,
        "security_disclosure": security,
        "ai_disclosure": ai,
        "images_to_judge": scans.images(added),
        "candidate_findings": findings,
        "dependency_update": dependency_update,
        "outdated_threads": outdated,
        "docs": docs,
    }


def _git_show(checkout: Path, rev: str, path: str) -> str:
    """A file at `rev`, or "" where it does not exist there (a lockfile the PR adds or deletes)."""
    done = subprocess.run(
        ["git", "-C", str(checkout), "show", f"{rev}:{path}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout if done.returncode == 0 else ""


def _dependency_update(args: argparse.Namespace) -> dict[str, Any]:
    saved: Path = args.saved_dir
    n = args.pr
    pr_path = _file(saved, f"cr-pr-{n}.json")
    diff_path = _file(saved, f"diff-{n}.patch")
    needs = []
    if pr_path is None:
        needs.append(_need("gql-cr-pr", [str(n)], f"cr-pr-{n}.json", "the PR in full"))
    if diff_path is None:
        needs.append(_need("pr-diff", [str(n)], f"diff-{n}.patch", "the unified diff"))
    if pr_path is None or diff_path is None:
        return {"pr": n, "needs": needs}
    pr = data.load_pr(pr_path)
    files = difflib.parse(diff_path.read_text(encoding="utf-8", errors="replace"))
    head = args.head or pr.head_sha
    merge_base = subprocess.run(
        ["git", "-C", str(args.checkout), "merge-base", args.base, head],
        capture_output=True,
        text=True,
        check=False,
    )
    if merge_base.returncode != 0:
        return {
            "pr": n,
            "error": f"cannot find the merge base of {args.base} and {head} in {args.checkout}: "
            f"fetch the PR head first ({merge_base.stderr.strip()})",
        }
    base = merge_base.stdout.strip()
    lockfiles = {
        f.path: (_git_show(args.checkout, base, f.old_path or f.path), _git_show(args.checkout, head, f.path))
        for f in files
        if lockdiff.lockfile_kind(f.path)
    }
    licences = json.loads(args.licences.read_text(encoding="utf-8")) if args.licences else {}
    try:
        policy = licence_policy.resolve(args.project_root, args.config_dir, args.licence_policy)
    except (OSError, ValueError) as exc:
        return {"pr": n, "error": f"cannot read the licence policy: {exc}"}
    result = lockdiff.assess(
        lockfiles,
        title=pr.title,
        body=pr.body,
        licences=licences.get("licences", licences),
        opened=pr.created,
        cooldown_days=args.cooldown_days,
        policy=policy,
    )
    result["findings"] += lockdiff.action_pin_findings(files)
    result.update({"pr": n, "head_sha": head, "base_sha": base, "bot": people.is_bot(pr.author)})
    if result["ask_licence_policy"]:
        result["next_policy"] = (
            "no licence policy is configured and the organization sets none: look for licence rules the "
            "repository documents, else ask the maintainer which rules apply; write the answer to a policy "
            "file and run this command again with --licence-policy <file> (see "
            "classifications/dependency-update.md#which-licence-rules-apply)"
        )
    if result["needs_licences"]:
        result["next"] = (
            "run `code-review pypi-licences --needs <this output> --out <licences file>`, "
            "then this command again with --licences <licences file>"
        )
    return result


def _pypi_licences(args: argparse.Namespace) -> dict[str, Any]:
    wanted = json.loads(args.needs.read_text(encoding="utf-8")).get("needs_licences") or []
    have = json.loads(args.out.read_text(encoding="utf-8")) if args.out.exists() else {}
    known = have.get("licences", {})
    fetched = pypi_licences.fetch([w for w in wanted if f"{w['package']}@{w['version']}" not in known])
    known.update(fetched["licences"])
    args.out.write_text(json.dumps({"licences": known}, indent=2, sort_keys=True), encoding="utf-8")
    return {"out": str(args.out), "fetched": len(fetched["licences"]), "errors": fetched["errors"]}


def _doc_name(category: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", category.lower().split(" (")[0]).strip("-")


CURATED_JSON_SUFFIX = ".curated.json"
CURATED_KEEP_SUFFIX = ".curated.keep"


def _check_envelope(envelope: dict[str, Any], source: Path, pr_number: int | None) -> str | None:
    """Return why a curated envelope may not be used for `source`, or None when it may."""
    if envelope.get("invalidated"):
        return "curated findings envelope is marked invalidated"
    if pr_number is not None and envelope.get("pr") != pr_number:
        return f"curated findings envelope PR mismatch (envelope has PR {envelope.get('pr')}, expected {pr_number})"
    if not source.is_file():
        return f"curated findings envelope has no source findings file at {source}"
    if envelope.get("source_sha256") != hashlib.sha256(source.read_bytes()).hexdigest():
        return "curated findings envelope source hash mismatch"
    if not isinstance(envelope.get("findings"), list):
        return "curated findings envelope has no findings list"
    return None


def _resolve_findings(
    path: Path | str | None, pr_number: int | None = None
) -> tuple[list[dict[str, Any]], Path | None]:
    """Load the findings, preferring a valid `<file>.curated.json`; also return the curated file used."""
    if not path:
        return [], None
    p = Path(path)
    if not p.exists():
        raise SystemExit(f"pr-management: findings file not found: {p}")

    raw = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        # A curated envelope passed directly: it must pass every check, or the run stops.
        if not p.name.endswith(CURATED_JSON_SUFFIX):
            raise SystemExit(
                f"pr-management: {p} is an object, not a findings list or a {CURATED_JSON_SUFFIX} envelope"
            )
        source = p.with_name(p.name[: -len(CURATED_JSON_SUFFIX)])
        reason = _check_envelope(raw, source, pr_number)
        if reason:
            raise SystemExit(f"pr-management: {reason}")
        return raw["findings"], p

    if isinstance(raw, list):
        curated_path = p.with_name(p.name + CURATED_JSON_SUFFIX)
        if curated_path.is_file():
            try:
                curated_raw = json.loads(curated_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError, OSError, UnicodeDecodeError:
                # An unreadable, malformed, or inaccessible sidecar falls back to the raw findings.
                return raw, None
            if isinstance(curated_raw, dict) and _check_envelope(curated_raw, p, pr_number) is None:
                return curated_raw["findings"], curated_path
        return raw, None
    return [], None


def _load_findings(path: Path | str | None, pr_number: int | None = None) -> list[dict[str, Any]]:
    return _resolve_findings(path, pr_number)[0]


def _curated_keep(curated_path: Path | None) -> str:
    """The keep answer saved beside a curated envelope that passed validation, else `A`."""
    if curated_path is None:
        return "A"
    keep_path = curated_path.with_name(curated_path.name[: -len(CURATED_JSON_SUFFIX)] + CURATED_KEEP_SUFFIX)
    try:
        answer = keep_path.read_text(encoding="utf-8").strip() if keep_path.is_file() else ""
    except OSError, UnicodeDecodeError:
        answer = ""
    return answer if answer and answer != "INVALIDATED" else "A"


def _disposition(args: argparse.Namespace, cfg: config.Config) -> dict[str, Any]:
    pr = data.load_pr(args.saved_dir / f"cr-pr-{args.pr}.json")
    findings = _load_findings(args.findings, pr_number=args.pr)
    result = _decide(args, cfg, pr, findings, args.viewer)
    result["docs"] = [
        f"classifications/disposition-{result['disposition'].lower().replace('_', '-')}.md",
        f"classifications/footer-{result['footer']}.md",
    ]
    if result["fixup"]["eligible"]:
        result["docs"].append("classifications/disposition-fixup.md")
    if result["auto_merge"]["eligible"]:
        result["docs"].append("classifications/disposition-auto-merge.md")
    return result


def _decide(
    args: argparse.Namespace, cfg: config.Config, pr: data.PR, findings: list[dict[str, Any]], viewer: str
) -> dict[str, Any]:
    """The Step 6 gate decision; `render --auto-merge` re-runs it so the two cannot disagree."""
    if pr.viewer and pr.viewer.lower() != viewer.lower():
        raise SystemExit(f"pr-management: --viewer {viewer!r} is not the saved read's viewer")
    permission = _permission(args, pr)
    outdated = {t["id"]: t for t in data.outdated_threads(pr)}
    for thread_id in args.addressed_thread:
        if thread_id not in outdated:
            raise SystemExit(
                f"pr-management: {thread_id!r} is not an unresolved outdated thread on PR {args.pr}"
            )
    resolve_first = [
        {k: v for k, v in outdated[i].items() if not k.endswith("_untrusted")}
        for i in dict.fromkeys(args.addressed_thread)
    ]
    # Shared by both picks below, so a new gate input cannot reach only one of them.
    pick_kwargs: dict[str, Any] = {
        "ci_state": pr.rollup_state,
        "real_ci": selectors.real_ci(pr, cfg),
        "unresolved_threads": pr.unresolved_threads - len(resolve_first),
        "threads_read": len(pr.thread_details),
        "threads_total": pr.threads_total,
        "other_changes_requested": disposition.other_changes_requested(list(pr.reviews), viewer, pr.author),
        "unanswered_question": args.unanswered_question,
        "ci_diff_caused": args.ci_diff_caused,
        "mergeable": pr.mergeable,
        "merge_state": pr.merge_state,
        "permission": permission,
        "head_pushable": args.head_pushable,
        "resolve_first": resolve_first,
        "auto_merge_allowed": pr.auto_merge_allowed,
        "viewer_can_enable_auto_merge": pr.viewer_can_enable_auto_merge,
        "auto_merge_enabled": pr.auto_merge_enabled,
        "self_authored": viewer.lower() == pr.author.lower(),
        "merge_method": pr.default_merge_method,
        "pending_not_required": pr.pending_not_required,
        "viewer_known": bool(pr.viewer),
        "ci_outdated_query": pr.ci_outdated_query,
    }
    # Would the disposition approve without the secondary CI check?
    tentative = disposition.pick(findings, **pick_kwargs)

    needs: list[dict[str, Any]] = []
    secondary_ci_verified = True
    secondary_ci_reason = None
    if tentative["disposition"] == "APPROVE" or tentative.get("fixup", {}).get("eligible"):
        check_runs_path = _file(args.saved_dir, f"check-runs-{pr.head_sha}.json")
        if check_runs_path is None:
            needs.append(
                _need(
                    "check-runs",
                    [pr.head_sha],
                    f"check-runs-{pr.head_sha}.json",
                    "secondary confirmation of real CI on head commit",
                )
            )
            # Fail closed until the read is saved: `render --auto-merge` checks the
            # decision, not `needs`, so a missing read must not leave APPROVE standing.
            secondary_ci_verified = False
            secondary_ci_reason = (
                f"check runs for head commit {pr.head_sha[:8]} are not read yet — save them, then re-run"
            )
        else:
            try:
                check_runs_data = json.loads(check_runs_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError, OSError:
                check_runs_data = None
            if check_runs_data is None or not shared_ci.check_runs_have_real_ci(check_runs_data, cfg):
                secondary_ci_verified = False
                secondary_ci_reason = f"secondary CI confirmation failed — no real CI check runs recorded for head commit {pr.head_sha[:8]}"

    result = disposition.pick(
        findings,
        **pick_kwargs,
        secondary_ci_verified=secondary_ci_verified,
        secondary_ci_reason=secondary_ci_reason,
    )
    result["needs"] = needs
    return result


def _reviewers(args: argparse.Namespace, cfg: config.Config) -> dict[str, Any]:
    saved: Path = args.saved_dir
    pr = data.load_pr(saved / f"cr-pr-{args.pr}.json")
    rules, _ = _codeowners(saved)
    needs = _codeowners_needs(saved, args.no_codeowners)
    detail = sorted(
        pr.file_details, key=lambda f: -(int(f.get("additions") or 0) + int(f.get("deletions") or 0))
    )
    top = [str(f.get("path")) for f in detail[:3]] or list(pr.files[:3])
    path_commits = {}
    for path in top:
        if path.startswith("."):
            continue  # the path validator refuses a leading dot
        saved_commits = data.load_json(_file(saved, f"path-commits-{data.slug(path)}.json"))
        if saved_commits is None:
            needs.append(
                _need("cr-path-commits", [path], f"path-commits-{data.slug(path)}.json", "recent authors")
            )
        else:
            path_commits[path] = saved_commits
    prior: list[str] = []
    for path, commits in path_commits.items():
        for commit in commits[:2]:
            pulls = data.load_json(_file(saved, f"commit-pulls-{str(commit.get('sha'))[:12]}.json"))
            if pulls is None and args.prior_reviews:
                needs.append(
                    _need(
                        "cr-commit-pulls",
                        [str(commit.get("sha"))],
                        f"commit-pulls-{str(commit.get('sha'))[:12]}.json",
                        f"prior PRs on {path}",
                    )
                )
            for pull in pulls or []:
                number = str(pull.get("number"))
                if not _PR.match(number):
                    continue
                reviews = data.load_json(_file(saved, f"reviews-{number}.json"))
                if reviews is None:
                    needs.append(
                        _need("pr-reviews", [number], f"reviews-{number}.json", f"who reviewed #{number}")
                    )
                    continue
                prior += [
                    str((r.get("user") or {}).get("login"))
                    for r in reviews
                    if (r.get("user") or {}).get("login")
                ]
    exclude = {pr.author, args.viewer, *pr.requested_users, *(r.author for r in pr.reviews)}
    committers = set(data.load_lines(_file(saved, "committers.txt")))
    team_slug = cfg.committers_team_slug
    if team_slug:
        roster = _file(saved, f"team-{team_slug}.txt")
        if roster is None:
            needs.append(
                _need("team-members", [team_slug], f"team-{team_slug}.txt", "who the committers are")
            )
        committers |= set(data.load_lines(roster))
    result = reviewers.suggest(
        paths=list(pr.files),
        rules=rules,
        path_commits=path_commits,
        prior_reviewers=prior,
        exclude=exclude,
        committers=committers,
        now=_now(args.now),
    )
    result["needs"] = needs
    return result


def _command_repo(args: argparse.Namespace, cfg: config.Config) -> str:
    repo: str | None = cfg.upstream_repo if args.repo is None else args.repo
    if repo is None or not selectors.valid_repo(repo):
        raise SystemExit(
            "pr-management: invalid target repository (expected owner/name in --repo or upstream_repo)"
        )
    if not _PR.fullmatch(str(args.pr)):
        raise SystemExit("pr-management: invalid PR number for a command")
    return repo


def _project_label(args: argparse.Namespace, cfg: config.Config, repo: str) -> tuple[str, list[str]]:
    """The name the footer gives the project, and a warning when `project.md` did not supply it."""
    if cfg.project_name:
        return cfg.project_name, []
    name = repo.split("/")[-1].removeprefix("incubator-")
    label = name[:1].upper() + name[1:]
    found = cfg.sources.get("project.md")
    if found is None:
        where = f"project.md was not found under {(args.config_dir or args.project_root).resolve()}"
        fix = "Run from the adopter's repository root, or pass --project-root or --config-dir."
    else:
        where = f"{found} sets no project_name"
        fix = "Set project_name there."
    return label, [f"{where}; the footer names the project {label!r} after {repo}. {fix}"]


def _load_target_pr(path: Path, repo: str, number: int) -> data.PR:
    try:
        return data.load_pr(path, expected_target=(repo, number))
    except ValueError as exc:
        raise SystemExit(f"pr-management: {exc}") from exc


def _render(args: argparse.Namespace, cfg: config.Config) -> dict[str, Any]:
    repo = _command_repo(args, cfg)
    saved: Path = args.saved_dir
    pr = _load_target_pr(saved / f"cr-pr-{args.pr}.json", repo, args.pr)
    files = difflib.parse((saved / f"diff-{args.pr}.patch").read_text(encoding="utf-8", errors="replace"))
    findings, curated_path = _resolve_findings(args.findings, pr_number=args.pr)
    summary = Path(args.summary).read_text(encoding="utf-8").strip()
    anchored = [f for f in findings if f.get("line")]
    keep = _curated_keep(curated_path) if args.keep == "curated" else (args.keep or "A")
    picked = review_body.pick(keep, len(anchored)) if args.inline == "on" else {"keep": []}
    inline = review_body.inline_comments(findings, picked["keep"], files)
    kept = [k for k in picked["keep"] if k not in {u["index"] for u in inline["unanchorable"]}]
    variant = disposition.footer_variant(args.disposition, _permission(args, pr))
    project, warnings = _project_label(args, cfg, repo)
    footer_text = review_body.footer(variant, project, cfg.contributing_docs_url)
    suggested = (
        json.loads(Path(args.reviewers).read_text(encoding="utf-8")).get("suggestions")
        if args.reviewers
        else []
    )
    conflict = None
    if pr.mergeable == "CONFLICTING" or pr.merge_state == "DIRTY":
        conflict = (
            f"The branch currently conflicts with `{pr.base}` and needs a rebase before this can merge."
        )
    elif pr.mergeable == "UNKNOWN":
        conflict = "GitHub has not yet computed whether this branch merges cleanly with its base."
    text = review_body.compose(
        summary=summary,
        findings=findings,
        inline_kept=kept,
        footer_text=footer_text,
        reviewers=suggested,
        conflict_note=conflict,
    )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    body_file = args.out_dir / f"review-body-{args.pr}.md"
    body_file.write_text(text + "\n", encoding="utf-8")
    check = review_body.verify_footer(text, variant, project)
    # Every review, with or without inline threads, goes through the REST endpoint: its path names
    # the repository, which the public-surface scrub needs to recognise the framework's own repo.
    payload_file = args.out_dir / f"review-payload-{args.pr}.json"
    payload_file.write_text(
        review_body.review_payload(
            pr.head_sha if _SHA.fullmatch(pr.head_sha or "") else None,
            args.disposition,
            text,
            inline["threads"],
        ),
        encoding="utf-8",
    )
    command = shlex.join(
        ["gh", "api", f"repos/{repo}/pulls/{args.pr}/reviews", "-X", "POST", "--input", str(payload_file)]
    )
    verify = shlex.join(["gh", "api", f"repos/{repo}/pulls/{args.pr}/reviews"])
    auto_merge_command = None
    if args.auto_merge:
        if args.disposition != "APPROVE":
            raise SystemExit("pr-management: --auto-merge only follows an APPROVE")
        # Same viewer source as `disposition`, and fail closed when it is unknown or disagrees with the read.
        if not args.viewer:
            raise SystemExit("pr-management: --auto-merge needs --viewer")
        if not pr.viewer:
            raise SystemExit("pr-management: the saved gql-cr-pr read has no viewer; refresh it")
        if pr.viewer.lower() != args.viewer.lower():
            raise SystemExit(f"pr-management: --viewer {args.viewer!r} is not the saved read's viewer")
        decision = _decide(
            args,
            cfg,
            pr,
            findings,
            args.viewer,
        )
        if not decision["auto_merge"]["eligible"]:
            raise SystemExit(
                "pr-management: auto-merge is not available on this PR: " + decision["auto_merge"]["reason"]
            )
        if not _SHA.fullmatch(pr.head_sha):
            raise SystemExit("pr-management: the saved read has no full head SHA to pin the merge to")
        auto_merge_command = shlex.join(
            [
                "gh",
                "pr",
                "merge",
                str(args.pr),
                "--repo",
                repo,
                "--auto",
                f"--{decision['auto_merge']['method'].lower()}",
                "--match-head-commit",
                pr.head_sha,
            ]
        )
    return {
        "pr": args.pr,
        "disposition": args.disposition,
        "footer": variant,
        "footer_verified": check["footer_present"],
        "warnings": warnings,
        "body_file": str(body_file),
        "payload_file": str(payload_file),
        "inline_threads": len(inline["threads"]),
        "unanchorable": inline["unanchorable"],
        "post_command": command,
        "auto_merge_command": auto_merge_command,
        "verify_command": verify,
        "verify_note": "Never re-run the post, whatever it printed: count the viewer's reviews instead.",
        "preview": text.splitlines()[:40],
        "docs": ["posting.md"],
    }


def _guard(args: argparse.Namespace) -> dict[str, Any]:
    liveness = _file(args.saved_dir, f"liveness-{args.pr}.json")
    if liveness is None:
        return {
            "pr": args.pr,
            "proceed": False,
            "needs": [
                _need("gql-pr-liveness", [str(args.pr)], f"liveness-{args.pr}.json", "the SHA recheck")
            ],
        }
    live = triage_guards.load_liveness(liveness)
    pr_path = _file(args.saved_dir, f"cr-pr-{args.pr}.json")
    author = data.load_pr(pr_path).author if pr_path else None
    if author and author.lower() == args.viewer.lower():
        return {"pr": args.pr, "proceed": False, "reason": "self-authored: GitHub refuses a self-review"}
    head = live.get("head_sha") or ""
    if head and not head.startswith(args.head) and not args.head.startswith(head):
        return {
            "pr": args.pr,
            "proceed": False,
            "reason": f"new commits since the draft ({args.head[:8]} → {head[:8]})",
            "choices": ["refresh", "post-anyway", "body-only-now", "skip"],
            "inline_positions_stale": True,
        }
    return {"pr": args.pr, "proceed": True}


def _slop_comment(args: argparse.Namespace, cfg: config.Config) -> dict[str, Any]:
    repo = _command_repo(args, cfg)
    pr_path = _file(args.saved_dir, f"cr-pr-{args.pr}.json") if args.saved_dir else None
    pr = _load_target_pr(pr_path, repo, args.pr) if pr_path else None
    issues = [
        line.strip() for line in Path(args.issues).read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    project, warnings = _project_label(args, cfg, repo)
    text = review_body.template("slop-warning").replace("<PROJECT>", project)
    text = text.replace("<issues>", "\n".join(i if i.startswith("- ") else f"- {i}" for i in issues))
    text = text.replace("<upstream_contributing_docs_url>", cfg.contributing_docs_url or "CONTRIBUTING.md")
    text = text.replace(
        "<footer>",
        review_body.footer(
            disposition.footer_variant("COMMENT", _permission(args, pr)), project, cfg.contributing_docs_url
        ),
    )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    path = args.out_dir / f"slop-warning-{args.pr}.md"
    path.write_text(text, encoding="utf-8")
    return {
        "body_file": str(path),
        "comment_command": shlex.join(
            ["gh", "pr", "comment", str(args.pr), "--repo", repo, "--body-file", str(path)]
        ),
        "close_commands": [
            shlex.join(["gh", "pr", "close", str(args.pr), "--repo", repo]),
            shlex.join(
                [
                    "gh",
                    "api",
                    "--method",
                    "PUT",
                    f"repos/{repo}/issues/{args.pr}/lock",
                    "--field",
                    "lock_reason=off-topic",
                ]
            ),
        ],
        "report_hint": f"Optional, only for genuine spam: https://github.com/{repo}/pull/{args.pr} "
        "→ … menu → Report content.",
        "preview": text.splitlines()[:30],
        "warnings": warnings,
    }


def add_parsers(sub: Any) -> None:
    family = sub.add_parser(FAMILY, help="pr-management-code-review")
    commands = family.add_subparsers(dest="command", required=True)

    res = commands.add_parser("resolve", help="parse the selector arguments")
    res.add_argument("selector", nargs="*")

    que = commands.add_parser("queue", help="Step 1: the working list with match-reason chips")
    que.add_argument("--saved-dir", type=Path, required=True)
    que.add_argument("--viewer", required=True)
    que.add_argument("--now", default=None)
    _no_codeowners_arg(que)
    que.add_argument("selector", nargs="*")

    ctx = commands.add_parser("context", help="Steps 1-4: headline, sources, slop, scans for one PR")
    ctx.add_argument("--saved-dir", type=Path, required=True)
    ctx.add_argument("--pr", type=int, required=True)
    ctx.add_argument(
        "--repo-root", type=Path, default=Path.cwd(), help="the local checkout, for AGENTS.md discovery"
    )
    ctx.add_argument(
        "--in-release", nargs="*", default=[], help="added artifacts the agent confirmed ship in a release"
    )

    slo = commands.add_parser("slop-outcome", help="the threshold table over the confirmed signals")
    slo.add_argument("--fired", default="", help="comma-separated signal ids, e.g. H1,H3,S2")

    dep = commands.add_parser("deps", help="classify a dependency constraint ledger")
    dep.add_argument("--ledger", type=Path, required=True)

    upd = commands.add_parser(
        "dependency-update", help="a dependency PR's full changeset, licences and supply-chain flags"
    )
    upd.add_argument("--saved-dir", type=Path, required=True)
    upd.add_argument("--pr", type=int, required=True)
    upd.add_argument(
        "--checkout", type=Path, required=True, help="a checkout holding the base and head commits"
    )
    upd.add_argument("--base", required=True, help="the base branch ref, e.g. upstream/main")
    upd.add_argument("--head", default=None, help="the head commit (default: the saved read's head SHA)")
    upd.add_argument("--licences", type=Path, default=None, help="the pypi-licences output")
    upd.add_argument("--cooldown-days", type=int, default=lockdiff.DEFAULT_COOLDOWN_DAYS)
    upd.add_argument(
        "--licence-policy",
        default=None,
        help="asf, none, or a file with the maintainer's answer (default: the configured policy, "
        "else the organization's, else none)",
    )

    pyl = commands.add_parser(
        "pypi-licences", help="read the licences dependency-update still needs from PyPI"
    )
    pyl.add_argument(
        "--needs", type=Path, required=True, help="dependency-update output (its needs_licences)"
    )
    pyl.add_argument("--out", type=Path, required=True, help="the licences file, merged with what it holds")

    dis = commands.add_parser("disposition", help="Step 6: the auto-pick and the footer variant")
    dis.add_argument("--saved-dir", type=Path, required=True)
    dis.add_argument("--pr", type=int, required=True)
    dis.add_argument("--viewer", required=True)
    dis.add_argument("--findings", default=None, help="the findings JSON (Step 4 shape)")
    dis.add_argument("--permission", type=_permission_arg, default=None)
    dis.add_argument("--unanswered-question", action="store_true")
    dis.add_argument("--ci-diff-caused", action="store_true")
    dis.add_argument(
        "--addressed-thread",
        action="append",
        default=[],
        metavar="ID",
        help="an outdated thread from `context` that the current code addresses (repeatable)",
    )
    dis.add_argument(
        "--head-pushable",
        action="store_true",
        help="the viewer can push to the PR head (maintainerCanModify, or a branch in the base repository)",
    )

    rev = commands.add_parser("reviewers", help="Step 4.5: grounded reviewer suggestions")
    rev.add_argument("--saved-dir", type=Path, required=True)
    rev.add_argument("--pr", type=int, required=True)
    rev.add_argument("--viewer", required=True)
    rev.add_argument(
        "--prior-reviews", action="store_true", help="also ask for reviewers of prior merged PRs"
    )
    rev.add_argument("--now", default=None)
    _no_codeowners_arg(rev)

    ren = commands.add_parser("render", help="Steps 7a-7b: the body, the inline threads, the post command")
    ren.add_argument("--saved-dir", type=Path, required=True)
    ren.add_argument("--pr", type=int, required=True)
    ren.add_argument(
        "--repo", metavar="OWNER/NAME", help="target repository (default: project.md upstream_repo)"
    )
    ren.add_argument("--findings", required=True)
    ren.add_argument("--summary", required=True, help="a file holding the one-sentence summary line")
    ren.add_argument("--disposition", choices=("APPROVE", "REQUEST_CHANGES", "COMMENT"), required=True)
    ren.add_argument("--out-dir", type=Path, required=True)
    ren.add_argument(
        "--keep",
        default=None,
        help="the inline picker's answer (A, N, 1,3, -2), or `curated` for the curated keep answer when the curated findings were used",
    )
    ren.add_argument("--inline", choices=("on", "off"), default="on")
    ren.add_argument("--reviewers", default=None, help="the reviewers command's output")
    ren.add_argument("--permission", type=_permission_arg, default=None)
    ren.add_argument(
        "--auto-merge",
        action="store_true",
        help="also emit the command that enables auto-merge after the APPROVE posts; "
        "re-runs the disposition gates, so it takes the same flags",
    )
    ren.add_argument("--viewer", default=None, help="required with --auto-merge")
    ren.add_argument("--unanswered-question", action="store_true")
    ren.add_argument("--ci-diff-caused", action="store_true")
    ren.add_argument("--addressed-thread", action="append", default=[], metavar="ID")
    ren.add_argument("--head-pushable", action="store_true")

    pic = commands.add_parser("pick", help="read the inline picker's answer")
    pic.add_argument("--spec", required=True)
    pic.add_argument("--count", type=int, required=True)

    men = commands.add_parser("mention-scan", help="live @-mentions outside code")
    mentions.add_flag(men)
    men.add_argument("--body", type=Path, required=True)

    ver = commands.add_parser("verify-footer", help="Golden rule 5: the verbatim footer is present")
    ver.add_argument("--body", type=Path, required=True)
    ver.add_argument("--variant", default=None)
    ver.add_argument(
        "--project",
        default=None,
        help="the project name the footer must carry (default: project.md project_name; unset: any one name)",
    )

    rel = commands.add_parser(
        "release-runs", help="workflow runs held in action_required at the PR head, and how to release them"
    )
    rel.add_argument("--saved-dir", type=Path, required=True)
    rel.add_argument("--pr", type=int, required=True)
    rel.add_argument("--head", required=True, help="the full head SHA (after any push)")
    rel.add_argument("--viewer", required=True)
    rel.add_argument(
        "--reviewed-head",
        default=None,
        help="the head the review approved, when --head is the viewer's fixup commit on top of it",
    )

    rres = commands.add_parser("release-result", help="what one release attempt means, and the next op")
    rres.add_argument("--op", choices=(runs.APPROVE_OP, runs.RERUN_OP), required=True)
    rres.add_argument("--exit-code", type=int, required=True)
    rres.add_argument("--output-file", type=Path, required=True, help="the attempt's combined output")

    grd = commands.add_parser("guard", help="Step 8: SHA recheck and self-review guard")
    grd.add_argument("--saved-dir", type=Path, required=True)
    grd.add_argument("--pr", type=int, required=True)
    grd.add_argument("--head", required=True)
    grd.add_argument("--viewer", required=True)

    slc = commands.add_parser("slop-comment", help="the [C] warning body and the [X] close commands")
    slc.add_argument("--pr", type=int, required=True)
    slc.add_argument(
        "--repo", metavar="OWNER/NAME", help="target repository (default: project.md upstream_repo)"
    )
    slc.add_argument("--issues", required=True, help="one plain-English issue per line")
    slc.add_argument("--out-dir", type=Path, required=True)
    slc.add_argument("--permission", type=_permission_arg, default=None)
    slc.add_argument(
        "--saved-dir",
        type=Path,
        default=None,
        help="the saved reads: the viewer's role comes from permission.txt or the PR read when --permission is absent",
    )

    ses = commands.add_parser("session", help="the session ledger and the Step 3 summary")
    ses_sub = ses.add_subparsers(dest="session_command", required=True)
    rec = ses_sub.add_parser("record")
    rec.add_argument("--session", type=Path, required=True)
    rec.add_argument("--pr", type=int, required=True)
    rec.add_argument("--outcome", required=True, choices=session.OUTCOMES)
    rec.add_argument("--reason", default=None)
    rec.add_argument("--adversarial", choices=("yes", "no"), default=None)
    rec.add_argument("--calls", type=int, default=session.CALLS_PER_PR)
    rec.add_argument("--now", default=None)
    summ = ses_sub.add_parser("summary")
    summ.add_argument("--session", type=Path, required=True)
    summ.add_argument("--untouched", type=int, default=0)
    summ.add_argument("--now", default=None)


def dispatch(args: argparse.Namespace) -> dict[str, Any]:
    cfg = mentions.apply_flag(config.load(args.project_root, args.config_dir), args)
    command = args.command
    if command == "resolve":
        try:
            return {"selector": selectors.parse(args.selector).as_dict()}
        except selectors.SelectorError as exc:
            return {"error": str(exc)}
    if command == "queue":
        try:
            return _queue(args, cfg)
        except selectors.SelectorError as exc:
            return {"error": str(exc)}
    if command == "context":
        return _context(args, cfg)
    if command == "slop-outcome":
        fired = [f.strip() for f in args.fired.split(",") if f.strip()]
        return {
            "fired": fired,
            "outcome": slop.outcome(fired),
            "docs": [f"classifications/slop-{slop.outcome(fired)}.md"]
            if slop.outcome(fired) != "silent"
            else [],
        }
    if command == "deps":
        ledger = json.loads(args.ledger.read_text(encoding="utf-8"))
        ledgers = ledger if isinstance(ledger, list) else [ledger]
        return {"packages": [deps.classify(item) for item in ledgers]}
    if command == "dependency-update":
        return _dependency_update(args)
    if command == "pypi-licences":
        return _pypi_licences(args)
    if command == "disposition":
        return _disposition(args, cfg)
    if command == "reviewers":
        return _reviewers(args, cfg)
    if command == "render":
        return _render(args, cfg)
    if command == "pick":
        return review_body.pick(args.spec, args.count)
    if command == "mention-scan":
        hits = review_body.mention_scan(args.body.read_text(encoding="utf-8"), mentions.allowed(cfg))
        return {"live_handles": [h["handle"] for h in hits], "prompt_shown": bool(hits), "hits": hits}
    if command == "verify-footer":
        return review_body.verify_footer(
            args.body.read_text(encoding="utf-8"), args.variant, args.project or cfg.project_name
        )
    if command == "release-runs":
        return _release_runs(args)
    if command == "release-result":
        return runs.release_result(args.op, args.exit_code, args.output_file.read_text(encoding="utf-8"))
    if command == "guard":
        return _guard(args)
    if command == "slop-comment":
        return _slop_comment(args, cfg)
    now = _now(getattr(args, "now", None))
    if args.session_command == "record":
        adversarial = None if args.adversarial is None else args.adversarial == "yes"
        return session.record(
            args.session,
            pr=args.pr,
            outcome=args.outcome,
            reason=args.reason,
            adversarial=adversarial,
            calls=args.calls,
            now=now,
        )
    return session.summary(args.session, untouched=args.untouched, now=now)
