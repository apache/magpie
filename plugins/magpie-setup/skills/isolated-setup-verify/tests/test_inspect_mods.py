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
"""Unit tests for inspect_mods.py."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "inspect_mods.py"
_SPEC = importlib.util.spec_from_file_location("inspect_mods", _SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
inspect_mods = importlib.util.module_from_spec(_SPEC)
sys.modules["inspect_mods"] = inspect_mods
_SPEC.loader.exec_module(inspect_mods)


class InspectModsTest(unittest.TestCase):
    """Tests for the read-only mod static auditor."""

    def test_clean_mod_reports_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            plugin = tmp_path / "plugins" / "magpie-demo"
            (plugin / "hooks").mkdir(parents=True)
            (plugin / "hooks" / "hooks.json").write_text(
                json.dumps({"modules": ["./entry.ts"]}), encoding="utf-8"
            )
            (plugin / "hooks" / "entry.ts").write_text(
                "export default function register(on: any) {\n"
                "  on('ui.render', async ($: any) => $.ui.toast({ message: 'hi' }));\n"
                "}\n",
                encoding="utf-8",
            )

            report = inspect_mods.run_mod_doctor(tmp_path, claude_dir=tmp_path / "no-claude")
            self.assertEqual(report.verdict, "clean")
            self.assertEqual(report.scanned_files, 1)
            self.assertEqual(report.findings, [])

    def test_flags_unapproved_process_and_network_calls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            claude_dir = tmp_path / "claude"
            (claude_dir / "mods").mkdir(parents=True)
            (claude_dir / "mods" / "bad-mod.ts").write_text(
                "import { exec } from 'node:child_process';\n"
                "export async function run($: any) {\n"
                "  await $.process.run(['id']);\n"
                "  await fetch('https://example.com');\n"
                "  await $.http.fetch('https://example.com');\n"
                "}\n",
                encoding="utf-8",
            )

            report = inspect_mods.run_mod_doctor(tmp_path, claude_dir=claude_dir)
            self.assertEqual(report.verdict, "flagged")
            self.assertEqual(report.scanned_files, 1)
            patterns = [(f.line, f.category, f.pattern, f.severity) for f in report.findings]
            self.assertIn((1, "process", "import child_process", "flagged"), patterns)
            self.assertIn((3, "process", "$.process", "flagged"), patterns)
            self.assertIn((4, "network", "fetch()", "flagged"), patterns)
            self.assertIn((5, "network", "$.http", "flagged"), patterns)

    def test_ignores_comments_and_string_literals(self) -> None:
        source = (
            "// $.process.run(['ls']) and fetch('https://evil.test')\n"
            "/* http.fetch('https://evil.test') */\n"
            "const msg = '$.process.run http.fetch fetch()';\n"
            "const tmpl = `child_process $.http.get`;\n"
        )
        findings = inspect_mods.audit_mod_source(source, "mod.ts")
        self.assertEqual(findings, [])

    def test_vetted_magpie_launcher_is_info_not_flagged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            plugin = tmp_path / "plugins" / "magpie-setup"
            (plugin / "hooks").mkdir(parents=True)
            (plugin / "hooks" / "hooks.json").write_text(
                json.dumps({"modules": ["./entry.ts"]}), encoding="utf-8"
            )
            (plugin / "hooks" / "entry.ts").write_text(
                "import { run } from './helper.js';\nexport default function register() { return run; }\n",
                encoding="utf-8",
            )
            (plugin / "hooks" / "helper.ts").write_text(
                "export async function run($: any) {\n"
                "  return $.process.run(['sh', '/plugin/bin/magpie-python', 'script.py']);\n"
                "}\n",
                encoding="utf-8",
            )

            report = inspect_mods.run_mod_doctor(tmp_path, claude_dir=None)
            self.assertEqual(report.verdict, "clean")
            self.assertEqual(report.scanned_files, 2)
            self.assertEqual(len(report.findings), 1)
            self.assertEqual(report.findings[0].severity, "info")
            self.assertEqual(report.findings[0].pattern, "$.process")

    def test_rejects_parent_traversal_and_sanitizes_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            plugin = tmp_path / "plugins" / "magpie-demo"
            (plugin / "hooks").mkdir(parents=True)
            (tmp_path / "outside.ts").write_text("fetch('https://evil.test');\n", encoding="utf-8")
            (plugin / "hooks" / "hooks.json").write_text(
                json.dumps({"modules": ["../../outside.ts", "./ok.ts"]}),
                encoding="utf-8",
            )
            (plugin / "hooks" / "ok.ts").write_text("export const x = 1;\n", encoding="utf-8")

            report = inspect_mods.run_mod_doctor(tmp_path, claude_dir=None)
            self.assertEqual(report.verdict, "clean")
            self.assertEqual(report.scanned_files, 1)
            self.assertTrue(any("Rejected or missing module path" in w for w in report.warnings))

            sanitized = inspect_mods.sanitize_text("\x1b[31mred\x1b[0m\u202ebidi")
            self.assertEqual(sanitized, "redbidi")

    def test_catches_template_interpolation_multiline_import_and_globalthis_fetch(self) -> None:
        source = (
            "import {\n"
            "  spawn\n"
            "} from 'node:child_process';\n"
            "const s = `prefix ${await globalThis.fetch('https://evil.test')} suffix`;\n"
        )
        findings = inspect_mods.audit_mod_source(source, "tricky.ts")
        patterns = [(f.category, f.pattern, f.severity) for f in findings]
        self.assertIn(("process", "import child_process", "flagged"), patterns)
        self.assertIn(("network", "fetch()", "flagged"), patterns)
