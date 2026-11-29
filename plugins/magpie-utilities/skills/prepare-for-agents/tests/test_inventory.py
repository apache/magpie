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

import contextlib
import io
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


def skill(name: str, description: str = "Do the thing.", body: str = "Body.\n") -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n{body}"


def checks(inv: dict) -> dict[str, str]:
    return {c["id"]: c["status"] for c in inv["checks"]}


def evidence(inv: dict, cid: str) -> str:
    return next(c["evidence"] for c in inv["checks"] if c["id"] == cid)


class InventoryTest(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self._outside = tempfile.TemporaryDirectory()
        self.outside = Path(self._outside.name).resolve()

    @override
    def tearDown(self) -> None:
        self._tmp.cleanup()
        self._outside.cleanup()

    def inv(self) -> dict:
        return inventory.inventory(self.root)

    # -- mode and adoption ---------------------------------------------------

    def test_empty_repo_is_init_with_everything_missing(self) -> None:
        inv = self.inv()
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
        self.assertNotIn("own-skills-budget", got)
        self.assertNotIn("links-inside-repo", got)

    def test_adopted_repo_is_update(self) -> None:
        write(
            self.root,
            ".claude/settings.json",
            json.dumps({"enabledPlugins": {"magpie-setup@apache-magpie": True, "other@x": True}}),
        )
        inv = self.inv()
        self.assertEqual(inv["mode"], "update")
        self.assertEqual(inv["magpie"]["settings_floor"], ["magpie-setup@apache-magpie"])
        self.assertEqual(checks(inv)["magpie-adopted"], "ok")

    # -- containment -------------------------------------------------------

    def test_skill_dir_linked_outside_is_not_listed(self) -> None:
        write(self.outside, "secret-skill/SKILL.md", skill("secret-skill"))
        (self.root / ".agents").mkdir()
        os.symlink(self.outside, self.root / ".agents/skills")
        inv = self.inv()
        self.assertEqual(inv["own_skills"], [])
        self.assertEqual(inv["skill_dirs"], [])
        self.assertNotIn("secret-skill", json.dumps(inv))
        self.assertEqual(inv["skipped_links"], {".agents/skills": "points outside the repository"})
        self.assertEqual(checks(inv)["links-inside-repo"], "improve")

    def test_skill_entry_linked_outside_is_not_read(self) -> None:
        write(self.outside, "ext/SKILL.md", skill("ext"))
        (self.root / ".agents/skills").mkdir(parents=True)
        os.symlink(self.outside / "ext", self.root / ".agents/skills/ext")
        inv = self.inv()
        self.assertEqual(inv["own_skills"], [])
        self.assertIn(".agents/skills/ext", inv["skipped_links"])

    def test_instruction_dir_linked_outside_is_not_walked(self) -> None:
        write(self.outside, "rule.mdc", "Use tabs.\n")
        (self.root / ".cursor").mkdir()
        os.symlink(self.outside, self.root / ".cursor/rules")
        inv = self.inv()
        self.assertEqual(inv["instruction_files"], [])
        self.assertIn(".cursor/rules", inv["skipped_links"])

    def test_broken_or_outside_agents_md_counts_as_missing(self) -> None:
        os.symlink("nowhere.md", self.root / "AGENTS.md")
        inv = self.inv()
        self.assertEqual(checks(inv)["agents-md"], "missing")
        self.assertEqual(inv["mode"], "init")
        self.assertEqual(inv["skipped_links"], {"AGENTS.md": "broken or looping link"})

        (self.root / "AGENTS.md").unlink()
        write(self.outside, "AGENTS.md", "@AGENTS.md\nsecret\n")
        os.symlink(self.outside / "AGENTS.md", self.root / "AGENTS.md")
        inv = self.inv()
        self.assertEqual(checks(inv)["agents-md"], "missing")
        self.assertNotIn("secret", json.dumps(inv))

    def test_looping_link_does_not_crash(self) -> None:
        os.symlink("CLAUDE.md", self.root / "CLAUDE.md")
        (self.root / ".github").mkdir()
        os.symlink("workflows", self.root / ".github/workflows")
        inv = self.inv()
        self.assertIn("CLAUDE.md", inv["skipped_links"])
        self.assertEqual(inv["workflows"], [])

    def test_nested_checkout_is_not_scanned(self) -> None:
        write(self.root, "sub/AGENTS.md", "# Sub\n")
        write(self.root, "worktree/.git", "gitdir: elsewhere\n")
        write(self.root, "worktree/AGENTS.md", "# Other checkout\n")
        self.assertEqual(self.inv()["nested_agents_md"], ["sub/AGENTS.md"])

    # -- instruction files -------------------------------------------------

    def test_copied_claude_md_is_flagged_and_symlink_or_import_is_not(self) -> None:
        write(self.root, "AGENTS.md", "# Agents\n\nRun the tests.\n")
        write(self.root, "CLAUDE.md", "# Agents\n\nRun the tests.\n")
        inv = self.inv()
        self.assertEqual(checks(inv)["instructions-single-source"], "improve")
        self.assertIn("copy of AGENTS.md", evidence(inv, "instructions-single-source"))

        (self.root / "CLAUDE.md").unlink()
        write(self.root, "CLAUDE.md", "@AGENTS.md\n")
        self.assertEqual(checks(self.inv())["instructions-single-source"], "ok")

        (self.root / "CLAUDE.md").unlink()
        os.symlink("AGENTS.md", self.root / "CLAUDE.md")
        self.assertEqual(checks(self.inv())["instructions-single-source"], "ok")

    def test_relative_import_from_subdirectory(self) -> None:
        write(self.root, "AGENTS.md", "# Agents\n")
        write(self.root, ".claude/CLAUDE.md", "@../AGENTS.md\n")
        self.assertEqual(checks(self.inv())["instructions-single-source"], "ok")

    def test_imports_are_resolved_inside_the_root(self) -> None:
        write(self.outside, "AGENTS.md", "# Elsewhere\n")
        write(self.root, "AGENTS.md", "# Agents\n")
        write(self.root, "CLAUDE.md", f"@{self.outside / 'AGENTS.md'}\n")
        self.assertEqual(checks(self.inv())["instructions-single-source"], "improve")

        write(self.root, "CLAUDE.md", "@AGENTS.md\x00\nRules.\n")
        self.assertEqual(checks(self.inv())["instructions-single-source"], "improve")

    def test_import_of_an_agents_md_that_leaves_the_root_is_not_linked(self) -> None:
        write(self.outside, "AGENTS.md", "# Elsewhere\n")
        os.symlink(self.outside / "AGENTS.md", self.root / "AGENTS.md")
        write(self.root, "CLAUDE.md", "@AGENTS.md\n")
        inv = self.inv()
        self.assertFalse(
            next(f for f in inv["instruction_files"] if f["path"] == "CLAUDE.md")["imports_agents_md"]
        )

    def test_link_to_an_agents_md_that_is_itself_a_link(self) -> None:
        write(self.root, "docs/AGENTS.md", "# Agents\n")
        os.symlink("docs/AGENTS.md", self.root / "AGENTS.md")
        os.symlink("AGENTS.md", self.root / "CLAUDE.md")
        self.assertEqual(checks(self.inv())["instructions-single-source"], "ok")

    def test_separate_copilot_instructions_need_consolidation(self) -> None:
        write(self.root, "AGENTS.md", "# Agents\n")
        write(self.root, ".github/copilot-instructions.md", "Use tabs.\n")
        self.assertEqual(checks(self.inv())["instructions-single-source"], "improve")

    def test_empty_rules_dir_is_not_flagged(self) -> None:
        write(self.root, "AGENTS.md", "# Agents\n")
        (self.root / ".cursor/rules").mkdir(parents=True)
        self.assertEqual(checks(self.inv())["instructions-single-source"], "ok")
        write(self.root, ".cursor/rules/style.mdc", "Use tabs.\n")
        self.assertEqual(checks(self.inv())["instructions-single-source"], "improve")

    def test_oversized_agents_md(self) -> None:
        write(self.root, "AGENTS.md", "x" * (inventory.INSTRUCTION_WARN_CHARS + 1))
        self.assertEqual(checks(self.inv())["agents-md"], "improve")

    # -- project skills ----------------------------------------------------

    def test_budget_measures_like_optimize_skill(self) -> None:
        preflight = "<!-- BEGIN MAGPIE PREFLIGHT -->\n" + "p" * 30_000 + "\n<!-- END MAGPIE PREFLIGHT -->\n"
        write(self.root, ".agents/skills/lean/SKILL.md", skill("lean", body=preflight + "Short body.\n"))
        inv = self.inv()
        self.assertEqual(checks(inv)["own-skills-budget"], "ok")
        src = inv["own_skills"][0]["sources"][0]
        self.assertLess(src["body_tokens"], 20)

        write(self.root, ".agents/skills/lean/SKILL.md", skill("lean", body="b" * 20_400))
        self.assertEqual(checks(self.inv())["own-skills-budget"], "improve")

    def test_crlf_frontmatter_is_measured(self) -> None:
        text = skill("wordy", description="word " * 300).replace("\n", "\r\n")
        (self.root / ".agents/skills/wordy").mkdir(parents=True)
        (self.root / ".agents/skills/wordy/SKILL.md").write_bytes(text.encode())
        inv = self.inv()
        self.assertGreater(inv["own_skills"][0]["sources"][0]["always_on_tokens"], 200)
        self.assertEqual(checks(inv)["own-skills-budget"], "improve")

    def test_diverged_copies(self) -> None:
        write(self.root, ".claude/skills/release/SKILL.md", skill("release"))
        write(self.root, ".agents/skills/release/SKILL.md", skill("release", body="Extra.\n"))
        write(self.root, ".agents/skills/magpie-setup/SKILL.md", skill("setup"))
        inv = self.inv()
        self.assertEqual(checks(inv)["skills-single-source"], "improve")
        self.assertIn("diverged copies", evidence(inv, "skills-single-source"))
        agents_dir = next(d for d in inv["skill_dirs"] if d["path"] == ".agents/skills")
        self.assertEqual(agents_dir["magpie_skills"], 1)
        self.assertEqual(agents_dir["own_skills"], ["release"])

    def test_same_skill_md_different_scripts_is_diverged(self) -> None:
        for d in (".agents", ".claude"):
            write(self.root, f"{d}/skills/release/SKILL.md", skill("release"))
        write(self.root, ".agents/skills/release/scripts/cut.py", "print(1)\n")
        write(self.root, ".claude/skills/release/scripts/cut.py", "print(2)\n")
        self.assertIn("diverged copies", evidence(self.inv(), "skills-single-source"))

    def test_relayed_skill_is_one_source(self) -> None:
        write(self.root, ".agents/skills/release/SKILL.md", skill("release"))
        (self.root / ".claude/skills").mkdir(parents=True)
        os.symlink("../../.agents/skills/release", self.root / ".claude/skills/release")
        got = checks(self.inv())
        self.assertEqual(got["skills-single-source"], "ok")
        self.assertEqual(got["own-skills-budget"], "ok")

    def test_aliased_skill_directory_is_not_a_second_copy(self) -> None:
        write(self.root, ".agents/skills/release/SKILL.md", skill("release"))
        (self.root / ".claude").mkdir()
        os.symlink("../.agents/skills", self.root / ".claude/skills")
        inv = self.inv()
        self.assertEqual(checks(inv)["skills-single-source"], "ok")
        self.assertIn({"path": ".claude/skills", "alias_of": ".agents/skills"}, inv["skill_dirs"])

    def test_relays_to_a_canonical_tree_elsewhere_are_measured(self) -> None:
        write(self.root, "skills/big/SKILL.md", skill("big", body="b" * 20_400))
        (self.root / ".agents/skills").mkdir(parents=True)
        os.symlink("../../skills/big", self.root / ".agents/skills/big")
        inv = self.inv()
        self.assertEqual(inv["own_skills"][0]["sources"][0]["path"], "skills/big")
        self.assertEqual(checks(inv)["own-skills-budget"], "improve")

    def test_relays_to_two_implementations_are_diverged(self) -> None:
        write(self.root, "impl-a/foo/SKILL.md", skill("foo"))
        write(self.root, "impl-b/foo/SKILL.md", skill("foo", body="Other.\n"))
        for d, impl in ((".agents", "impl-a"), (".claude", "impl-b")):
            (self.root / d / "skills").mkdir(parents=True)
            os.symlink(f"../../{impl}/foo", self.root / d / "skills/foo")
        self.assertIn("diverged copies", evidence(self.inv(), "skills-single-source"))

    def test_own_skill_evals_need_a_suite_per_skill(self) -> None:
        write(self.root, ".agents/skills/release/SKILL.md", skill("release"))
        write(self.root, ".agents/skills/notes/SKILL.md", skill("notes"))
        (self.root / ".apache-magpie-overrides/evals").mkdir(parents=True)
        self.assertEqual(checks(self.inv())["own-skill-evals"], "missing")

        write(
            self.root,
            ".apache-magpie-overrides/evals/release/step-1/fixtures/step-config.json",
            json.dumps({"skill_md": ".agents/skills/release/SKILL.md", "step_heading": "## Step 1"}),
        )
        inv = self.inv()
        self.assertEqual(checks(inv)["own-skill-evals"], "missing")
        self.assertEqual(evidence(inv, "own-skill-evals"), "no eval suite for: notes")

        write(
            self.root,
            ".apache-magpie-overrides/evals/notes/step-1/fixtures/step-config.json",
            json.dumps({"skill_md": ".agents/skills/notes/SKILL.md", "step_heading": "## Step 1"}),
        )
        self.assertEqual(checks(self.inv())["own-skill-evals"], "ok")

    def test_skill_dirs_linked_to_one_tree_elsewhere_are_scanned_once(self) -> None:
        write(self.root, "skills/release/SKILL.md", skill("release"))
        for d in (".agents", ".claude"):
            (self.root / d).mkdir()
            os.symlink("../skills", self.root / d / "skills")
        inv = self.inv()
        self.assertEqual([s["name"] for s in inv["own_skills"]], ["release"])
        self.assertEqual(inv["own_skills"][0]["sources"][0]["path"], "skills/release")
        self.assertIn({"path": ".claude/skills", "alias_of": ".agents/skills"}, inv["skill_dirs"])
        self.assertEqual(checks(inv)["skills-single-source"], "ok")

    def test_difference_past_the_read_cap_is_diverged(self) -> None:
        big = "x" * (inventory.MAX_READ + 10)
        for d, tail in ((".agents", "a"), (".claude", "b")):
            write(self.root, f"{d}/skills/release/SKILL.md", skill("release"))
            write(self.root, f"{d}/skills/release/data.txt", big + tail)
        self.assertIn("diverged copies", evidence(self.inv(), "skills-single-source"))

    def test_copies_too_large_to_hash_are_never_identical(self) -> None:
        for d in (".agents", ".claude"):
            write(self.root, f"{d}/skills/release/SKILL.md", skill("release"))
            for i in range(4):
                write(self.root, f"{d}/skills/release/f{i}.txt", "same\n")
        saved = inventory.MAX_FILES
        inventory.MAX_FILES = 3
        try:
            inv = self.inv()
        finally:
            inventory.MAX_FILES = saved
        self.assertIn("too large to compare in full", evidence(inv, "skills-single-source"))

    def test_links_inside_a_skill_are_part_of_its_hash(self) -> None:
        write(self.root, "data/a.txt", "a\n")
        write(self.root, "data/b.txt", "b\n")
        for d, target in ((".agents", "a.txt"), (".claude", "b.txt")):
            write(self.root, f"{d}/skills/release/SKILL.md", skill("release"))
            os.symlink(f"../../../data/{target}", self.root / d / "skills/release/data.txt")
        self.assertIn("diverged copies", evidence(self.inv(), "skills-single-source"))

    def test_magpie_entry_linked_outside_is_not_counted(self) -> None:
        write(self.outside, "magpie-x/SKILL.md", skill("x"))
        (self.root / ".agents/skills").mkdir(parents=True)
        os.symlink(self.outside / "magpie-x", self.root / ".agents/skills/magpie-x")
        inv = self.inv()
        self.assertEqual(inv["skill_dirs"][0]["magpie_skills"], 0)
        self.assertIn(".agents/skills/magpie-x", inv["skipped_links"])

    def test_skill_md_linked_outside_is_not_a_skill(self) -> None:
        write(self.outside, "SKILL.md", skill("big", body="b" * 30_000))
        (self.root / ".agents/skills/big").mkdir(parents=True)
        os.symlink(self.outside / "SKILL.md", self.root / ".agents/skills/big/SKILL.md")
        inv = self.inv()
        self.assertEqual(inv["own_skills"], [])
        self.assertIn(".agents/skills/big/SKILL.md", inv["skipped_links"])

    def test_linked_subdirectory_leaving_the_root_is_reported(self) -> None:
        write(self.outside, "rule.mdc", "Use tabs.\n")
        write(self.root, ".cursor/rules/style.mdc", "Use spaces.\n")
        os.symlink(self.outside, self.root / ".cursor/rules/shared")
        inv = self.inv()
        self.assertIn(".cursor/rules/shared", inv["skipped_links"])
        self.assertEqual(
            next(f for f in inv["instruction_files"] if f["path"] == ".cursor/rules/")["files"], 1
        )

    def test_stale_eval_config_covers_nothing(self) -> None:
        write(self.root, ".agents/skills/release/SKILL.md", skill("release"))
        write(
            self.root,
            ".apache-magpie-overrides/evals/release/step-1/fixtures/step-config.json",
            json.dumps({"skill_md": "gone/release/SKILL.md", "step_heading": "## Step 1"}),
        )
        self.assertEqual(checks(self.inv())["own-skill-evals"], "missing")

    # -- contributor docs --------------------------------------------------

    def test_ai_policy_and_pr_disclosure(self) -> None:
        write(self.root, "CONTRIBUTING.md", "AI-assisted commits carry a Generated-by trailer.\n")
        write(self.root, ".github/pull_request_template.md", "- [ ] Generative AI tooling was used\n")
        got = checks(self.inv())
        self.assertEqual(got["ai-policy"], "ok")
        self.assertEqual(got["pr-disclosure"], "ok")

        write(self.root, ".github/pull_request_template.md", "## Summary\n")
        self.assertEqual(checks(self.inv())["pr-disclosure"], "improve")

    def test_pr_template_directory_is_read(self) -> None:
        write(self.root, ".github/PULL_REQUEST_TEMPLATE/feature.md", "- [ ] Generative AI was used\n")
        write(self.root, ".github/PULL_REQUEST_TEMPLATE/bugfix.md", "## Fix\n")
        inv = self.inv()
        self.assertEqual(checks(inv)["pr-disclosure"], "improve")
        self.assertEqual(
            evidence(inv, "pr-disclosure"), "no Gen-AI disclosure in .github/PULL_REQUEST_TEMPLATE/bugfix.md"
        )

        write(self.root, ".github/PULL_REQUEST_TEMPLATE/bugfix.md", "- [ ] AI tools were used\n")
        self.assertEqual(checks(self.inv())["pr-disclosure"], "ok")

    # -- CLI ---------------------------------------------------------------

    def test_main_prints_json(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = inventory.main([str(self.root)])
        self.assertEqual(rc, 0)
        self.assertIn("checks", json.loads(buf.getvalue()))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(inventory.main([str(self.root / "nope")]), 2)


if __name__ == "__main__":
    unittest.main()
