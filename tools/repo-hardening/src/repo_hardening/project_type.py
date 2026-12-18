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

"""Infer what kind of project a repository is, and the target level that suits it.

``repo-hardening-project-type`` reads the repository's workflows, its git
history and, when given, the ``repo_health.hardening`` configuration.  It
prints the project type it infers, the evidence behind it and the target
level the type suggests.  The maintainer confirms or corrects the type;
the recorded ``project_type`` (and an explicit ``target_level``) always
win over the inference.

The types, from the most to the least exposed; the answer is the first
one the evidence supports:

* ``infrastructure``: CI logs in to a cloud account, a cloud provider is
  configured for the audit, or jobs run on self-hosted runners;
* ``publishing``: CI publishes packages, images or release assets;
* ``active``: the project committed or tagged a release recently, or
  several people commit to it;
* ``quiet``: none of the above.

Read-only.  Standard library only, apart from the shared YAML subset.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from repo_hardening import LEVEL_MEANING, LEVELS
from repo_hardening.repo_files import (
    Repo,
    action_name,
    all_steps,
    as_list,
    load_actions,
    load_workflows,
    run_of,
    step_line,
    uses_of,
    uses_path,
    with_of,
)

TYPES = ("quiet", "active", "publishing", "infrastructure")

#: The target level each type suggests: the project handles every applicable measure up to it.
TARGET_LEVEL = {"quiet": 2, "active": 3, "publishing": 4, "infrastructure": 4}

#: What each type means, in one line, for the maintainer choosing it.
TYPE_MEANING = {
    "quiet": "few changes and releases; CI builds and tests but publishes nothing",
    "active": "regular commits or releases, or several people committing",
    "publishing": "CI publishes packages, images or release assets",
    "infrastructure": "CI reaches cloud accounts or runs on self-hosted runners",
}

#: Actions whose use means CI logs in to a cloud account.
CLOUD_ACTIONS = frozenset(
    {
        "aws-actions/configure-aws-credentials",
        "google-github-actions/auth",
        "azure/login",
    }
)

#: Actions whose use means CI publishes something.
PUBLISH_ACTIONS = frozenset(
    {
        "pypa/gh-action-pypi-publish",
        "softprops/action-gh-release",
        "ncipollo/release-action",
        "goreleaser/goreleaser-action",
        "jreleaser/release-action",
        "js-devtools/npm-publish",
        "helm/chart-releaser-action",
    }
)

#: Commands in ``run:`` steps that publish.
PUBLISH_COMMANDS = re.compile(
    r"\b(twine\s+upload|npm\s+publish|yarn\s+npm\s+publish|pnpm\s+publish|cargo\s+publish|"
    r"mvnw?\b[^\n]*\bdeploy\b|gradlew?\b[^\n]*\bpublish|docker\s+push|helm\s+push|"
    r"gh\s+release\s+(create|upload)|uv\s+publish|poetry\s+publish|flit\s+publish|"
    r"gem\s+push|dotnet\s+nuget\s+push)"
)

#: Thresholds for ``active``, over the last year.
ACTIVE_COMMITS = 24
ACTIVE_AUTHORS = 3
WINDOW_DAYS = 365

#: Most evidence lines kept per signal.
MAX_EVIDENCE = 5


@dataclass
class Activity:
    """What the git history shows over the last year; ``known`` is false when it could not be read."""

    known: bool
    commits: int = 0
    authors: int = 0
    tags: int = 0
    reason: str = ""

    @property
    def active(self) -> bool:
        return self.commits >= ACTIVE_COMMITS or self.authors >= ACTIVE_AUTHORS or self.tags > 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "known": self.known,
            "commits_last_year": self.commits,
            "authors_last_year": self.authors,
            "tags_last_year": self.tags,
            "reason": self.reason,
        }


@dataclass
class Inference:
    """The inferred type, why, and what it suggests."""

    project_type: str
    signals: dict[str, list[str]] = field(default_factory=dict)
    activity: Activity | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def target_level(self) -> int:
        return TARGET_LEVEL[self.project_type]


def _git(root: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
    except OSError, subprocess.TimeoutExpired:
        return None
    return done.stdout if done.returncode == 0 else None


def read_activity(root: Path, now: datetime) -> Activity:
    """Commits, distinct authors and tags of the last year, from the local git history."""
    shallow = _git(root, "rev-parse", "--is-shallow-repository")
    if shallow is None:
        return Activity(known=False, reason="not a git checkout, or git is not available")
    if shallow.strip() == "true":
        return Activity(known=False, reason="the checkout is shallow, so the history is incomplete")
    since = (now - timedelta(days=WINDOW_DAYS)).strftime("%Y-%m-%d")
    log = _git(root, "log", f"--since={since}", "--format=%ae")
    tags = _git(root, "for-each-ref", "--format=%(creatordate:short)", "refs/tags")
    if log is None or tags is None:
        return Activity(known=False, reason="the git history could not be read")
    emails = [line.strip().lower() for line in log.splitlines() if line.strip()]
    recent_tags = [d for d in tags.split() if d >= since]
    return Activity(known=True, commits=len(emails), authors=len(set(emails)), tags=len(recent_tags))


def _runs_on_self_hosted(job: Any) -> bool:
    labels = [str(v).lower() for v in as_list(job.get("runs-on") if job is not None else None)]
    return "self-hosted" in labels


def workflow_signals(repo: Repo) -> dict[str, list[str]]:
    """Evidence of cloud access and of publishing, as ``file:line — what`` lines."""
    signals: dict[str, list[str]] = {"cloud": [], "self_hosted": [], "publishing": []}
    workflows = load_workflows(repo) + load_actions(repo)
    seen_jobs: set[tuple[str, str]] = set()
    for workflow, job_id, job, step in all_steps(workflows):
        if job is not None and (workflow.path, job_id) not in seen_jobs:
            seen_jobs.add((workflow.path, job_id))
            if _runs_on_self_hosted(job):
                signals["self_hosted"].append(
                    f"{workflow.where(workflow.job_line(job_id))} — job {job_id} runs on self-hosted"
                )
        uses = uses_of(step)
        name = action_name(uses)
        where = workflow.where(step_line(step))
        if name in CLOUD_ACTIONS:
            signals["cloud"].append(f"{where} — {uses_path(uses)}")
        if name in PUBLISH_ACTIONS:
            signals["publishing"].append(f"{where} — {uses_path(uses)}")
        elif name == "docker/build-push-action" and str(with_of(step).get("push", "")).lower() == "true":
            signals["publishing"].append(f"{where} — docker/build-push-action with push")
        match = PUBLISH_COMMANDS.search(run_of(step))
        if match:
            signals["publishing"].append(
                f"{workflow.where(step_line(step, 'run'))} — {' '.join(match.group(0).split())}"
            )
    return {key: values[:MAX_EVIDENCE] for key, values in signals.items()}


def configured_cloud(config: dict[str, Any] | None) -> list[str]:
    """Cloud providers the hardening configuration sets up, from ``repo-health-config hardening`` output."""
    cloud = ((config or {}).get("config") or {}).get("cloud") or {}
    return [name for name in ("aws", "gcp", "azure") if cloud.get(name)]


def infer(repo: Repo, activity: Activity, config: dict[str, Any] | None = None) -> Inference:
    """The most exposed type the evidence supports."""
    signals = workflow_signals(repo)
    providers = configured_cloud(config)
    if providers:
        signals["cloud"].append("repo-health-config.md — cloud providers configured: " + ", ".join(providers))
    notes: list[str] = []
    if signals["cloud"] or signals["self_hosted"]:
        kind = "infrastructure"
    elif signals["publishing"]:
        kind = "publishing"
    elif not activity.known:
        kind = "active"
        notes.append(f"activity unknown ({activity.reason}); assumed active rather than quiet")
    elif activity.active:
        kind = "active"
    else:
        kind = "quiet"
    return Inference(project_type=kind, signals=signals, activity=activity, notes=notes)


def guidance() -> dict[str, Any]:
    """The levels and types explained, for the maintainer choosing."""
    return {
        "levels": [
            {"priority": n, "name": name, "who": LEVEL_MEANING[name]}
            for n, name in enumerate(LEVELS, start=1)
        ],
        "types": [
            {"type": kind, "means": TYPE_MEANING[kind], "target_level": LEVELS[TARGET_LEVEL[kind] - 1]}
            for kind in TYPES
        ],
    }


def summary(inference: Inference, recorded: str | None) -> dict[str, Any]:
    """The JSON the command prints."""
    activity = inference.activity.as_dict() if inference.activity else None
    return {
        "ok": True,
        "project_type": inference.project_type,
        "means": TYPE_MEANING[inference.project_type],
        "target_level": LEVELS[inference.target_level - 1],
        "target_priority": inference.target_level,
        "signals": inference.signals,
        "activity": activity,
        "notes": inference.notes,
        "recorded": recorded,
        "differs_from_recorded": recorded is not None and recorded != inference.project_type,
        "guidance": guidance(),
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-hardening-project-type",
        description="Infer the project type (quiet, active, publishing, infrastructure) and the target level it suggests (read-only).",
    )
    parser.add_argument("--repo", type=Path, default=Path(), help="repository root (default: cwd)")
    parser.add_argument("--config", type=Path, help="saved output of `repo-health-config hardening`")
    parser.add_argument("--out", type=Path, help="also write the result to this file")
    parser.add_argument("--now", type=datetime.fromisoformat, help=argparse.SUPPRESS)
    return parser


def run(argv: list[str] | None = None) -> tuple[dict[str, Any], int]:
    args = _parser().parse_args(argv)
    now = args.now or datetime.now(UTC)
    config: dict[str, Any] | None = None
    if args.config is not None:
        try:
            config = json.loads(args.config.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return {"ok": False, "errors": [f"{args.config}: {exc}"]}, 1
        if not isinstance(config, dict) or not isinstance(config.get("config", {}), dict | None):
            return {
                "ok": False,
                "errors": [
                    f"{args.config}: expected the JSON object that `repo-health-config hardening` prints"
                ],
            }, 1
    root = args.repo.resolve()
    inference = infer(Repo(root), read_activity(root, now), config)
    recorded = ((config or {}).get("config") or {}).get("project_type")
    result = summary(inference, recorded if isinstance(recorded, str) else None)
    if args.out is not None:
        args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result, 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``repo-hardening-project-type``: the result as JSON on stdout."""
    result, code = run(argv)
    json.dump(result, sys.stdout if code == 0 else sys.stderr, indent=2, ensure_ascii=False)
    (sys.stdout if code == 0 else sys.stderr).write("\n")
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
