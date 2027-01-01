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
"""`pr-management code-review …` end to end, over saved reads."""

import argparse
import base64
import hashlib
import json
import shlex
from pathlib import Path
from typing import Any

import pytest

from pr_management import cli, config
from pr_management.code_review import body as review_body
from pr_management.code_review import cli as code_review_cli

from .builders import NOW, node, review, thread

REVIEW_REPOS = [
    pytest.param("acme/product", None, id="configured-repo"),
    pytest.param("acme/product-site", "acme/product-site", id="override"),
    pytest.param("Acme/Product-Site", "acme/product-site", id="different-case"),
]
INVALID_REPOS = [
    "",
    "acme-product",
    "acme/product/extra",
    "acme/..",
    "acme/.",
    "../product",
    "acme/product\n",
]

DIFF = """diff --git a/scheduler/job.py b/scheduler/job.py
--- a/scheduler/job.py
+++ b/scheduler/job.py
@@ -1,2 +1,3 @@
 a = 1
+b = 2
 c = 3
"""


def _run(capsys: pytest.CaptureFixture[str], *argv: str) -> dict[str, Any]:
    assert cli.main(list(argv)) == 0
    return json.loads(capsys.readouterr().out)


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "project.md").write_text(
        "| Key | Value |\n|---|---|\n| `upstream_repo` | `acme/product` |\n"
        "| `project_name` | `Apache Product` |\n"
        "| `upstream_contributing_docs_url` | `https://example.org/contrib` |\n"
    )
    (cfg / "pr-management-config.md").write_text(
        "| Key | Default | Notes |\n|---|---|---|\n| `real_ci_patterns` | `Tests` | x |\n"
    )
    return cfg


@pytest.fixture()
def saved(tmp_path: Path) -> Path:
    return _saved_reads(tmp_path, "acme/product")


def _saved_reads(tmp_path: Path, repo: str) -> Path:
    path = tmp_path / "saved"
    path.mkdir()
    page = {
        "data": {
            "repository": {
                "pullRequests": {
                    "nodes": [
                        node(7, repo=repo, requested=["alice"], files=["scheduler/job.py"]),
                        node(8, repo=repo, files=["docs/x.md"]),
                    ]
                }
            }
        }
    }
    (path / "cr-open.json").write_text(json.dumps([page]))
    owners = base64.b64encode(b"/scheduler/ @acme/core\n").decode()
    (path / "cr-codeowners-github.json").write_text(json.dumps(owners))
    (path / "team-core.txt").write_text("alice\nbob\n")
    (path / "viewer-commits.json").write_text(json.dumps([[]]))
    # Real CI on the fixture heads, so APPROVE paths pass the secondary head check.
    real_runs = json.dumps({"check_runs": [{"name": "Tests", "conclusion": "SUCCESS"}]})
    for head in ("abc1234def", "0123456789abcdef0123456789abcdef01234567"):
        (path / f"check-runs-{head}.json").write_text(real_runs)
    full = node(
        7, repo=repo, requested=["alice"], files=["scheduler/job.py"], reviews=[review("bob", "COMMENTED")]
    )
    (path / "cr-pr-7.json").write_text(
        json.dumps(
            {
                "data": {
                    "viewer": {"login": "alice"},
                    "repository": {"viewerPermission": "WRITE", "pullRequest": full},
                }
            }
        )
    )
    (path / "diff-7.patch").write_text(DIFF)
    (path / "cr-pr-template.json").write_text(json.dumps(base64.b64encode(b"## Summary\n").decode()))
    (path / "stack-7.json").write_text(json.dumps({"data": {"repository": {"pullRequest": {"stack": None}}}}))
    return path


def test_queue_unions_the_signals_and_asks_for_nothing_more(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path
) -> None:
    out = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "queue",
        "--saved-dir",
        str(saved),
        "--viewer",
        "alice",
        "--now",
        NOW.isoformat(),
    )
    assert out["needs"] == []
    (row,) = out["queue"]
    assert row["number"] == 7 and row["chips"][:2] == ["review-requested", "codeowner: scheduler/job.py"]


def test_queue_asks_for_missing_reads(capsys: pytest.CaptureFixture[str], project: Path, saved: Path) -> None:
    (saved / "team-core.txt").unlink()
    (saved / "viewer-commits.json").unlink()
    out = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "queue",
        "--saved-dir",
        str(saved),
        "--viewer",
        "alice",
        "--now",
        NOW.isoformat(),
    )
    ops = {n["op"] for n in out["needs"]}
    assert ops == {"team-members", "cr-viewer-commits"}


@pytest.mark.parametrize(("commits", "asked"), [(10, 10), (302, 30)])
def test_queue_caps_the_touching_mine_commit_reads(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, commits: int, asked: int
) -> None:
    # One cr-commit-files read per commit: 302 of them would blow the session's call budget.
    pages = [[{"sha": f"{i:040x}"} for i in range(commits)]]
    (saved / "viewer-commits.json").write_text(json.dumps(pages))
    argv = ["--config-dir", str(project), "code-review", "queue", "--saved-dir", str(saved)]
    out = _run(capsys, *argv, "--viewer", "alice", "--now", NOW.isoformat())
    shas = [n["params"][0] for n in out["needs"] if n["op"] == "cr-commit-files"]
    assert shas == [f"{i:040x}" for i in range(asked)]  # the newest, as the API lists them
    capped = [a for a in out["announcements"] if "touching-mine reads" in a]
    if commits <= 30:
        assert capped == []
    else:
        (note,) = capped
        assert "30 most recent commits in the last 30 days" in note
        assert f"leaves out {commits - 30} older ones" in note


@pytest.mark.parametrize("absent", [False, True])
def test_queue_stops_asking_for_codeowners_once_all_three_reads_404(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, absent: bool
) -> None:
    # A 404 saves no file, so without --no-codeowners the need would repeat forever.
    (saved / "cr-codeowners-github.json").unlink()
    # An unrelated read still outstanding must not hold back the "No CODEOWNERS" announcement.
    (saved / "viewer-commits.json").unlink()
    argv = ["--config-dir", str(project), "code-review", "queue", "--saved-dir", str(saved)]
    argv += ["--viewer", "alice", "--now", NOW.isoformat()]
    out = _run(capsys, *argv, *(["--no-codeowners"] if absent else []))
    ops = {n["op"] for n in out["needs"]}
    if absent:
        assert "cr-codeowners-github" not in ops
        assert out["codeowners_source"] is None
        assert any("No CODEOWNERS" in a for a in out["announcements"])
    else:
        assert "cr-codeowners-github" in ops
        (need,) = (n for n in out["needs"] if n["op"] == "cr-codeowners-github")
        assert "--no-codeowners" in need["why"]


def test_reviewers_ask_only_for_paths_the_read_accepts(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path
) -> None:
    names = ["docs/a b.md", "docs/$(date).md", "docs/it's;x.md", "docs/line\nbreak.md", "docs/ok.md"]
    for name in names:
        full = node(7, files=[name])
        reply = {"viewer": {"login": "alice"}, "repository": {"pullRequest": full}}
        (saved / "cr-pr-7.json").write_text(json.dumps({"data": reply}))
        argv = ["--config-dir", str(project), "code-review", "reviewers", "--saved-dir", str(saved)]
        needs = _run(capsys, *argv, "--pr", "7", "--viewer", "viewer")["needs"]
        asked = [n["params"][0] for n in needs if n["op"] == "cr-path-commits"]
        assert asked == ([name] if name == "docs/ok.md" else [])


@pytest.mark.parametrize("absent", [False, True])
def test_reviewers_stop_asking_for_codeowners_once_all_three_reads_404(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, absent: bool
) -> None:
    (saved / "cr-codeowners-github.json").unlink()
    argv = ["--config-dir", str(project), "code-review", "reviewers", "--saved-dir", str(saved)]
    argv += ["--pr", "7", "--viewer", "viewer"]
    ops = {n["op"] for n in _run(capsys, *argv, *(["--no-codeowners"] if absent else []))["needs"]}
    assert ("cr-codeowners-github" in ops) is not absent


@pytest.mark.parametrize(("saved_repo", "repo_override"), REVIEW_REPOS)
@pytest.mark.parametrize("inline", ["on", "off"])
def test_context_then_disposition_then_render(
    capsys: pytest.CaptureFixture[str],
    project: Path,
    tmp_path: Path,
    saved_repo: str,
    repo_override: str | None,
    inline: str,
) -> None:
    saved = _saved_reads(tmp_path, saved_repo)
    repo_args = []
    if repo_override is not None:
        resolved = _run(
            capsys, "--config-dir", str(project), "code-review", "resolve", f"repo:{repo_override}", "pr:7"
        )
        assert resolved["selector"]["repo"] == repo_override
        repo_args = ["--repo", resolved["selector"]["repo"]]

    ctx = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "context",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--repo-root",
        str(tmp_path),
    )
    assert ctx["needs"] == [] and ctx["slop"]["outcome"] == "silent" and "PR #7" in ctx["headline"]
    findings = tmp_path / "findings.json"
    findings.write_text(
        json.dumps(
            [
                {
                    "file": "scheduler/job.py",
                    "line": 2,
                    "severity": "minor",
                    "rule_id": "naming",
                    "explanation": "Name b better; ask @carol.",
                    "comment": "Name b better.",
                }
            ]
        )
    )
    dis = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "disposition",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--viewer",
        "alice",
        "--findings",
        str(findings),
    )
    assert dis["disposition"] == "COMMENT" and dis["footer"] == "comment-maintainer"
    summary = tmp_path / "summary.txt"
    summary.write_text("One naming nit inline.")
    out = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "render",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--findings",
        str(findings),
        "--summary",
        str(summary),
        "--disposition",
        "COMMENT",
        "--out-dir",
        str(tmp_path / "out"),
        "--permission",
        "write",
        "--inline",
        inline,
        *repo_args,
    )
    expected_threads = 1 if inline == "on" else 0
    assert out["footer_verified"] and "live_mentions" not in out
    assert out["inline_threads"] == expected_threads
    # REST, not GraphQL: the path names the repository, so the public-surface scrub can see the target.
    argv = shlex.split(out["post_command"])
    assert argv[:2] == ["gh", "api"] and argv[3:] == ["-X", "POST", "--input", out["payload_file"]]
    repo = repo_override or "acme/product"
    assert argv[2] == f"repos/{repo}/pulls/7/reviews"
    assert shlex.split(out["verify_command"]) == ["gh", "api", argv[2]]
    payload = json.loads(Path(out["payload_file"]).read_text(encoding="utf-8"))
    assert payload["event"] == "COMMENT" and len(payload.get("comments", [])) == expected_threads
    body = Path(out["body_file"]).read_text()
    assert "Apache Product maintainer" in body and "https://example.org/contrib" in body


def test_disposition_and_render_with_envelope_findings(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    raw_findings = tmp_path / "envelope_findings.json"
    raw_findings.write_text("[]", encoding="utf-8")
    envelope_findings = tmp_path / "envelope_findings.json.curated.json"
    envelope_findings.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "pr": 7,
                "source_sha256": hashlib.sha256(raw_findings.read_bytes()).hexdigest(),
                "findings": [
                    {
                        "file": "scheduler/job.py",
                        "line": 2,
                        "severity": "minor",
                        "rule": "naming-convention",
                        "explanation": "Prefer a verb phrase for function names.",
                        "suggestion": "-def process():\n+def process_batch():",
                    }
                ],
            }
        )
    )
    dis = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "disposition",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--viewer",
        "alice",
        "--findings",
        str(envelope_findings),
    )
    assert dis["disposition"] == "COMMENT"
    summary = tmp_path / "summary_envelope.txt"
    summary.write_text("One naming nit inline.")
    out = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "render",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--findings",
        str(envelope_findings),
        "--summary",
        str(summary),
        "--disposition",
        "COMMENT",
        "--out-dir",
        str(tmp_path / "out_env"),
        "--permission",
        "write",
    )
    assert out["footer_verified"] and out["inline_threads"] == 1


def test_render_auto_picks_valid_curated_sidecar(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    findings_file = tmp_path / "raw_findings.json"
    raw_content = json.dumps(
        [
            {
                "file": "scheduler/job.py",
                "line": 2,
                "severity": "minor",
                "rule": "naming-convention",
                "explanation": "Original explanation.",
            }
        ]
    )
    findings_file.write_text(raw_content, encoding="utf-8")
    source_sha256 = hashlib.sha256(findings_file.read_bytes()).hexdigest()

    curated_file = tmp_path / "raw_findings.json.curated.json"
    curated_file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "pr": 7,
                "source_sha256": source_sha256,
                "findings": [
                    {
                        "file": "scheduler/job.py",
                        "line": 2,
                        "severity": "minor",
                        "rule": "naming-convention",
                        "explanation": "Curated maintainer explanation.",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    summary = tmp_path / "summary_autopick.txt"
    summary.write_text("One naming nit inline.")
    out = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "render",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--findings",
        str(findings_file),
        "--summary",
        str(summary),
        "--disposition",
        "COMMENT",
        "--out-dir",
        str(tmp_path / "out_autopick"),
        "--permission",
        "write",
    )
    assert out["footer_verified"] and out["inline_threads"] == 1
    payload = json.loads(Path(out["payload_file"]).read_text(encoding="utf-8"))
    thread_body = payload["comments"][0]["body"]
    assert "Curated maintainer explanation." in thread_body
    assert "Original explanation." not in thread_body


def test_render_falls_back_when_curated_sidecar_has_mismatched_sha(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    findings_file = tmp_path / "raw_findings_mismatch.json"
    raw_content = json.dumps(
        [
            {
                "file": "scheduler/job.py",
                "line": 2,
                "severity": "minor",
                "rule": "naming-convention",
                "explanation": "Original explanation fallback.",
            }
        ]
    )
    findings_file.write_text(raw_content, encoding="utf-8")

    curated_file = tmp_path / "raw_findings_mismatch.json.curated.json"
    curated_file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "pr": 7,
                "source_sha256": "stale_hash_that_does_not_match",
                "findings": [
                    {
                        "file": "scheduler/job.py",
                        "line": 2,
                        "severity": "minor",
                        "rule": "naming-convention",
                        "explanation": "Stale sidecar explanation.",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    summary = tmp_path / "summary_mismatch.txt"
    summary.write_text("One naming nit inline.")
    out = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "render",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--findings",
        str(findings_file),
        "--summary",
        str(summary),
        "--disposition",
        "COMMENT",
        "--out-dir",
        str(tmp_path / "out_mismatch"),
        "--permission",
        "write",
    )
    assert out["footer_verified"] and out["inline_threads"] == 1
    payload = json.loads(Path(out["payload_file"]).read_text(encoding="utf-8"))
    thread_body = payload["comments"][0]["body"]
    assert "Original explanation fallback." in thread_body
    assert "Stale sidecar explanation." not in thread_body


def test_render_refuses_invalidated_curated_envelope(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    invalidated_file = tmp_path / "findings.curated.json"
    invalidated_file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "pr": 7,
                "invalidated": True,
                "findings": [],
            }
        ),
        encoding="utf-8",
    )
    summary = tmp_path / "summary_inv.txt"
    summary.write_text("Summary line.")
    with pytest.raises(SystemExit) as exc:
        _run(
            capsys,
            "--config-dir",
            str(project),
            "code-review",
            "render",
            "--saved-dir",
            str(saved),
            "--pr",
            "7",
            "--findings",
            str(invalidated_file),
            "--summary",
            str(summary),
            "--disposition",
            "COMMENT",
            "--out-dir",
            str(tmp_path / "out_inv"),
        )
    assert "invalidated" in str(exc.value)


def test_render_refuses_wrong_pr_curated_envelope(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    wrong_pr_file = tmp_path / "findings_wrong_pr.curated.json"
    wrong_pr_file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "pr": 999,
                "findings": [
                    {
                        "file": "scheduler/job.py",
                        "line": 2,
                        "severity": "minor",
                        "rule": "naming-convention",
                        "explanation": "Wrong PR finding.",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    summary = tmp_path / "summary_wrong_pr.txt"
    summary.write_text("Summary line.")
    with pytest.raises(SystemExit) as exc:
        _run(
            capsys,
            "--config-dir",
            str(project),
            "code-review",
            "render",
            "--saved-dir",
            str(saved),
            "--pr",
            "7",
            "--findings",
            str(wrong_pr_file),
            "--summary",
            str(summary),
            "--disposition",
            "COMMENT",
            "--out-dir",
            str(tmp_path / "out_wrong_pr"),
        )
    assert "PR mismatch" in str(exc.value)


_CURATED_FINDING = {
    "file": "scheduler/job.py",
    "line": 2,
    "severity": "minor",
    "rule": "naming-convention",
    "explanation": "Curated explanation.",
}


def _write_curated(raw_file: Path, *, pr: int | None = 7, keep: str | None = None) -> Path:
    """Write raw findings plus the sidecars the findings-pane hook writes beside them."""
    raw_file.write_text(
        json.dumps([{**_CURATED_FINDING, "explanation": "Raw explanation."}]), encoding="utf-8"
    )
    envelope: dict[str, Any] = {
        "schema_version": 1,
        "source_sha256": hashlib.sha256(raw_file.read_bytes()).hexdigest(),
        "findings": [_CURATED_FINDING],
    }
    if pr is not None:
        envelope["pr"] = pr
    curated = raw_file.with_name(raw_file.name + ".curated.json")
    curated.write_text(json.dumps(envelope), encoding="utf-8")
    if keep is not None:
        raw_file.with_name(raw_file.name + ".curated.keep").write_text(keep, encoding="utf-8")
    return curated


def _render_args(project: Path, saved: Path, tmp_path: Path, findings: Path, *extra: str) -> list[str]:
    summary = tmp_path / "summary_curated.txt"
    summary.write_text("One naming nit inline.")
    return [
        "--config-dir", str(project), "code-review", "render", "--saved-dir", str(saved),
        "--pr", "7", "--findings", str(findings), "--summary", str(summary),
        "--disposition", "COMMENT", "--out-dir", str(tmp_path / "out_curated"), "--permission", "write",
        *extra,
    ]  # fmt: skip


def test_render_names_the_project_from_project_md(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    findings = tmp_path / "findings.json"
    findings.write_text("[]", encoding="utf-8")
    out = _run(capsys, *_render_args(project, saved, tmp_path, findings))
    assert "by an Apache Product maintainer" in Path(out["body_file"]).read_text(encoding="utf-8")
    assert (out["footer_verified"], out["warnings"]) == (True, [])


def test_render_without_project_md_names_the_repo_and_warns(
    capsys: pytest.CaptureFixture[str], saved: Path, tmp_path: Path
) -> None:
    bare = tmp_path / "bare"
    bare.mkdir()
    findings = tmp_path / "findings.json"
    findings.write_text("[]", encoding="utf-8")
    out = _run(capsys, *_render_args(bare, saved, tmp_path, findings, "--repo", "acme/product"))
    text = Path(out["body_file"]).read_text(encoding="utf-8")
    assert "by a Product maintainer" in text and "The project" not in text
    assert out["footer_verified"]
    assert out["warnings"] == [
        (
            f"project.md was not found under {bare.resolve()}; the footer names the project 'Product' after "
            "acme/product. Run from the adopter's repository root, or pass --project-root or --config-dir."
        )
    ]


def test_render_with_project_md_but_no_name_points_at_the_file(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    (project / "project.md").write_text("| Key | Value |\n|---|---|\n| `upstream_repo` | acme/product |\n")
    findings = tmp_path / "findings.json"
    findings.write_text("[]", encoding="utf-8")
    out = _run(capsys, *_render_args(project, saved, tmp_path, findings))
    assert out["footer_verified"]
    assert out["warnings"] == [
        (
            f"{project / 'project.md'} sets no project_name; the footer names the project 'Product' after "
            "acme/product. Set project_name there."
        )
    ]


@pytest.mark.parametrize(
    ("repo", "label"),
    [
        ("apache/airflow", "Airflow"),
        ("apache/OpenDAL", "OpenDAL"),
        ("acme/hBase", "HBase"),
        ("apache/incubator-gluten", "Gluten"),
    ],
)
def test_project_label_keeps_the_repo_name_case_past_the_first_letter(
    tmp_path: Path, repo: str, label: str
) -> None:
    args = argparse.Namespace(config_dir=None, project_root=tmp_path)
    assert code_review_cli._project_label(args, config.load(tmp_path), repo)[0] == label


def test_verify_footer_pins_the_project_md_name(
    capsys: pytest.CaptureFixture[str], project: Path, tmp_path: Path
) -> None:
    draft = tmp_path / "draft.md"
    draft.write_text("Body.\n\n" + review_body.footer("approve", "Apache Other", None))
    args = ["--config-dir", str(project), "code-review", "verify-footer", "--body", str(draft)]
    assert _run(capsys, *args)["action"] == "block"
    assert _run(capsys, *args, "--project", "Apache Other")["action"] == "post"


def test_render_refuses_a_missing_findings_file(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    with pytest.raises(SystemExit) as exc:
        _run(capsys, *_render_args(project, saved, tmp_path, tmp_path / "typo.json"))
    assert "findings file not found" in str(exc.value)


def test_render_refuses_a_direct_envelope_without_its_source(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    curated = _write_curated(tmp_path / "findings.json")
    (tmp_path / "findings.json").unlink()
    with pytest.raises(SystemExit) as exc:
        _run(capsys, *_render_args(project, saved, tmp_path, curated))
    assert "no source findings file" in str(exc.value)


def test_render_refuses_a_direct_envelope_without_a_pr(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    curated = _write_curated(tmp_path / "findings.json", pr=None)
    with pytest.raises(SystemExit) as exc:
        _run(capsys, *_render_args(project, saved, tmp_path, curated))
    assert "PR mismatch" in str(exc.value)


def test_render_keep_curated_uses_the_keep_file_of_a_valid_sidecar(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    raw = tmp_path / "findings.json"
    _write_curated(raw, keep="N")
    out = _run(capsys, *_render_args(project, saved, tmp_path, raw, "--keep", "curated"))
    assert out["inline_threads"] == 0


def test_render_keep_curated_falls_back_to_all_when_the_sidecar_is_stale(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    raw = tmp_path / "findings.json"
    _write_curated(raw, keep="N")
    raw.write_text(json.dumps([_CURATED_FINDING]), encoding="utf-8")  # source changed: hash mismatch
    out = _run(capsys, *_render_args(project, saved, tmp_path, raw, "--keep", "curated"))
    assert out["inline_threads"] == 1


def test_guard_needs_the_liveness_read_then_checks_the_head(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path
) -> None:
    out = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "guard",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--head",
        "abc1234def",
        "--viewer",
        "carol",
    )
    assert not out["proceed"] and out["needs"][0]["op"] == "gql-pr-liveness"
    (saved / "liveness-7.json").write_text(
        json.dumps(
            {"data": {"repository": {"pullRequest": {"headRefOid": "fffffff", "mergeable": "MERGEABLE"}}}}
        )
    )
    out = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "guard",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--head",
        "abc1234def",
        "--viewer",
        "carol",
    )
    assert not out["proceed"] and "new commits" in out["reason"]


def test_reviewers_ask_for_the_configured_committers_team(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path
) -> None:
    (project / "pr-management-config.md").write_text(
        "| Key | Default | Notes |\n|---|---|---|\n"
        "| `real_ci_patterns` | `Tests` | x |\n"
        "| `committers_team` | `acme/product-committers` | x |\n"
    )
    argv = [
        "--config-dir",
        str(project),
        "code-review",
        "reviewers",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--viewer",
        "viewer",
    ]
    needs = _run(capsys, *argv)["needs"]
    assert {
        "op": "team-members",
        "params": ["product-committers"],
        "save": "team-product-committers.txt",
        "why": "who the committers are",
    } in needs

    (saved / "team-product-committers.txt").write_text("alice\n")
    assert not [n for n in _run(capsys, *argv)["needs"] if n["op"] == "team-members"]


def test_session_summary(capsys: pytest.CaptureFixture[str], project: Path, tmp_path: Path) -> None:
    ses = tmp_path / "session.json"
    for pr, outcome in ((1, "APPROVE"), (2, "COMMENT"), (3, "skipped")):
        _run(
            capsys,
            "--config-dir",
            str(project),
            "code-review",
            "session",
            "record",
            "--session",
            str(ses),
            "--pr",
            str(pr),
            "--outcome",
            outcome,
            "--now",
            NOW.isoformat(),
        )
    out = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "session",
        "summary",
        "--session",
        str(ses),
        "--now",
        NOW.isoformat(),
    )
    assert out["counts"] == {"APPROVE": 1, "COMMENT": 1, "skipped": 1} and "Reviewed: 2" in out["text"]


def test_session_records_fixup_as_a_review(
    capsys: pytest.CaptureFixture[str], project: Path, tmp_path: Path
) -> None:
    ses = tmp_path / "session.json"
    for pr, outcome in ((1, "FIXUP"), (2, "APPROVE")):
        _run(
            capsys,
            "--config-dir",
            str(project),
            "code-review",
            "session",
            "record",
            "--session",
            str(ses),
            "--pr",
            str(pr),
            "--outcome",
            outcome,
            "--now",
            NOW.isoformat(),
        )
    out = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "session",
        "summary",
        "--session",
        str(ses),
        "--now",
        NOW.isoformat(),
    )
    assert out["counts"] == {"FIXUP": 1, "APPROVE": 1}
    assert "Reviewed: 2  (APPROVE 1, REQUEST_CHANGES 0, COMMENT 0, FIXUP 1)" in out["text"]


@pytest.mark.parametrize(("saved_repo", "repo_override"), REVIEW_REPOS)
def test_slop_comment_builds_quoted_commands(
    capsys: pytest.CaptureFixture[str],
    project: Path,
    tmp_path: Path,
    saved_repo: str,
    repo_override: str | None,
) -> None:
    saved = _saved_reads(tmp_path, saved_repo)
    issues = tmp_path / "issues.txt"
    issues.write_text("The `team_project/` directory looks like a class project.\n")
    repo_args = ["--repo", repo_override] if repo_override is not None else []
    out = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "slop-comment",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--issues",
        str(issues),
        "--out-dir",
        str(tmp_path / "o"),
        *repo_args,
    )
    repo = repo_override or "acme/product"
    assert shlex.split(out["comment_command"]) == [
        "gh", "pr", "comment", "7", "--repo", repo, "--body-file", out["body_file"],
    ]  # fmt: skip
    assert [shlex.split(command) for command in out["close_commands"]] == [
        ["gh", "pr", "close", "7", "--repo", repo],
        ["gh", "api", "--method", "PUT", f"repos/{repo}/issues/7/lock", "--field", "lock_reason=off-topic"],
    ]
    assert f"https://github.com/{repo}/pull/7" in out["report_hint"]
    body = Path(out["body_file"]).read_text()
    assert "Apache Product" in body and "https://example.org/contrib" in body


@pytest.mark.parametrize(
    "subcommand",
    [
        pytest.param(
            (
                "render",
                "--saved-dir",
                ".",
                "--findings",
                "unused",
                "--summary",
                "unused",
                "--disposition",
                "COMMENT",
            ),
            id="render",
        ),
        pytest.param(("slop-comment", "--issues", "unused"), id="slop-comment"),
    ],
)
@pytest.mark.parametrize("repo", INVALID_REPOS)
def test_code_review_rejects_an_invalid_target_before_rendering(
    capsys: pytest.CaptureFixture[str], project: Path, tmp_path: Path, subcommand: tuple[str, ...], repo: str
) -> None:
    out_dir = tmp_path / "out"
    with pytest.raises(SystemExit, match="expected owner/name"):
        cli.main([
            "--config-dir", str(project), "code-review", *subcommand,
            "--pr", "7", "--out-dir", str(out_dir), "--repo", repo,
        ])  # fmt: skip
    assert capsys.readouterr().out == ""
    assert not out_dir.exists()


@pytest.mark.parametrize("repo", INVALID_REPOS)
def test_resolve_and_queue_return_a_json_error_for_an_invalid_repo(
    capsys: pytest.CaptureFixture[str], project: Path, tmp_path: Path, repo: str
) -> None:
    args = ["--config-dir", str(project), "code-review"]
    selector = f"repo:{repo}"
    resolved = _run(capsys, *args, "resolve", selector)
    queued = _run(capsys, *args, "queue", "--saved-dir", str(tmp_path), "--viewer", "alice", selector)
    assert resolved == queued and set(resolved) == {"error"}


def _renderer_args(command: str, saved: Path, out_dir: Path) -> list[str]:
    args = [command, "--saved-dir", str(saved), "--pr", "7", "--out-dir", str(out_dir)]
    text = saved.parent / "note.txt"
    text.write_text("Check the naming.")
    if command == "slop-comment":
        return [*args, "--issues", str(text)]
    findings = saved.parent / "findings.json"
    findings.write_text("[]")
    return [*args, "--findings", str(findings), "--summary", str(text), "--disposition", "COMMENT"]


@pytest.mark.parametrize("command", ["render", "slop-comment"])
@pytest.mark.parametrize(
    ("repo_override", "identity"),
    [
        pytest.param(
            "acme/product-site",
            {"number": 7, "url": "https://github.com/acme/product/pull/7"},
            id="wrong-override-repo",
        ),
        pytest.param(
            None, {"number": 7, "url": "https://github.com/acme/product-site/pull/7"}, id="wrong-default-repo"
        ),
        pytest.param(None, {"number": 8, "url": "https://github.com/acme/product/pull/8"}, id="other-pr"),
        pytest.param(None, {"number": 8, "url": "https://github.com/acme/product/pull/7"}, id="wrong-number"),
        pytest.param(
            None, {"number": 7, "url": "https://github.com/acme/product/pull/8"}, id="wrong-url-number"
        ),
        pytest.param(None, {"number": 7, "url": "https://example.org/acme/product/pull/7"}, id="wrong-host"),
        pytest.param(
            None, {"number": 7, "url": "https://github.com/acme/product/pull/7/files"}, id="files-tab-url"
        ),
        pytest.param(None, {"url": "https://github.com/acme/product/pull/7"}, id="missing-number"),
        pytest.param(None, {"number": 7}, id="missing-url"),
    ],
)
def test_command_renderer_checks_the_saved_pr_before_writing(
    capsys: pytest.CaptureFixture[str],
    project: Path,
    saved: Path,
    tmp_path: Path,
    command: str,
    repo_override: str | None,
    identity: dict[str, object],
) -> None:
    path = saved / "cr-pr-7.json"
    record = json.loads(path.read_text())
    pr = record["data"]["repository"]["pullRequest"]
    del pr["url"], pr["number"]
    pr.update(identity)
    path.write_text(json.dumps(record))

    out_dir = tmp_path / "out"
    args = ["--config-dir", str(project), "code-review", *_renderer_args(command, saved, out_dir)]
    if repo_override:
        args.extend(["--repo", repo_override])
    expected_url = f"https://github.com/{repo_override or 'acme/product'}/pull/7"
    for previous_files in (
        {},
        {"review-body-7.md": "body", "review-payload-7.json": "{}", "slop-warning-7.md": "warning"},
    ):
        if previous_files:
            out_dir.mkdir()
            for name, contents in previous_files.items():
                (out_dir / name).write_text(contents)
        with pytest.raises(SystemExit) as error:
            cli.main(args)
        assert expected_url in str(error.value) and "gql-cr-pr" in str(error.value)
        assert capsys.readouterr().out == ""
        assert out_dir.exists() == bool(previous_files)
        assert {file.name: file.read_text() for file in out_dir.glob("*")} == previous_files


@pytest.mark.parametrize("command", ["render", "slop-comment"])
def test_command_renderer_requires_an_explicit_repo_without_upstream(
    capsys: pytest.CaptureFixture[str], project: Path, tmp_path: Path, command: str
) -> None:
    (project / "project.md").write_text("| Key | Value |\n|---|---|\n")
    saved = _saved_reads(tmp_path, "acme/product-site")
    out_dir = tmp_path / "out"
    args = [
        "--project-root",
        str(tmp_path),
        "--config-dir",
        str(project),
        "code-review",
        *_renderer_args(command, saved, out_dir),
    ]
    with pytest.raises(SystemExit, match="expected owner/name"):
        cli.main(args)
    assert capsys.readouterr().out == "" and not out_dir.exists()
    out = _run(capsys, *args, "--repo", "acme/product-site")
    field = "post_command" if command == "render" else "comment_command"
    assert "acme/product-site" in out[field]


def _slop_body(capsys: pytest.CaptureFixture[str], project: Path, tmp_path: Path, *extra: str) -> str:
    issues = tmp_path / "issues.txt"
    issues.write_text("The PR adds an unrelated vendored directory.\n")
    out = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "slop-comment",
        "--pr",
        "9",
        "--issues",
        str(issues),
        "--out-dir",
        str(tmp_path / "o"),
        *extra,
    )
    return Path(out["body_file"]).read_text()


MAINTAINER_FOOTER = "confirmed by an Apache Product maintainer"
NEUTRAL_FOOTER = "does not have confirmed Apache Product maintainer"


def test_slop_comment_takes_the_role_from_the_saved_permission(
    capsys: pytest.CaptureFixture[str], project: Path, tmp_path: Path
) -> None:
    saved = tmp_path / "saved-perm"
    saved.mkdir()
    (saved / "permission.txt").write_text("write\n")
    body = _slop_body(capsys, project, tmp_path, "--saved-dir", str(saved))
    assert MAINTAINER_FOOTER in " ".join(body.replace(">", " ").split())


def test_slop_comment_falls_back_to_the_saved_pr_read(
    capsys: pytest.CaptureFixture[str], project: Path, tmp_path: Path
) -> None:
    saved = tmp_path / "saved-pr"
    saved.mkdir()
    full = node(9, files=["scheduler/job.py"])
    (saved / "cr-pr-9.json").write_text(
        json.dumps({"data": {"repository": {"viewerPermission": "ADMIN", "pullRequest": full}}})
    )
    body = _slop_body(capsys, project, tmp_path, "--saved-dir", str(saved))
    assert MAINTAINER_FOOTER in " ".join(body.replace(">", " ").split())


def test_slop_comment_without_project_md_names_the_repo_and_warns(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    bare = tmp_path / "bare"
    bare.mkdir()
    issues = tmp_path / "issues.txt"
    issues.write_text("The PR adds an unrelated vendored directory.\n")
    out = _run(
        capsys, "--config-dir", str(bare), "code-review", "slop-comment", "--pr", "9",
        "--issues", str(issues), "--out-dir", str(tmp_path / "o"), "--repo", "acme/product",
    )  # fmt: skip
    body = Path(out["body_file"]).read_text()
    assert "interest in Product." in body and "The project" not in body
    assert len(out["warnings"]) == 1 and out["warnings"][0].startswith("project.md was not found")


def test_slop_comment_without_a_role_stays_role_neutral(
    capsys: pytest.CaptureFixture[str], project: Path, tmp_path: Path
) -> None:
    body = _slop_body(capsys, project, tmp_path)
    assert NEUTRAL_FOOTER in " ".join(body.replace(">", " ").split())


def test_permission_flag_accepts_a_role_in_any_case(
    capsys: pytest.CaptureFixture[str], project: Path, tmp_path: Path
) -> None:
    body = _slop_body(capsys, project, tmp_path, "--permission", "Maintain")
    assert MAINTAINER_FOOTER in " ".join(body.replace(">", " ").split())


@pytest.mark.parametrize("value", ["saved/permission.txt", "maintainer", ""])
def test_permission_flag_refuses_anything_but_a_role(
    capsys: pytest.CaptureFixture[str], project: Path, tmp_path: Path, value: str
) -> None:
    with pytest.raises(SystemExit) as exc:
        _slop_body(capsys, project, tmp_path, "--permission", value)
    assert exc.value.code == 2
    assert "is not one of admin, maintain, write, triage, read" in capsys.readouterr().err


def _with_threads(saved: Path, *threads: dict[str, Any]) -> None:
    full = node(7, files=["scheduler/job.py"], threads=list(threads))
    (saved / "cr-pr-7.json").write_text(
        json.dumps({"data": {"repository": {"viewerPermission": "WRITE", "pullRequest": full}}})
    )


def _disposition(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, *extra: str
) -> dict[str, Any]:
    return _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "disposition",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--viewer",
        "alice",
        *extra,
    )


def test_outdated_thread_the_code_addresses_unblocks_approve(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    _with_threads(saved, thread("T1", outdated=True), thread("T2", outdated=True, resolved=True))
    ctx = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "context",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--repo-root",
        str(tmp_path),
    )
    (listed,) = ctx["outdated_threads"]
    assert listed["id"] == "T1" and listed["comment_untrusted"] == "Please rename b."
    assert "classifications/outdated-thread.md" in ctx["docs"]

    assert _disposition(capsys, project, saved)["disposition"] == "COMMENT"
    dis = _disposition(capsys, project, saved, "--addressed-thread", "T1")
    assert dis["disposition"] == "APPROVE"
    assert [t["url"] for t in dis["resolve_first"]] == [
        "https://github.com/acme/product/pull/7#discussion_T1"
    ]
    assert "comment_untrusted" not in dis["resolve_first"][0]


def test_addressed_thread_must_be_outdated_and_unresolved(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path
) -> None:
    _with_threads(saved, thread("T1", outdated=False), thread("T2", outdated=True))
    with pytest.raises(SystemExit, match="'T1' is not an unresolved outdated thread"):
        _disposition(capsys, project, saved, "--addressed-thread", "T1")
    dis = _disposition(capsys, project, saved, "--addressed-thread", "T2")
    assert dis["disposition"] == "COMMENT" and dis["approval_gates"] == ["1 unresolved review thread(s)"]


def test_outdated_thread_lists_every_reply_for_the_agent(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    _with_threads(saved, thread("T1", outdated=True, replies=(("rex", "Also the retry path."),)))
    ctx = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "context",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--repo-root",
        str(tmp_path),
    )
    (listed,) = ctx["outdated_threads"]
    assert listed["replies_untrusted"] == [{"author": "rex", "comment": "Also the retry path."}]
    dis = _disposition(capsys, project, saved, "--addressed-thread", "T1")
    assert not any(k.endswith("_untrusted") for k in dis["resolve_first"][0])


def test_outdated_thread_longer_than_the_read_stays_a_gate(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path
) -> None:
    _with_threads(saved, thread("T1", outdated=True, total=25))
    with pytest.raises(SystemExit, match="'T1' is not an unresolved outdated thread"):
        _disposition(capsys, project, saved, "--addressed-thread", "T1")
    assert _disposition(capsys, project, saved)["approval_gates"] == ["1 unresolved review thread(s)"]


HEAD = "0123456789abcdef0123456789abcdef01234567"


def _with_auto_merge(saved: Path, *, author: str = "nina", method: str = "SQUASH", **node_kw: Any) -> None:
    full = node(7, author=author, files=["scheduler/job.py"], head=HEAD, **node_kw)
    full |= {"viewerCanEnableAutoMerge": True, "autoMergeRequest": None}
    repository = {
        "viewerPermission": "WRITE",
        "autoMergeAllowed": True,
        "viewerDefaultMergeMethod": method,
        "pullRequest": full,
    }
    (saved / "cr-pr-7.json").write_text(
        json.dumps({"data": {"viewer": {"login": "alice"}, "repository": repository}})
    )


def _render_approve(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path, *extra: str
) -> dict[str, Any]:
    findings = tmp_path / "findings.json"
    findings.write_text("[]")
    summary = tmp_path / "summary.txt"
    summary.write_text("Looks good.")
    return _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "render",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--findings",
        str(findings),
        "--summary",
        str(summary),
        "--disposition",
        "APPROVE",
        "--out-dir",
        str(tmp_path / "out"),
        *extra,
    )


@pytest.mark.parametrize(("saved_repo", "repo_override"), REVIEW_REPOS)
def test_auto_merge_becomes_the_default_and_render_emits_its_command(
    capsys: pytest.CaptureFixture[str],
    project: Path,
    tmp_path: Path,
    saved_repo: str,
    repo_override: str | None,
) -> None:
    saved = _saved_reads(tmp_path, saved_repo)
    _with_auto_merge(saved, method="REBASE", repo=saved_repo)
    dis = _disposition(capsys, project, saved)
    assert dis["default"] == "APPROVE+AUTO-MERGE"
    assert "classifications/disposition-auto-merge.md" in dis["docs"]
    repo_args = ["--repo", repo_override] if repo_override is not None else []
    out = _render_approve(capsys, project, saved, tmp_path, "--auto-merge", "--viewer", "alice", *repo_args)
    payload = json.loads(Path(out["payload_file"]).read_text(encoding="utf-8"))
    assert payload["commit_id"] == HEAD and "comments" not in payload
    assert shlex.split(out["auto_merge_command"]) == [
        "gh",
        "pr",
        "merge",
        "7",
        "--repo",
        repo_override or "acme/product",
        "--auto",
        "--rebase",
        "--match-head-commit",
        HEAD,
    ]
    assert _render_approve(capsys, project, saved, tmp_path, *repo_args)["auto_merge_command"] is None


@pytest.mark.parametrize(
    ("setup", "flags", "message"),
    [
        pytest.param({"author": "alice"}, ["--viewer", "alice"], "self-authored", id="self-authored"),
        pytest.param(
            {"rollup": "FAILURE"}, ["--viewer", "alice"], "only follows an APPROVE", id="failing-ci"
        ),
        pytest.param({"unresolved": 1}, ["--viewer", "alice"], "only follows an APPROVE", id="open-thread"),
        pytest.param(
            {"reviews": [review("rex", "CHANGES_REQUESTED")]},
            ["--viewer", "alice"],
            "only follows an APPROVE",
            id="standing-changes-requested",
        ),
        pytest.param(
            {}, ["--viewer", "alice", "--unanswered-question"], "only follows an APPROVE", id="question"
        ),
        pytest.param({}, [], "needs --viewer", id="unknown-viewer"),
        pytest.param({}, ["--viewer", "mallory"], "not the saved read's viewer", id="viewer-mismatch"),
    ],
)
def test_render_re_checks_every_disposition_gate_before_auto_merge(
    capsys: pytest.CaptureFixture[str],
    project: Path,
    saved: Path,
    tmp_path: Path,
    setup: dict[str, Any],
    flags: list[str],
    message: str,
) -> None:
    _with_auto_merge(saved, **setup)
    with pytest.raises(SystemExit, match=message):
        _render_approve(capsys, project, saved, tmp_path, "--auto-merge", *flags)


def test_render_refuses_auto_merge_where_the_repo_does_not_allow_it(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    with pytest.raises(SystemExit, match="does not allow auto-merge"):
        _render_approve(capsys, project, saved, tmp_path, "--auto-merge", "--viewer", "alice")


def test_a_running_check_that_is_not_required_keeps_the_ci_gate(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path
) -> None:
    pending = [
        {
            "__typename": "CheckRun",
            "name": "Tests",
            "status": "IN_PROGRESS",
            "conclusion": None,
            "isRequired": True,
        },
        {
            "__typename": "CheckRun",
            "name": "Lint",
            "status": "IN_PROGRESS",
            "conclusion": None,
            "isRequired": False,
        },
    ]
    _with_auto_merge(saved, rollup="PENDING", checks=pending)
    dis = _disposition(capsys, project, saved)
    assert dis["disposition"] == "COMMENT" and not dis["ci_pending_held_by_auto_merge"]
    assert any("`Lint`" in g for g in dis["approval_gates"])
    pending[1]["isRequired"] = True
    _with_auto_merge(saved, rollup="PENDING", checks=pending)
    dis = _disposition(capsys, project, saved)
    assert dis["default"] == "APPROVE+AUTO-MERGE" and dis["ci_pending_held_by_auto_merge"]


def _without_viewer(saved: Path) -> None:
    path = saved / "cr-pr-7.json"
    payload = json.loads(path.read_text())
    payload["data"].pop("viewer", None)
    path.write_text(json.dumps(payload))


def test_disposition_withholds_auto_merge_when_the_read_has_no_viewer(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path
) -> None:
    _with_auto_merge(saved)
    _without_viewer(saved)
    dis = _disposition(capsys, project, saved)
    assert dis["auto_merge"]["eligible"] is False
    assert "no viewer" in dis["auto_merge"]["reason"]


def test_disposition_refuses_a_viewer_the_read_does_not_name(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path
) -> None:
    _with_auto_merge(saved)
    with pytest.raises(SystemExit, match="not the saved read's viewer"):
        _run(
            capsys,
            "--config-dir",
            str(project),
            "code-review",
            "disposition",
            "--saved-dir",
            str(saved),
            "--pr",
            "7",
            "--viewer",
            "mallory",
        )


def test_render_refuses_auto_merge_when_the_read_has_no_viewer(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    _with_auto_merge(saved)
    _without_viewer(saved)
    with pytest.raises(SystemExit, match="has no viewer"):
        _render_approve(capsys, project, saved, tmp_path, "--auto-merge", "--viewer", "alice")


def test_render_auto_merge_refuses_without_the_head_check_runs(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path, tmp_path: Path
) -> None:
    """`render --auto-merge` re-runs the decision, so a missing head read cannot slip past it."""
    _with_auto_merge(saved)
    (saved / f"check-runs-{HEAD}.json").unlink()
    with pytest.raises(SystemExit, match="auto-merge is not available"):
        _render_approve(capsys, project, saved, tmp_path, "--auto-merge", "--viewer", "alice")


def test_disposition_needs_check_runs_before_approving(
    capsys: pytest.CaptureFixture[str], project: Path, saved: Path
) -> None:
    _with_auto_merge(saved)
    # Head check-runs is not saved yet: the read is asked for, and APPROVE fails closed meanwhile
    (saved / f"check-runs-{HEAD}.json").unlink()
    dis = _disposition(capsys, project, saved)
    assert any(n["op"] == "check-runs" and n["params"] == [HEAD] for n in dis["needs"])
    assert dis["disposition"] == "COMMENT"
    assert any("not read yet" in g for g in dis["approval_gates"])
    # If check-runs has only bot checks, APPROVE is gated
    (saved / f"check-runs-{HEAD}.json").write_text(
        json.dumps({"check_runs": [{"name": "boring-cyborg", "conclusion": "SUCCESS"}]})
    )
    dis2 = _disposition(capsys, project, saved)
    assert dis2["disposition"] == "COMMENT"
    assert any("secondary CI confirmation failed" in g for g in dis2["approval_gates"])
    # If check-runs has real CI, APPROVE is unlocked
    (saved / f"check-runs-{HEAD}.json").write_text(
        json.dumps({"check_runs": [{"name": "Tests", "conclusion": "SUCCESS"}]})
    )
    dis3 = _disposition(capsys, project, saved)
    assert dis3["disposition"] == "APPROVE"
    assert not dis3["approval_gates"]


def test_context_uses_configured_upstream_url_for_fork_pr(
    capsys: pytest.CaptureFixture[str], project: Path, tmp_path: Path
) -> None:
    saved = _saved_reads(tmp_path, "potiuk/product")
    out = _run(
        capsys,
        "--config-dir",
        str(project),
        "code-review",
        "context",
        "--saved-dir",
        str(saved),
        "--pr",
        "7",
        "--repo-root",
        str(tmp_path),
    )
    assert "https://github.com/acme/product/pull/7" in out["headline"]
    assert out["files_tab"] == "https://github.com/acme/product/pull/7/files"


def test_render_takes_no_security_note(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    """The security-disclosure warning is for the maintainer: `render` offers no way to publish it."""
    argv = ["code-review", "render", "--saved-dir", str(tmp_path), "--pr", "7", "--findings", "findings.json"]
    argv += ["--summary", "summary.txt", "--disposition", "APPROVE", "--out-dir", str(tmp_path)]
    with pytest.raises(SystemExit):
        cli.main([*argv, "--security-note", "note.md"])
    assert "unrecognized arguments: --security-note" in capsys.readouterr().err
