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
"""Unit and CLI tests for deterministic collaborator-trust tagging."""

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vetted_ops import cli, config, procedures, trust
from vetted_ops.config import DEFAULT_RELATIVE_PATH


def _write_policy(root: Path, *, tracker: str | None = "example/sec-tracker") -> Path:
    workspace = (root / "ws").resolve()
    workspace.mkdir(exist_ok=True)
    workspace.chmod(0o700)
    saved_dir = workspace / "saved"
    saved_dir.mkdir(exist_ok=True)
    saved_dir.chmod(0o700)
    (saved_dir / ".vetted-ops-save").touch()
    tracker_line = f'tracker = "{tracker}"\n' if tracker is not None else ""
    cfg = root / "config.toml"
    cfg.write_text(
        f'workspace = "{workspace.as_posix()}"\n\n'
        + "[repos]\n"
        + tracker_line
        + 'upstream = "example/upstream"\n\n'
        + "[callers]\n"
        + "tester = [\n"
        + '  "issue-view",\n'
        + '  "issue-comments",\n'
        + '  "pr-view",\n'
        + '  "pr-view-with-body",\n'
        + '  "pr-comments",\n'
        + '  "pr-reviews",\n'
        + "]\n",
        encoding="utf-8",
    )
    return cfg


class _BufferStdout:
    def __init__(self) -> None:
        self.buffer = io.BytesIO()

    def write(self, data: str) -> int:
        return self.buffer.write(data.encode("utf-8"))

    def flush(self) -> None:
        self.buffer.flush()


class TrustUnitTests(unittest.TestCase):
    def test_fetch_collaborators_fails_closed_when_repo_unset(self) -> None:
        self.assertEqual(trust.fetch_collaborators(None), (set(), False))
        self.assertEqual(trust.fetch_collaborators(""), (set(), False))

    def test_fetch_collaborators_fails_closed_on_nonzero_or_oserror(self) -> None:
        self.assertEqual(
            trust.fetch_collaborators("example/repo", runner=lambda _argv: (1, "")),
            (set(), False),
        )

        def boom(_argv: list[str]) -> tuple[int, str]:
            raise OSError("gh not found")

        self.assertEqual(trust.fetch_collaborators("example/repo", runner=boom), (set(), False))

    def test_annotate_graphql_single_object_and_nested_comments(self) -> None:
        payload = {
            "number": 7,
            "author": {"login": "Alice"},
            "comments": [
                {"id": "1", "author": {"login": "bob"}},
                {"id": "2", "author": None},
                {"id": "3", "author": {"login": ""}},
            ],
        }
        raw = json.dumps(payload).encode("utf-8")
        out = json.loads(trust.annotate_payload(raw, {"alice"}, True).decode("utf-8"))
        self.assertEqual(out["magpie_trust"], {"collaborator": True, "roster_complete": True})
        self.assertEqual(out["comments"][0]["magpie_trust"], {"collaborator": False, "roster_complete": True})
        self.assertEqual(out["comments"][1]["magpie_trust"], {"collaborator": False, "roster_complete": True})
        self.assertEqual(out["comments"][2]["magpie_trust"], {"collaborator": False, "roster_complete": True})

    def test_annotate_rest_list_payload(self) -> None:
        payload = [
            {"id": 10, "user": {"login": "maintainer"}},
            {"id": 11, "user": {"login": "external"}},
            {"id": 12},
        ]
        raw = json.dumps(payload).encode("utf-8")
        out = json.loads(trust.annotate_payload(raw, {"MAINTAINER"}, True).decode("utf-8"))
        self.assertEqual(out[0]["magpie_trust"], {"collaborator": True, "roster_complete": True})
        self.assertEqual(out[1]["magpie_trust"], {"collaborator": False, "roster_complete": True})
        self.assertEqual(out[2]["magpie_trust"], {"collaborator": False, "roster_complete": True})

    def test_annotate_fails_closed_when_roster_incomplete(self) -> None:
        raw = json.dumps({"author": {"login": "alice"}}).encode("utf-8")
        out = json.loads(trust.annotate_payload(raw, {"alice"}, False).decode("utf-8"))
        self.assertEqual(out["magpie_trust"], {"collaborator": False, "roster_complete": False})

    def test_empty_and_non_json_pass_through_unchanged(self) -> None:
        self.assertEqual(trust.annotate_payload(b"", {"alice"}, True), b"")
        self.assertEqual(trust.annotate_payload(b"   \n", {"alice"}, True), b"   \n")
        self.assertEqual(trust.annotate_payload(b"plain text\n", {"alice"}, True), b"plain text\n")
        self.assertEqual(trust.annotate_payload(b"42\n", {"alice"}, True), b"42\n")

    def test_annotate_paginated_concatenated_json_arrays(self) -> None:
        page1 = json.dumps([{"id": 1, "user": {"login": "alice"}}])
        page2 = json.dumps([{"id": 2, "user": {"login": "outsider"}}])
        raw = f"{page1}{page2}\n".encode()
        self.assertTrue(trust.is_annotatable_json(raw))
        out = json.loads(trust.annotate_payload(raw, {"alice"}, True).decode("utf-8"))
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["magpie_trust"], {"collaborator": True, "roster_complete": True})
        self.assertEqual(out[1]["magpie_trust"], {"collaborator": False, "roster_complete": True})

    def test_procedures_trusted_authors_uses_shared_collaborator_argv(self) -> None:
        seen: list[list[str]] = []

        def fake_exec(argv: list[str], _stdin: bytes | None) -> tuple[int, bytes, bytes]:
            seen.append(argv)
            if argv == ["gh", "api", "user", "--jq", ".login"]:
                return 0, b"viewer\n", b""
            if argv == trust.collaborators_argv("example/sec-tracker"):
                return 0, b"alice\nbob\n", b""
            return 1, b"", b"unexpected"

        runner = procedures.Runner("example/sec-tracker", allow_writes=False, exec_fn=fake_exec)
        trusted, complete = procedures._trusted_authors(runner)
        self.assertTrue(complete)
        self.assertEqual(trusted, {"viewer", "alice", "bob"})
        self.assertIn(trust.collaborators_argv("example/sec-tracker"), seen)


class MainReadTrustTests(unittest.TestCase):
    def _run_read(
        self,
        op_name: str,
        gh_stdout: bytes,
        collab_rc: int = 0,
        collab_stdout: bytes = b"alice\n",
        extra_args: list[str] | None = None,
    ) -> tuple[int, bytes, list[list[str]], Path]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cfg = _write_policy(root)
            calls: list[list[str]] = []

            def fake_run(argv: list[str], **_kwargs: object) -> object:
                calls.append(list(argv))
                if len(argv) >= 3 and argv[1] == "api" and argv[2].endswith("/collaborators"):
                    return type("Done", (), {"returncode": collab_rc, "stdout": collab_stdout})()
                return type("Done", (), {"returncode": 0, "stdout": gh_stdout})()

            # The read entry point refuses `--config` when an operation runs and acts
            # only on a discovered policy that is also an approved copy (conftest's
            # `discovered` fixture, done by hand for this unittest class).
            target = root / DEFAULT_RELATIVE_PATH
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
            except PermissionError:
                # The secure sandbox denies every vetted-ops policy path; CI runs this.
                self.skipTest("the sandbox denies writes to vetted-ops policy paths; CI runs this test")
            target.write_bytes(cfg.read_bytes())
            approved = root / "approved-policies"
            approved.mkdir()
            (approved / config.approved_copy_name(root)).write_bytes(cfg.read_bytes())
            fake_stdout = _BufferStdout()
            argv = ["--caller", "tester", *(extra_args or []), op_name, "42"]
            cwd = os.getcwd()
            os.chdir(root)
            try:
                with (
                    patch.object(config, "approved_dir", lambda: approved),
                    patch.object(cli.subprocess, "run", side_effect=fake_run),
                    patch.object(trust.subprocess, "run", side_effect=fake_run),
                    patch.object(sys, "stdout", fake_stdout),
                ):
                    rc = cli.main_read(argv)
            finally:
                os.chdir(cwd)
            saved_bytes = b""
            if extra_args and "--save" in extra_args:
                saved_path = root / "ws" / "saved" / extra_args[extra_args.index("--save") + 1]
                if saved_path.exists():
                    saved_bytes = saved_path.read_bytes()
            return rc, (saved_bytes or fake_stdout.buffer.getvalue()), calls, root

    def test_all_six_read_ops_attach_magpie_trust(self) -> None:
        cases = [
            ("issue-view", {"number": 42, "author": {"login": "alice"}}, "example/sec-tracker", True),
            ("issue-comments", [{"id": 1, "user": {"login": "outsider"}}], "example/sec-tracker", False),
            ("pr-view", {"number": 42, "author": {"login": "alice"}}, "example/upstream", True),
            ("pr-view-with-body", {"number": 42, "author": {"login": "outsider"}}, "example/upstream", False),
            ("pr-comments", [{"id": 2, "user": {"login": "alice"}}], "example/upstream", True),
            ("pr-reviews", [{"id": 3, "user": {"login": "outsider"}}], "example/upstream", False),
        ]
        for op_name, payload, expected_repo, expected_collab in cases:
            with self.subTest(op=op_name):
                rc, out, calls, _ = self._run_read(op_name, json.dumps(payload).encode("utf-8"))
                self.assertEqual(rc, cli.EXIT_OK)
                parsed = json.loads(out.decode("utf-8"))
                item = parsed[0] if isinstance(parsed, list) else parsed
                self.assertEqual(
                    item["magpie_trust"],
                    {"collaborator": expected_collab, "roster_complete": True},
                )
                self.assertIn(trust.collaborators_argv(expected_repo), calls)

    def test_collaborator_api_failure_fails_closed(self) -> None:
        payload = {"number": 42, "author": {"login": "alice"}}
        rc, out, _, _ = self._run_read("pr-view", json.dumps(payload).encode("utf-8"), collab_rc=1)
        self.assertEqual(rc, cli.EXIT_OK)
        parsed = json.loads(out.decode("utf-8"))
        self.assertEqual(parsed["magpie_trust"], {"collaborator": False, "roster_complete": False})

    def test_non_json_and_empty_skip_collaborator_lookup(self) -> None:
        for raw in (b"", b"not json\n"):
            rc, out, calls, _ = self._run_read("issue-view", raw)
            self.assertEqual(rc, cli.EXIT_OK)
            self.assertEqual(out, raw)
            self.assertEqual(len(calls), 1)

    def test_save_flag_persists_annotated_payload(self) -> None:
        payload = {"number": 42, "author": {"login": "outsider"}}
        rc, saved, _, _ = self._run_read(
            "issue-view",
            json.dumps(payload).encode("utf-8"),
            extra_args=["--save", "issue-42.json"],
        )
        self.assertEqual(rc, cli.EXIT_OK)
        parsed = json.loads(saved.decode("utf-8"))
        self.assertEqual(parsed["magpie_trust"], {"collaborator": False, "roster_complete": True})


if __name__ == "__main__":
    unittest.main()
