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
"""ATR client commit-baseline checks."""

import json
import re
import urllib.error
from email.message import Message
from pathlib import Path

import pytest

from release_management import cli
from release_management.atr_client import check

BASELINE = "51f1a8c7"
INSTALLED = "0123456789abcdef0123456789abcdef01234567"


def receipt(
    tools_dir: Path,
    *,
    data: dict | None = None,
    fallback: bool = False,
    windows: bool = False,
) -> Path:
    distribution = (
        "some_other_name-0.9.0.dist-info" if fallback else "apache_trusted_releases-0.9.0.dist-info"
    )
    venv = "renamed-tool" if fallback else "apache-trusted-releases"
    site_packages = "Lib/site-packages" if windows else "lib/python3.14/site-packages"
    path = tools_dir / venv / site_packages / distribution / "direct_url.json"
    path.parent.mkdir(parents=True)
    value = (
        data
        if data is not None
        else {
            "url": "https://github.com/apache/tooling-releases-client",
            "vcs_info": {"vcs": "git", "commit_id": INSTALLED},
        }
    )
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


@pytest.mark.parametrize("value", [None, "", "<atr-client-min-commit>", "TODO: set the ATR commit"])
def test_unset_empty_and_template_placeholders_skip(value, tmp_path: Path) -> None:
    result = check.check(value, tools_dir=tmp_path, fetch_compare=lambda _: pytest.fail("must not fetch"))
    assert result["status"] == "skipped"
    assert result["ok"] is True and result["blockers"] == [] and "skipped" in result["message"]


@pytest.mark.parametrize("value", ["51f1a8c", "A" * 40])
def test_short_and_full_hex_baselines_are_accepted(value: str, tmp_path: Path) -> None:
    receipt(tmp_path)
    result = check.check(value, tools_dir=tmp_path, fetch_compare=lambda _: {"status": "identical"})
    assert result["status"] == "ok-identical" and result["baseline"] == value.lower()


@pytest.mark.parametrize("value", ["51f1a8", "51f1a8cg", "a" * 41, 123])
def test_invalid_baseline_blocks_before_receipt_lookup(value, tmp_path: Path) -> None:
    result = check.check(value, tools_dir=tmp_path, fetch_compare=lambda _: pytest.fail("must not fetch"))
    assert result["status"] == "blocked-invalid-baseline"
    assert result["ok"] is False and "7-40 character hexadecimal" in result["blockers"][0]
    assert result["upgrade_command"] is None


def test_client_not_installed_blocks_with_upgrade_command(tmp_path: Path) -> None:
    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=lambda _: pytest.fail("must not fetch"))
    assert result["status"] == "blocked-client-not-installed"
    assert "uv tool install --force" in result["blockers"][0]


def test_uv_tool_dir_lookup_is_used_when_no_path_is_injected(tmp_path: Path, monkeypatch) -> None:
    receipt(tmp_path)
    monkeypatch.setattr(check, "_uv_tools_dir", lambda: tmp_path)
    result = check.check(BASELINE, fetch_compare=lambda _: {"status": "identical"})
    assert result["status"] == "ok-identical"


def test_uv_tool_dir_lookup_failure_blocks_with_upgrade_command(monkeypatch) -> None:
    def fail() -> Path:
        raise OSError("uv unavailable")

    monkeypatch.setattr(check, "_uv_tools_dir", fail)
    result = check.check(BASELINE, fetch_compare=lambda _: pytest.fail("must not fetch"))
    assert result["status"] == "blocked-client-not-installed"
    assert result["upgrade_command"] in result["blockers"][0]


def test_installed_client_without_receipt_is_distinct_blocker(tmp_path: Path) -> None:
    (tmp_path / "apache-trusted-releases").mkdir()
    receipt(tmp_path, fallback=True)
    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=lambda _: pytest.fail("must not fetch"))
    assert result["status"] == "blocked-receipt-missing"
    assert "receipt is missing" in result["blockers"][0]


def test_installed_client_with_unreadable_receipt_does_not_scan_other_tools(tmp_path: Path) -> None:
    path = receipt(tmp_path)
    path.write_text("not JSON", encoding="utf-8")
    receipt(tmp_path, fallback=True)
    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=lambda _: pytest.fail("must not fetch"))
    assert result["status"] == "blocked-receipt-missing"
    assert result["receipt"] is None


def test_installed_client_with_invalid_utf8_receipt_is_unreadable(tmp_path: Path) -> None:
    path = receipt(tmp_path)
    path.write_bytes(b"\xff")
    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=lambda _: pytest.fail("must not fetch"))
    assert result["status"] == "blocked-receipt-missing"
    assert result["receipt"] is None


@pytest.mark.parametrize(
    "vcs_info",
    [None, {"vcs": "git", "commit_id": "not-hex"}],
    ids=["missing-vcs-info", "non-hex-commit-id"],
)
def test_receipt_without_verifiable_vcs_commit_blocks(vcs_info: dict | None, tmp_path: Path) -> None:
    data = {"url": "https://github.com/apache/tooling-releases-client"}
    if vcs_info is not None:
        data["vcs_info"] = vcs_info
    path = receipt(tmp_path, data=data)
    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=lambda _: pytest.fail("must not fetch"))
    assert result["status"] == "blocked-unverifiable-receipt"
    assert result["receipt"] == str(path) and "vcs_info.commit_id" in result["blockers"][0]


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/example/tooling-releases-client",
        "https://github.com/apache/tooling-releases-client-fork",
    ],
)
@pytest.mark.parametrize("fallback", [False, True])
def test_receipt_from_noncanonical_origin_blocks(url: str, fallback: bool, tmp_path: Path) -> None:
    path = receipt(
        tmp_path,
        data={"url": url, "vcs_info": {"vcs": "git", "commit_id": INSTALLED}},
        fallback=fallback,
    )
    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=lambda _: pytest.fail("must not fetch"))
    assert result["status"] == "blocked-unverifiable-receipt"
    assert result["receipt"] == str(path)
    assert result["upgrade_command"] in result["blockers"][0]


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/apache/tooling-releases-client",
        "https://github.com/apache/tooling-releases-client/",
        "https://github.com/Apache/Tooling-Releases-Client",
        "https://GitHub.com/apache/tooling-releases-client",
        "git+https://github.com/apache/tooling-releases-client.git",
        "git+https://github.com/apache/tooling-releases-client.git/",
        "ssh://git@github.com/apache/tooling-releases-client.git",
        "git+ssh://git@github.com/apache/tooling-releases-client",
        "git@github.com:apache/tooling-releases-client.git",
    ],
)
def test_canonical_receipt_origins_are_accepted(url: str, tmp_path: Path) -> None:
    receipt(
        tmp_path,
        data={"url": url, "vcs_info": {"vcs": "git", "commit_id": INSTALLED}},
    )
    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=lambda _: {"status": "identical"})
    assert result["status"] == "ok-identical"


@pytest.mark.parametrize("status", ["ahead", "identical"])
def test_ahead_and_identical_are_ok(status: str, tmp_path: Path) -> None:
    receipt(tmp_path)
    seen: list[str] = []

    def fetch(url: str) -> dict[str, str]:
        seen.append(url)
        return {"status": status}

    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=fetch)
    assert result["status"] == f"ok-{status}" and result["ok"] is True
    assert seen == [
        f"https://api.github.com/repos/apache/tooling-releases-client/compare/{BASELINE}...{INSTALLED}"
    ]


@pytest.mark.parametrize("status", ["behind", "diverged"])
def test_behind_and_diverged_block_with_upgrade_command(status: str, tmp_path: Path) -> None:
    receipt(tmp_path)
    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=lambda _: {"status": status})
    assert result["status"] == f"blocked-{status}" and result["ok"] is False
    assert result["upgrade_command"] in result["blockers"][0]


@pytest.mark.parametrize("error", [ConnectionError("unreachable"), TimeoutError("timed out")])
def test_compare_failures_warn_and_name_manual_check(error: Exception, tmp_path: Path) -> None:
    receipt(tmp_path)

    def fail(_: str) -> dict:
        raise error

    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=fail)
    assert result["status"] == "warning-compare-unavailable" and result["ok"] is True
    assert "Check https://github.com/" in result["warnings"][0] and "by hand" in result["warnings"][0]


@pytest.mark.parametrize("status", [403, 429, 500, 503])
def test_retryable_compare_http_failures_warn(status: int, tmp_path: Path) -> None:
    receipt(tmp_path)

    def fail(url: str) -> dict:
        raise urllib.error.HTTPError(url, status, "compare unavailable", Message(), None)

    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=fail)
    assert result["status"] == "warning-compare-unavailable" and result["ok"] is True
    assert f"HTTP {status}" in result["warnings"][0]


@pytest.mark.parametrize("status", [404, 422])
def test_unverifiable_compare_commits_block(status: int, tmp_path: Path) -> None:
    receipt(tmp_path)

    def fail(url: str) -> dict:
        raise urllib.error.HTTPError(url, status, "unknown commit", Message(), None)

    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=fail)
    assert result["status"] == "blocked-unverifiable-commit"
    assert result["ok"] is False and f"HTTP {status}" in result["blockers"][0]


def test_unknown_compare_status_warns(tmp_path: Path) -> None:
    receipt(tmp_path)
    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=lambda _: {"status": "mystery"})
    assert result["status"] == "warning-compare-unknown"
    assert "mystery" in result["warnings"][0]


def test_receipt_fallback_finds_repository_url_in_any_dist_info(tmp_path: Path) -> None:
    path = receipt(tmp_path, fallback=True)
    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=lambda _: {"status": "ahead"})
    assert result["status"] == "ok-ahead" and result["receipt"] == str(path)


def test_receipt_fallback_keeps_local_client_candidate_for_origin_validation(tmp_path: Path) -> None:
    path = receipt(
        tmp_path,
        fallback=True,
        data={
            "url": "file:///tmp/tooling-releases-client",
            "vcs_info": {"vcs": "git", "commit_id": INSTALLED},
        },
    )
    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=lambda _: pytest.fail("must not fetch"))
    assert result["status"] == "blocked-unverifiable-receipt"
    assert result["receipt"] == str(path)


def test_receipt_fallback_ignores_unrelated_local_receipt(tmp_path: Path) -> None:
    receipt(
        tmp_path,
        fallback=True,
        data={
            "url": "file:///tmp/other-tool",
            "vcs_info": {"vcs": "git", "commit_id": INSTALLED},
        },
    )
    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=lambda _: pytest.fail("must not fetch"))
    assert result["status"] == "blocked-client-not-installed"
    assert result["receipt"] is None


def test_receipt_fallback_prefers_canonical_origin_over_first_candidate(tmp_path: Path) -> None:
    receipt(
        tmp_path,
        fallback=True,
        data={
            "url": "https://github.com/example/tooling-releases-client",
            "vcs_info": {"vcs": "git", "commit_id": INSTALLED},
        },
    )
    canonical = tmp_path / "z-tool" / "lib/python3.14/site-packages/client.dist-info/direct_url.json"
    canonical.parent.mkdir(parents=True)
    canonical.write_text(
        json.dumps(
            {
                "url": "https://github.com/Apache/Tooling-Releases-Client/",
                "vcs_info": {"vcs": "git", "commit_id": INSTALLED},
            }
        ),
        encoding="utf-8",
    )
    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=lambda _: {"status": "ahead"})
    assert result["status"] == "ok-ahead" and result["receipt"] == str(canonical)


def test_windows_uv_tool_layout_is_discovered(tmp_path: Path) -> None:
    path = receipt(tmp_path, windows=True)
    result = check.check(BASELINE, tools_dir=tmp_path, fetch_compare=lambda _: {"status": "ahead"})
    assert result["status"] == "ok-ahead" and result["receipt"] == str(path)


def test_receipt_path_is_injectable(tmp_path: Path) -> None:
    path = receipt(tmp_path)
    result = check.check(
        BASELINE,
        receipt_path=path,
        fetch_compare=lambda _: {"status": "identical"},
    )
    assert result["status"] == "ok-identical" and result["receipt"] == str(path)


def test_cli_reads_baseline_and_reports_a_blocker(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    preflight = tmp_path / "preflight.json"
    preflight.write_text(json.dumps({"values": {"atr_client_min_commit": BASELINE}}), encoding="utf-8")
    assert cli.main(["atr-client", "check", "--preflight", str(preflight), "--tools-dir", str(tmp_path)]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "blocked-client-not-installed"


@pytest.mark.parametrize("value", [None, "", "<atr-client-min-commit>", "TODO: set the ATR commit"])
def test_cli_present_unset_baseline_skips(
    value: str | None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    preflight = tmp_path / "preflight.json"
    preflight.write_text(json.dumps({"values": {"atr_client_min_commit": value}}), encoding="utf-8")
    assert cli.main(["atr-client", "check", "--preflight", str(preflight), "--tools-dir", str(tmp_path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "skipped"
    assert out["ok"] is True and out["blockers"] == []


def test_cli_missing_baseline_key_returns_blocker_result(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    preflight = tmp_path / "preflight.json"
    preflight.write_text(json.dumps({"values": {}}), encoding="utf-8")
    assert cli.main(["atr-client", "check", "--preflight", str(preflight), "--tools-dir", str(tmp_path)]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "blocked-invalid-preflight"
    assert out["ok"] is False and out["blockers"]
    assert out["baseline"] is None
    assert set(out) == {
        "ok",
        "status",
        "message",
        "blockers",
        "warnings",
        "baseline",
        "installed_commit",
        "receipt",
        "upgrade_command",
    }


@pytest.mark.parametrize(
    "contents",
    [
        None,
        "not JSON",
        json.dumps({}),
        json.dumps({"values": []}),
    ],
    ids=["missing-file", "invalid-json", "missing-values", "non-dict-values"],
)
def test_cli_bad_preflight_input_returns_blocker_result(
    contents: str | None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    preflight = tmp_path / "preflight.json"
    if contents is not None:
        preflight.write_text(contents, encoding="utf-8")
    assert cli.main(["atr-client", "check", "--preflight", str(preflight), "--tools-dir", str(tmp_path)]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "blocked-invalid-preflight"
    assert out["ok"] is False and out["blockers"]
    assert out["warnings"] == []
    assert set(out) == {
        "ok",
        "status",
        "message",
        "blockers",
        "warnings",
        "baseline",
        "installed_commit",
        "receipt",
        "upgrade_command",
    }


def test_cli_utf16le_preflight_returns_blocker_result(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    preflight = tmp_path / "preflight.json"
    contents = json.dumps({"values": {"atr_client_min_commit": BASELINE}})
    preflight.write_bytes(b"\xff\xfe" + contents.encode("utf-16-le"))
    assert cli.main(["atr-client", "check", "--preflight", str(preflight), "--tools-dir", str(tmp_path)]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "blocked-invalid-preflight"
    assert out["ok"] is False and out["blockers"]


def test_all_six_atr_skill_preflights_keep_the_blocking_guard() -> None:
    root = Path(__file__).resolve().parents[3]
    shared = root / "plugins/magpie-release-management/atr-client-preflight.md"
    assert shared.is_file(), f"missing shared ATR client pre-flight: {shared}"
    for skill in ("rc-cut", "vote-draft", "vote-tally", "promote", "archive-sweep", "keys-sync"):
        path = root / "plugins/magpie-release-management/skills" / skill / "SKILL.md"
        assert path.is_file(), f"missing ATR-backed skill: {path}"
        text = path.read_text(encoding="utf-8")
        assert "(../../atr-client-preflight.md)" in text, f"{path} lost the shipped ATR client check"
        assert re.search(r"Before (emitting )?any `atr` command", text), f"{path} lost the ATR client guard"
        assert re.search(r"stop on (any blocker|its blockers)", text), (
            f"{path} no longer stops on an ATR client blocker"
        )
    shared_text = shared.read_text(encoding="utf-8")
    command = (
        'UV_CACHE_DIR="$HOME/.local/share/apache-magpie/release-management/uv-cache" '
        "uvx --from ~/.claude/magpie/security-tools/release-management release-management atr-client check"
    )
    mirror = root / "docs/release-management/atr-client-preflight.md"
    for text in (shared_text, mirror.read_text(encoding="utf-8")):
        assert command in text, "the command no longer starts the installed plugin's copy"
    assert "in their own terminal" in shared_text, "the shared check no longer hands the check to the RM"
    assert "same machine and in the same environment where they will run `atr`" in shared_text, (
        "the shared check no longer names the RM's `atr` environment"
    )
    rc_cut = (root / "plugins/magpie-release-management/skills/rc-cut/SKILL.md").read_text(encoding="utf-8")
    assert "do not emit the first `atr` command until the checker result comes back" in rc_cut, (
        "rc-cut no longer waits for the ATR client checker before its first ATR command"
    )
