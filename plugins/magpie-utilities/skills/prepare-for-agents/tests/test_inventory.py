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

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import override

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import inventory


def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def checks(inv: dict) -> dict[str, str]:
    return {c["id"]: c["status"] for c in inv["checks"]}


class InventoryTest(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    @override
    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_empty_repo_is_init_with_everything_missing(self) -> None:
        inv = inventory.inventory(self.root)
        self.assertEqual(inv["mode"], "init")
        got = checks(inv)
        for cid in (
            "magpie-adopted",
            "agents-md",
            "contributing",
            "ai-policy",
            "pr-disclosure",
            "local-hooks",
        ):
            self.assertEqual(got[cid], "missing", cid)
        # No project skills: the skill checks are not reported at all.
        self.assertNotIn("own-skills-budget", got)

    def test_adopted_repo_is_update(self) -> None:
        write(
            self.root,
            ".claude/settings.json",
            json.dumps({"enabledPlugins": {"magpie-setup@apache-magpie": True, "other@x": True}}),
        )
        inv = inventory.inventory(self.root)
        self.assertEqual(inv["mode"], "update")
        self.assertEqual(inv["magpie"]["settings_floor"], ["magpie-setup@apache-magpie"])
        self.assertEqual(checks(inv)["magpie-adopted"], "ok")

    def test_copied_claude_md_is_flagged_and_symlink_or_import_is_not(self) -> None:
        write(self.root, "AGENTS.md", "# Agents\n\nRun the tests.\n")
        write(self.root, "CLAUDE.md", "# Agents\n\nRun the tests.\n")
        got = inventory.inventory(self.root)
        self.assertEqual(checks(got)["instructions-single-source"], "improve")
        self.assertIn("copy of AGENTS.md", got["checks"][3]["evidence"])

        (self.root / "CLAUDE.md").unlink()
        write(self.root, "CLAUDE.md", "@AGENTS.md\n")
        self.assertEqual(checks(inventory.inventory(self.root))["instructions-single-source"], "ok")

        (self.root / "CLAUDE.md").unlink()
        os.symlink("AGENTS.md", self.root / "CLAUDE.md")
        self.assertEqual(checks(inventory.inventory(self.root))["instructions-single-source"], "ok")

    def test_separate_copilot_instructions_need_consolidation(self) -> None:
        write(self.root, "AGENTS.md", "# Agents\n")
        write(self.root, ".github/copilot-instructions.md", "Use tabs.\n")
        self.assertEqual(checks(inventory.inventory(self.root))["instructions-single-source"], "improve")

    def test_oversized_agents_md(self) -> None:
        write(self.root, "AGENTS.md", "x" * (inventory.INSTRUCTION_WARN_CHARS + 1))
        self.assertEqual(checks(inventory.inventory(self.root))["agents-md"], "improve")

    def test_own_skills_budget_and_diverged_copies(self) -> None:
        fm = "---\nname: release\ndescription: >-\n  " + "word " * 300 + "\n---\n\nBody.\n"
        write(self.root, ".claude/skills/release/SKILL.md", fm)
        write(self.root, ".agents/skills/release/SKILL.md", fm + "Extra line.\n")
        write(self.root, ".agents/skills/magpie-setup/SKILL.md", "---\nname: setup\n---\n")
        inv = inventory.inventory(self.root)
        got = checks(inv)
        self.assertEqual(got["own-skills-budget"], "improve")
        self.assertEqual(got["skills-single-source"], "improve")
        self.assertEqual(got["own-skill-evals"], "missing")
        drift = next(c for c in inv["checks"] if c["id"] == "skills-single-source")
        self.assertIn("diverged copies", drift["evidence"])
        agents_dir = next(d for d in inv["skill_dirs"] if d["path"] == ".agents/skills")
        self.assertEqual(agents_dir["magpie_skills"], 1)
        self.assertEqual(agents_dir["own_skills"], ["release"])

    def test_relayed_skill_is_one_source(self) -> None:
        write(self.root, ".agents/skills/release/SKILL.md", "---\nname: release\ndescription: Cut it.\n---\n")
        (self.root / ".claude/skills").mkdir(parents=True)
        os.symlink("../../.agents/skills/release", self.root / ".claude/skills/release")
        got = checks(inventory.inventory(self.root))
        self.assertEqual(got["skills-single-source"], "ok")
        self.assertEqual(got["own-skills-budget"], "ok")

    def test_ai_policy_and_pr_disclosure(self) -> None:
        write(self.root, "CONTRIBUTING.md", "AI-assisted commits carry a Generated-by trailer.\n")
        write(self.root, ".github/pull_request_template.md", "- [ ] Generative AI tooling was used\n")
        got = checks(inventory.inventory(self.root))
        self.assertEqual(got["ai-policy"], "ok")
        self.assertEqual(got["pr-disclosure"], "ok")

        write(self.root, ".github/pull_request_template.md", "## Summary\n")
        self.assertEqual(checks(inventory.inventory(self.root))["pr-disclosure"], "improve")

    def test_symlink_out_of_the_root_is_not_read(self) -> None:
        with tempfile.TemporaryDirectory() as outside:
            secret = Path(outside) / "secret.md"
            secret.write_text("@AGENTS.md\nsecret\n")
            os.symlink(secret, self.root / "CLAUDE.md")
            entry = inventory.inventory(self.root)["instruction_files"][0]
        self.assertEqual(entry["target"], "<outside the repository>")
        self.assertNotIn("chars", entry)

    def test_main_prints_json(self) -> None:
        import contextlib
        import io

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = inventory.main([str(self.root)])
        self.assertEqual(rc, 0)
        self.assertIn("checks", json.loads(buf.getvalue()))
        self.assertEqual(inventory.main([str(self.root / "nope")]), 2)


if __name__ == "__main__":
    unittest.main()
