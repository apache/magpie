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
"""Check the uv-installed ATR client against a configured commit baseline."""

import json
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

REPOSITORY = "apache/tooling-releases-client"
UPGRADE_COMMAND = 'uv tool install --force "apache-trusted-releases @ git+https://github.com/apache/tooling-releases-client"'
COMMIT = re.compile(r"^[0-9a-fA-F]{7,40}$")
SCP_GITHUB_URL = re.compile(
    r"git@github\.com:(?P<path>[^?#]+)",
    re.IGNORECASE,
)
FetchCompare = Callable[[str], Mapping[str, Any]]


def _result(
    status: str,
    message: str,
    *,
    baseline: str | None = None,
    installed_commit: str | None = None,
    receipt: Path | None = None,
    blocker: bool = False,
    warning: bool = False,
    upgrade: bool = False,
) -> dict[str, Any]:
    return {
        "ok": not blocker,
        "status": status,
        "message": message,
        "blockers": [message] if blocker else [],
        "warnings": [message] if warning else [],
        "baseline": baseline,
        "installed_commit": installed_commit,
        "receipt": str(receipt) if receipt else None,
        "upgrade_command": UPGRADE_COMMAND if upgrade else None,
    }


def _unset(value: Any) -> bool:
    if value is None:
        return True
    if not isinstance(value, str):
        return False
    stripped = value.strip()
    return not stripped or bool(re.fullmatch(r"<[^<>]+>", stripped)) or "TODO" in stripped


def _uv_tools_dir() -> Path:
    completed = subprocess.run(
        ["uv", "tool", "dir"],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )
    return Path(completed.stdout.strip())


def _read_receipt(path: Path) -> Mapping[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except OSError, json.JSONDecodeError, UnicodeDecodeError:
        return None
    return value if isinstance(value, dict) else None


def _repository_path(url: Any) -> str | None:
    if not isinstance(url, str):
        return None
    value = url.strip()
    had_git_prefix = value.startswith("git+")
    if had_git_prefix:
        value = value[4:]

    scp_match = SCP_GITHUB_URL.fullmatch(value)
    if scp_match:
        if had_git_prefix:
            return None
        path = f"/{scp_match.group('path')}"
    else:
        try:
            parsed = urllib.parse.urlsplit(value)
            invalid_authority = parsed.password is not None or parsed.port is not None
        except ValueError:
            return None
        if (
            parsed.scheme not in {"https", "ssh"}
            or parsed.hostname != "github.com"
            or invalid_authority
            or parsed.query
            or parsed.fragment
        ):
            return None
        if parsed.scheme == "https" and parsed.username is not None:
            return None
        if parsed.scheme == "ssh" and parsed.username not in {None, "git"}:
            return None
        path = parsed.path

    return path.removesuffix("/").removesuffix(".git")


def _is_repository_origin(url: Any) -> bool:
    path = _repository_path(url)
    return path is not None and path.casefold() == f"/{REPOSITORY}".casefold()


def _is_client_receipt_candidate(url: Any) -> bool:
    path = _repository_path(url)
    if path is None:
        if not isinstance(url, str):
            return False
        try:
            path = urllib.parse.urlsplit(url).path
        except ValueError:
            return False
        path = path.rstrip("/").removesuffix(".git")
    name = path.rsplit("/", 1)[-1].casefold()
    repository_name = REPOSITORY.rsplit("/", 1)[-1].casefold()
    return name == repository_name or name.startswith(f"{repository_name}-")


def _receipt_paths(venv: Path, distribution: str) -> list[Path]:
    return sorted(
        [
            *venv.glob(f"lib/python*/site-packages/{distribution}/direct_url.json"),
            *venv.glob(f"Lib/site-packages/{distribution}/direct_url.json"),
        ]
    )


def _receipt(tools_dir: Path) -> tuple[Path | None, Mapping[str, Any] | None, bool]:
    venv = tools_dir / "apache-trusted-releases"
    preferred = _receipt_paths(venv, "apache_trusted_releases-*.dist-info")
    for path in preferred:
        data = _read_receipt(path)
        if data is not None:
            return path, data, True

    installed = venv.is_dir()
    if installed:
        return None, None, True

    fallback = sorted(
        [
            *tools_dir.glob("*/lib/python*/site-packages/*.dist-info/direct_url.json"),
            *tools_dir.glob("*/Lib/site-packages/*.dist-info/direct_url.json"),
        ]
    )
    candidates: list[tuple[Path, Mapping[str, Any]]] = []
    for path in fallback:
        data = _read_receipt(path)
        if data is None:
            continue
        if _is_client_receipt_candidate(data.get("url")):
            candidates.append((path, data))
    for path, data in candidates:
        if _is_repository_origin(data.get("url")):
            return path, data, True
    if candidates:
        path, data = candidates[0]
        return path, data, True
    return None, None, False


def github_compare(url: str) -> Mapping[str, Any]:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "apache-magpie-release-management"},
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        value = json.load(response)
    if not isinstance(value, dict):
        raise ValueError("GitHub compare response is not a JSON object")
    return value


def check(
    minimum_commit: Any,
    *,
    tools_dir: Path | None = None,
    receipt_path: Path | None = None,
    fetch_compare: FetchCompare = github_compare,
) -> dict[str, Any]:
    """Return the installed ATR client's relationship to ``minimum_commit``."""
    if _unset(minimum_commit):
        return _result(
            "skipped",
            "ATR client baseline check skipped: `atr_client_min_commit` is unset, empty, or still a template placeholder.",
        )
    if not isinstance(minimum_commit, str) or not COMMIT.fullmatch(minimum_commit):
        return _result(
            "blocked-invalid-baseline",
            f"ATR client baseline check blocked: `atr_client_min_commit` must be a 7-40 character hexadecimal commit, got {minimum_commit!r}.",
            blocker=True,
        )
    baseline = minimum_commit.lower()

    if receipt_path is not None:
        receipt, direct_url, installed = receipt_path, _read_receipt(receipt_path), True
    elif tools_dir is None:
        try:
            tools_dir = _uv_tools_dir()
        except (OSError, subprocess.SubprocessError) as exc:
            return _result(
                "blocked-client-not-installed",
                f"ATR client baseline check blocked: could not locate uv's tool directory ({exc}). Install or upgrade the client with: {UPGRADE_COMMAND}",
                baseline=baseline,
                blocker=True,
                upgrade=True,
            )

        receipt, direct_url, installed = _receipt(tools_dir)
    else:
        receipt, direct_url, installed = _receipt(tools_dir)
    if receipt is None or direct_url is None:
        detail = "its uv receipt is missing" if installed else "the client is not installed as a uv tool"
        return _result(
            "blocked-receipt-missing" if installed else "blocked-client-not-installed",
            f"ATR client baseline check blocked: {detail}. Install or upgrade it with: {UPGRADE_COMMAND}",
            baseline=baseline,
            blocker=True,
            upgrade=True,
        )

    if not _is_repository_origin(direct_url.get("url")):
        return _result(
            "blocked-unverifiable-receipt",
            "ATR client baseline check blocked: the uv receipt does not identify the canonical "
            f"https://github.com/{REPOSITORY} origin. Reinstall it with: {UPGRADE_COMMAND}",
            baseline=baseline,
            receipt=receipt,
            blocker=True,
            upgrade=True,
        )

    vcs_info = direct_url.get("vcs_info")
    installed_commit = vcs_info.get("commit_id") if isinstance(vcs_info, dict) else None
    if not isinstance(installed_commit, str) or not COMMIT.fullmatch(installed_commit):
        return _result(
            "blocked-unverifiable-receipt",
            "ATR client baseline check blocked: the uv receipt has no verifiable `vcs_info.commit_id` "
            f"(the client may have been installed from a path or wheel). Reinstall it with: {UPGRADE_COMMAND}",
            baseline=baseline,
            receipt=receipt,
            blocker=True,
            upgrade=True,
        )
    installed_commit = installed_commit.lower()
    compare_url = f"https://api.github.com/repos/{REPOSITORY}/compare/{baseline}...{installed_commit}"
    manual_url = f"https://github.com/{REPOSITORY}/compare/{baseline}...{installed_commit}"
    try:
        comparison = fetch_compare(compare_url)
        compare_status = comparison.get("status")
    except urllib.error.HTTPError as exc:
        if exc.code in {404, 422}:
            return _result(
                "blocked-unverifiable-commit",
                "ATR client baseline check blocked: GitHub could not compare the configured baseline "
                f"with the installed commit (HTTP {exc.code}). Correct the baseline or reinstall the "
                f"client from https://github.com/{REPOSITORY} before using `atr` commands.",
                baseline=baseline,
                installed_commit=installed_commit,
                receipt=receipt,
                blocker=True,
            )
        return _result(
            "warning-compare-unavailable",
            "ATR client baseline could not be verified with GitHub's compare API "
            f"(HTTP {exc.code}). Check {manual_url} by hand before using `atr` commands.",
            baseline=baseline,
            installed_commit=installed_commit,
            receipt=receipt,
            warning=True,
        )
    except Exception as exc:
        return _result(
            "warning-compare-unavailable",
            "ATR client baseline could not be verified with GitHub's compare API "
            f"({exc}). Check {manual_url} by hand before using `atr` commands.",
            baseline=baseline,
            installed_commit=installed_commit,
            receipt=receipt,
            warning=True,
        )

    if compare_status in {"ahead", "identical"}:
        return _result(
            f"ok-{compare_status}",
            f"ATR client commit {installed_commit} is {compare_status} relative to required baseline {baseline}.",
            baseline=baseline,
            installed_commit=installed_commit,
            receipt=receipt,
        )
    if compare_status in {"behind", "diverged"}:
        return _result(
            f"blocked-{compare_status}",
            f"ATR client commit {installed_commit} is {compare_status} relative to required baseline {baseline}. "
            f"Upgrade it with: {UPGRADE_COMMAND}",
            baseline=baseline,
            installed_commit=installed_commit,
            receipt=receipt,
            blocker=True,
            upgrade=True,
        )
    return _result(
        "warning-compare-unknown",
        f"ATR client baseline could not be verified: GitHub compare returned status {compare_status!r}. "
        f"Check {manual_url} by hand before using `atr` commands.",
        baseline=baseline,
        installed_commit=installed_commit,
        receipt=receipt,
        warning=True,
    )
