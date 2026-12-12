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

"""Tests for `tools/dev/sync-forbidden-terms.py`."""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "sync-forbidden-terms.py"
REPO_ROOT = Path(__file__).resolve().parents[3]
TARGET_TS = REPO_ROOT / "plugins" / "magpie-security" / "hooks" / "forbidden-terms.ts"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sync_forbidden_terms", _SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_terms_match_canonical_publication_terms() -> None:
    mod = _load()
    terms = mod.generate_terms_data()
    assert len(terms) >= 19
    names = {t["name"] for t in terms}
    assert "CVE id" in names
    assert "CVE" in names
    assert "vulnerability" in names
    assert "security fix" in names
    assert "advisory" in names
    assert "exploit" in names
    assert "SSRF" in names
    assert "buffer overflow" in names
    assert "use-after-free" in names


def test_both_targets_carry_the_framework_exemption_data() -> None:
    mod = _load()
    data = mod.generate_terms_data()
    for content in (mod.generate_ts_content(data), mod.generate_py_content(data)):
        assert 'FRAMEWORK_REPO = "apache/magpie"' in content
        assert '"github-advisory.md",' in content
        assert '"dependency-vulnerability-audit",' in content
        assert "ALWAYS_SCANNED_TERMS" in content and '"CVE id", "security fix"' in content
        assert "FRAMEWORK_ALLOWED_TERMS" in content


def test_generated_python_target_is_importable_and_matches_the_source(tmp_path: Path) -> None:
    mod = _load()
    target = tmp_path / "forbidden_terms.py"
    target.write_text(mod.generate_py_content(mod.generate_terms_data()), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("generated_forbidden_terms", target)
    assert spec and spec.loader
    generated = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generated)
    assert generated.DEFAULT_TERMS == mod.DEFAULT_TERMS
    assert generated.FRAMEWORK_REPO == mod.FRAMEWORK_REPO
    assert generated.FRAMEWORK_IDENTIFIERS == mod.FRAMEWORK_IDENTIFIERS
    assert generated.ALWAYS_SCANNED_TERMS == mod.ALWAYS_SCANNED_TERMS
    assert generated.FRAMEWORK_ALLOWED_TERMS == mod.FRAMEWORK_ALLOWED_TERMS == ("CVE",)


def test_framework_allowed_terms_reach_the_ts_target() -> None:
    mod = _load()
    content = mod.generate_ts_content(mod.generate_terms_data())
    assert 'export const FRAMEWORK_ALLOWED_TERMS: ReadonlyArray<string> = ["CVE"];' in content


def test_an_always_scanned_label_cannot_be_allowed(monkeypatch) -> None:
    mod = _load()
    mod.check_framework_allowed_terms()
    monkeypatch.setattr(mod, "FRAMEWORK_ALLOWED_TERMS", ("CVE", "CVE id"))
    with pytest.raises(ValueError, match="always-scanned"):
        mod.check_framework_allowed_terms()


def test_an_unknown_label_cannot_be_allowed(monkeypatch) -> None:
    mod = _load()
    monkeypatch.setattr(mod, "FRAMEWORK_ALLOWED_TERMS", ("no such term",))
    with pytest.raises(ValueError, match="not in DEFAULT_TERMS"):
        mod.check_framework_allowed_terms()


def test_sync_script_check_passes_on_current_tree() -> None:
    result = subprocess.run(
        [sys.executable, str(_SCRIPT), "--check"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"sync-forbidden-terms --check failed: {result.stderr}"


def test_sync_script_check_fails_on_ts_drift(tmp_path: Path, monkeypatch) -> None:
    mod = _load()
    fake_ts = tmp_path / "forbidden-terms.ts"
    fake_ts.write_text("// drifted\n", encoding="utf-8")

    monkeypatch.setattr(mod, "TARGET_TS", fake_ts)
    monkeypatch.setattr(sys, "argv", [str(_SCRIPT), "--check"])
    assert mod.main() == 1
