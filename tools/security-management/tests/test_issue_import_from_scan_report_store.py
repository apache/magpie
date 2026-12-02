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
"""`issue-import-from-scan report-store`: resolving `report_store` and the gist store's refusal."""

import json
from pathlib import Path
from typing import Any

import pytest

from security_management.cli import main
from security_management.issue_import_from_scan import report_store


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict[str, Any]]:
    code = main(["issue-import-from-scan", "report-store", *argv])
    return code, json.loads(capsys.readouterr().out)


def config(tmp_path: Path, block: object) -> str:
    path = tmp_path / "report-store.json"
    path.write_text(json.dumps(block), encoding="utf-8")
    return str(path)


# --- resolution and the default -----------------------------------------------------


@pytest.mark.parametrize("block", [None, {}, {"backend": None}, {"backend": ""}, {"backend": "TODO"}])
def test_an_unset_key_resolves_to_the_local_store(block: object) -> None:
    assert report_store.resolve(block) == {"backend": "local", "visibility": "local", "default": True}


def test_no_config_file_means_local(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(capsys, "--source", "public")
    assert code == 0
    assert (out["backend"], out["visibility"], out["default"], out["publish"]) == (
        "local",
        "local",
        True,
        False,
    )


@pytest.mark.parametrize(
    ("backend", "visibility"),
    [("local", "local"), ("github-wiki", "private"), ("gist", "shareable-secret")],
)
def test_each_backend_declares_its_class(backend: str, visibility: str) -> None:
    assert report_store.resolve({"backend": backend}) == {
        "backend": backend,
        "visibility": visibility,
        "default": False,
    }


@pytest.mark.parametrize(
    "block",
    [{"backend": "wiki"}, {"backend": "GitHub-Wiki"}, {"backend": "gist", "public": True}, ["gist"], "gist"],
)
def test_an_unknown_store_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], block: object
) -> None:
    code, out = run(capsys, "--config", config(tmp_path, block), "--source", "public")
    assert code == 2 and out["ok"] is False


# --- which report may go where -----------------------------------------------------


@pytest.mark.parametrize("source", ["public", "private"])
def test_the_private_store_takes_any_report_unscrubbed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], source: str
) -> None:
    code, out = run(capsys, "--config", config(tmp_path, {"backend": "github-wiki"}), "--source", source)
    assert code == 0
    assert (out["publish"], out["scrub_required"]) == (True, False)


@pytest.mark.parametrize("source", ["public", "private"])
def test_the_local_store_publishes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], source: str
) -> None:
    code, out = run(capsys, "--config", config(tmp_path, {"backend": "local"}), "--source", source)
    assert code == 0 and out["publish"] is False


def test_the_gist_store_builds_a_secret_gist_for_a_public_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = run(
        capsys,
        "--config",
        config(tmp_path, {"backend": "gist"}),
        "--source",
        "public",
        "--title",
        "Scan triage report",
        "--report",
        "/scratch/report.md",
    )
    assert code == 0
    assert (out["publish"], out["scrub_required"]) == (True, True)
    assert out["argv"] == ["gh", "gist", "create", "--desc", "Scan triage report", "/scratch/report.md"]
    assert "--public" not in out["argv"]


def test_the_gist_store_keeps_a_private_source_report_local(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = run(
        capsys,
        "--config",
        config(tmp_path, {"backend": "gist"}),
        "--source",
        "private",
        "--title",
        "Scan triage report",
        "--report",
        "/scratch/report.md",
    )
    assert code == 0
    assert out["publish"] is False and "argv" not in out
    assert "private store" in out["reason"]


def test_the_gist_backend_refuses_a_private_source_report() -> None:
    with pytest.raises(report_store.ReportStoreError, match="private source"):
        report_store.gist_argv("Scan triage report", "/scratch/report.md", source="private")


@pytest.mark.parametrize(("title", "report"), [("two\nlines", "r.md"), ("  ", "r.md"), ("ok", "--public")])
def test_the_gist_backend_refuses_a_malformed_title_or_path(title: str, report: str) -> None:
    with pytest.raises(report_store.ReportStoreError):
        report_store.gist_argv(title, report, source="public")
