# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""Exercise issue_refs with records in the format emitted by git log."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import issue_refs


def scan(message: str, *args: str) -> dict:
    subject = message.splitlines()[0]
    output = io.StringIO()
    with patch.object(issue_refs.subprocess, "run") as run, contextlib.redirect_stdout(output):
        run.return_value.stdout = f"abc123\x1f{subject}\x1f{message}\n\x1e\n"
        assert issue_refs.main([*args, "42"]) == 0
    return json.loads(output.getvalue())["42"]


class IssueRefsTest(unittest.TestCase):
    def test_foreign_reference_alone_is_not_a_candidate(self) -> None:
        self.assertEqual(scan("Fixes other-org/other-repo#42"), {"closing": [], "referencing": []})

    def test_foreign_closure_does_not_close_a_local_mention(self) -> None:
        result = scan("Fixes other/org#42 (#91)\n\nRefs #42", "--repo", "apache/magpie")
        self.assertEqual(result["closing"], [])
        self.assertEqual([commit["pr"] for commit in result["referencing"]], [91])

    def test_local_closure_survives_a_foreign_mention(self) -> None:
        result = scan("Refs other/project#42\n\nFixes #42")
        self.assertEqual([commit["sha"] for commit in result["closing"]], ["abc123"])

    def test_only_the_selected_repository_can_close_by_qualified_name(self) -> None:
        args = ("--repo", "apache/magpie")
        self.assertEqual(scan("Closes fork/magpie#42", *args), {"closing": [], "referencing": []})
        result = scan("Closes Apache/Magpie#42", *args)
        self.assertEqual([commit["sha"] for commit in result["closing"]], ["abc123"])

    def test_a_foreign_reference_and_a_different_local_number_do_not_match(self) -> None:
        self.assertEqual(scan("Refs owner/repo#42 and #420"), {"closing": [], "referencing": []})
