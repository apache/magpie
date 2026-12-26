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
"""Batches of private-tracker writes: checked whole before anything runs, run in order, stopped at a failure.

Most tests pass an explicit policy to the entry points by patching `load`.
The `--policy-from` tests exercise discovery and approval in temporary
directories.
"""

import dataclasses
import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any, NoReturn

import pytest

from vetted_ops import agent_identity, batch, cli, config, cve_tool, ops, procedures, transient
from vetted_ops.safe_read import rename_regular_file

TRACKER = "acme/tracker"
BOARD = "PVT_board1"

POLICY = """
workspace = '{workspace}'

[repos]
tracker = "acme/tracker"
upstream = "acme/product"

[values]
labels = ["needs triage", "security issue"]
upstream_labels = ["area:core"]
board_project_id = "PVT_board1"
board_status_field_id = "PVTSSF_status"
pmcs = ["acme"]

[values.board_columns]
"Assessed" = "opt1"

[approval]
private_tracker_writes = "{mode}"

[callers]
"security-issue-import" = [
    "issue-create-labeled", "issue-add-label", "issue-comment", "rollup-append",
    "board-set-status", "repo-issue-comment", "pr-comment", "advisory-comment",
    "issue-view",
]
"security-issue-sync" = ["issue-edit-body", "advisory-comment", "cve-record-update", "issue-add-label"]
"""


class Gh:
    """Stands in for every `gh` the dispatcher and the privacy check run."""

    def __init__(self, *, private: bytes = b"true\n", board_public: bytes = b"false\n") -> None:
        self.private = private
        self.board_public = board_public
        self.writes: list[list[str]] = []
        self.fail_at: int | None = None
        #: gh's stderr for the next calls, each a failure (exit 1), before the default outcome.
        self.errors: list[bytes] = []

    def exec(self, argv: list[str], stdin: bytes | None) -> tuple[int, bytes, bytes]:
        if argv[:3] == ["gh", "api", f"repos/{TRACKER}"]:
            return 0, self.private, b""
        if "query=query($id:ID!){node(id:$id){... on ProjectV2{public}}}" in argv:
            return 0, self.board_public, b""
        raise AssertionError(f"unexpected read {argv}")

    def run(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        self.writes.append(argv)
        if self.errors:
            return subprocess.CompletedProcess(argv, 1, b"", self.errors.pop(0))
        code = 1 if self.fail_at == len(self.writes) else 0
        return subprocess.CompletedProcess(argv, code, b"", b"")


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir(mode=0o700)
    return ws


def _config(tmp_path: Path, workspace: Path, mode: str = "batch") -> config.Config:
    path = tmp_path / "policy.toml"
    path.write_text(POLICY.format(workspace=workspace, mode=mode))
    return config.load(path)


@pytest.fixture()
def cfg(tmp_path: Path, workspace: Path) -> config.Config:
    return _config(tmp_path, workspace)


@pytest.fixture()
def gh(monkeypatch: pytest.MonkeyPatch) -> Gh:
    fake = Gh()
    monkeypatch.setattr(procedures, "subprocess_exec", fake.exec)
    monkeypatch.setattr(cli.subprocess, "run", fake.run)
    return fake


@pytest.fixture()
def slept(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The retry backoff, recorded instead of slept."""
    seen: list[float] = []
    monkeypatch.setattr(transient.time, "sleep", seen.append)
    return seen


#: What gh prints when a connect fails for want of a local port: nothing was sent.
NO_PORT = (
    b'Post "https://api.github.com/graphql": dial tcp 140.82.112.6:443: '
    b"connect: can't assign requested address\n"
)
#: A reset on a connection that was already open: the request may have landed.
RESET_AFTER_SEND = (
    b'Post "https://api.github.com/graphql": read tcp 10.0.0.2:50123->140.82.112.6:443: '
    b"read: connection reset by peer\n"
)


def _write(workspace: Path, name: str, text: str) -> str:
    path = workspace / name
    path.write_text(text)
    return str(path)


def _manifest(workspace: Path, entries: list[dict[str, object]], name: str = "batch.json") -> str:
    return _write(workspace, name, json.dumps({"version": 1, "ops": entries}))


def _three(workspace: Path) -> str:
    body = _write(workspace, "comment.md", "triage notes")
    title = _write(workspace, "title.txt", "Path traversal in the importer")
    created = _write(workspace, "created.md", "report body")
    return _manifest(
        workspace,
        [
            {"op": "issue-create-labeled", "params": [title, created, '["needs triage"]']},
            {"op": "issue-add-label", "params": ["12", "security issue"]},
            {"op": "issue-comment", "params": ["12", body]},
        ],
    )


def _check(cfg: config.Config, caller: str, manifest: str) -> batch.Batch:
    """`batch.check` with the single-call machinery the console scripts hand it."""
    return batch.check(cfg, caller, manifest, cli.BATCH_SINGLE)


def _main(cfg: config.Config, monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> int:
    monkeypatch.setattr(batch, "load", lambda *_a, **_k: cfg)
    return cli.main_batch(argv)


def _nothing_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_run(*_a: object, **_k: object) -> NoReturn:
        raise AssertionError("nothing may run")

    monkeypatch.setattr(cli.subprocess, "run", no_run)


# ---- a valid batch --------------------------------------------------------


def test_a_valid_batch_runs_every_entry_in_order(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manifest = _three(workspace)
    digest = _check(cfg, "security-issue-import", manifest).short

    code = _main(cfg, monkeypatch, ["--caller", "security-issue-import", "--expect", digest, manifest])

    assert code == 0
    assert [w[:3] for w in gh.writes] == [
        ["gh", "api", f"repos/{TRACKER}/issues"],
        ["gh", "issue", "edit"],
        ["gh", "issue", "comment"],
    ]
    out = capsys.readouterr().out
    assert f"batch {digest}: 3 private-tracker write(s) on {TRACKER} (private: confirmed)" in out
    assert json.loads(out.strip().splitlines()[-1]) == {
        "batch": "done",
        "digest": digest,
        "ran": 3,
        "total": 3,
    }
    # Published bodies, titles and the manifest itself are consumed.
    assert sorted(os.listdir(workspace)) == []


def test_the_summary_shows_bodies_and_file_titles_by_size_only(cfg: config.Config, workspace: Path) -> None:
    checked = _check(cfg, "security-issue-import", _three(workspace))
    text = batch.summary(checked, "security-issue-import", TRACKER)
    assert "title=<file, 30 chars>" in text
    sha = hashlib.sha256(b"triage notes").hexdigest()[:12]
    assert f"body=<file, 12 bytes, sha256 {sha}>" in text
    assert "triage notes" not in text
    assert "Path traversal" not in text
    assert "label=security issue" in text


# ---- refused before anything runs ------------------------------------------


@pytest.mark.parametrize(
    ("bad", "code"),
    [
        # Unlisted, not malformed: its own exit code, so the skill can ask the user.
        ({"op": "issue-add-label", "params": ["12", "not-a-policy-label"]}, batch.EXIT_UNLISTED),
        ({"op": "issue-add-label", "params": ["12"]}, 3),
        ({"op": "issue-add-label", "params": ["-R", "acme/product"]}, 3),
        ({"op": "no-such-op", "params": []}, 3),
        ({"op": "issue-view", "params": ["12"]}, 3),
    ],
)
def test_one_invalid_entry_refuses_the_whole_batch(
    cfg: config.Config,
    workspace: Path,
    gh: Gh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: Any,
    bad: dict[str, object],
    code: int,
) -> None:
    manifest = _manifest(workspace, [{"op": "issue-add-label", "params": ["12", "needs triage"]}, bad])
    _nothing_writes(monkeypatch)
    with pytest.raises(batch.BatchRefused, match="entry 2"):
        _check(cfg, "security-issue-import", manifest)
    assert (
        _main(cfg, monkeypatch, ["--caller", "security-issue-import", "--expect", "0" * 16, manifest]) == code
    )
    assert "entry 2" in capsys.readouterr().err
    assert gh.writes == []


@pytest.mark.parametrize("op", ["repo-issue-comment", "pr-comment"])
def test_a_public_or_outbound_write_is_refused_even_when_granted(
    cfg: config.Config, workspace: Path, op: str
) -> None:
    body = _write(workspace, "public.md", "hello")
    manifest = _manifest(
        workspace,
        [
            {"op": "issue-add-label", "params": ["12", "needs triage"]},
            {"op": op, "params": ["7", body]},
        ],
    )
    with pytest.raises(batch.BatchRefused, match="not a private-tracker write"):
        _check(cfg, "security-issue-import", manifest)


def test_every_batchable_operation_is_a_write_that_exists() -> None:
    for name in batch.BATCHABLE | batch.OUTBOUND_BATCHABLE:
        assert ops.OPS[name].writes, name
    # The two outbound writes a batch carries are named apart from the tracker writes.
    assert batch.OUTBOUND_BATCHABLE == {"advisory-comment", "cve-record-update"}
    assert not batch.BATCHABLE & batch.OUTBOUND_BATCHABLE
    # The other public and outbound writes stay out by construction.
    assert not (batch.BATCHABLE | batch.OUTBOUND_BATCHABLE) & {
        "pr-comment",
        "repo-issue-comment",
        "cve-allocate",
        "tracker-publish",
    }


def test_a_command_aimed_off_the_tracker_is_refused(cfg: config.Config) -> None:
    op = ops.OPS["issue-add-label"]
    with pytest.raises(batch.BatchRefused, match="does not address the tracker"):
        batch._check_target(op, ["gh", "issue", "edit", "1", "--repo", "acme/product"], cfg)
    with pytest.raises(batch.BatchRefused, match="does not address the tracker"):
        batch._check_target(ops.OPS["issue-create"], ["gh", "api", "repos/acme/product/issues"], cfg)
    with pytest.raises(batch.BatchRefused, match="project board"):
        batch._check_target(ops.OPS["board-set-status"], ["gh", "api", "graphql", "-F", "project=PVT_x"], cfg)


def test_an_ungranted_operation_is_refused(tmp_path: Path, workspace: Path) -> None:
    cfg = _config(tmp_path, workspace)
    manifest = _manifest(workspace, [{"op": "issue-close", "params": ["12", "completed"]}])
    with pytest.raises(batch.BatchRefused, match="not permitted"):
        _check(cfg, "security-issue-import", manifest)


def test_batching_is_off_by_default(tmp_path: Path, workspace: Path) -> None:
    path = tmp_path / "default.toml"
    path.write_text(
        POLICY.format(workspace=workspace, mode="batch").replace('private_tracker_writes = "batch"', "")
    )
    cfg = config.load(path)
    assert cfg.private_tracker_writes == "each"
    manifest = _manifest(workspace, [{"op": "issue-add-label", "params": ["12", "needs triage"]}])
    with pytest.raises(batch.BatchRefused, match="batching is off"):
        _check(cfg, "security-issue-import", manifest)


@pytest.mark.parametrize("mode", ["each", "batch", "none"])
def test_the_approval_knob_takes_its_three_values(tmp_path: Path, workspace: Path, mode: str) -> None:
    assert _config(tmp_path, workspace, mode).private_tracker_writes == mode


@pytest.mark.parametrize(
    "table", ['private_tracker_writes = "always"', 'private_tracker_writes = "each"\nother = 1']
)
def test_a_malformed_approval_table_is_refused(tmp_path: Path, workspace: Path, table: str) -> None:
    path = tmp_path / "bad.toml"
    path.write_text(
        POLICY.format(workspace=workspace, mode="batch").replace('private_tracker_writes = "batch"', table)
    )
    with pytest.raises(config.ConfigError, match="approval"):
        config.load(path)


# ---- the manifest file ------------------------------------------------------


def test_a_manifest_outside_the_workspace_is_refused(cfg: config.Config, tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere.json"
    outside.write_text(json.dumps({"version": 1, "ops": []}))
    with pytest.raises(batch.BatchRefused, match="manifest: body file must live under the workspace"):
        _check(cfg, "security-issue-import", str(outside))


def test_a_symlinked_manifest_is_refused(cfg: config.Config, workspace: Path, tmp_path: Path) -> None:
    real = tmp_path / "real.json"
    real.write_text(json.dumps({"version": 1, "ops": [{"op": "issue-reopen", "params": ["1"]}]}))
    (workspace / "link.json").symlink_to(real)
    with pytest.raises(batch.BatchRefused, match="manifest"):
        _check(cfg, "security-issue-import", str(workspace / "link.json"))


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        json.dumps({"version": 2, "ops": [{"op": "issue-reopen", "params": ["1"]}]}),
        json.dumps({"version": 1, "ops": []}),
        json.dumps({"version": 1, "ops": [{"op": "issue-reopen", "params": [1]}]}),
        json.dumps({"version": 1, "ops": [{"op": "issue-reopen", "params": ["1"], "caller": "x"}]}),
        json.dumps({"version": 1, "ops": [], "caller": "privileged"}),
    ],
)
def test_a_malformed_manifest_is_refused(cfg: config.Config, workspace: Path, content: str) -> None:
    with pytest.raises(batch.BatchRefused):
        _check(cfg, "security-issue-import", _write(workspace, "m.json", content))


def test_a_manifest_must_be_json(cfg: config.Config, workspace: Path) -> None:
    with pytest.raises(batch.BatchRefused, match=r"\.json"):
        _check(cfg, "security-issue-import", _write(workspace, "m.txt", "{}"))


# ---- the digest binds what the user approved ---------------------------------


def test_a_changed_body_changes_the_digest_and_the_run_refuses(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manifest = _three(workspace)
    seen = _check(cfg, "security-issue-import", manifest).short
    (workspace / "comment.md").write_text("something else entirely")
    code = _main(cfg, monkeypatch, ["--caller", "security-issue-import", "--expect", seen, manifest])
    assert code == 3
    assert "changed since it was checked" in capsys.readouterr().err
    assert gh.writes == []


# ---- the tracker must be private --------------------------------------------


def test_a_public_tracker_refuses_the_batch(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    gh.private = b"false\n"
    manifest = _manifest(workspace, [{"op": "issue-add-label", "params": ["12", "needs triage"]}])
    digest = _check(cfg, "security-issue-import", manifest).short
    assert _main(cfg, monkeypatch, ["--caller", "security-issue-import", "--expect", digest, manifest]) == 3
    assert "private repository" in capsys.readouterr().err
    assert gh.writes == []


def test_a_public_board_refuses_a_batch_that_moves_cards(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    gh.board_public = b"true\n"
    manifest = _manifest(workspace, [{"op": "board-set-status", "params": ["PVTI_item1", "Assessed"]}])
    digest = _check(cfg, "security-issue-import", manifest).short
    assert _main(cfg, monkeypatch, ["--caller", "security-issue-import", "--expect", digest, manifest]) == 3
    assert "board is not public" in capsys.readouterr().err
    assert gh.writes == []


# ---- stopping at the first failure --------------------------------------------


def test_the_run_stops_at_the_first_failure_and_reports_what_ran(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manifest = _three(workspace)
    digest = _check(cfg, "security-issue-import", manifest).short
    gh.fail_at = 2

    code = _main(cfg, monkeypatch, ["--caller", "security-issue-import", "--expect", digest, manifest])

    assert code == 4
    assert len(gh.writes) == 2  # the third entry never ran
    captured = capsys.readouterr()
    report = json.loads(captured.out.strip().splitlines()[-1])
    # The failing entry may have landed before gh reported an error: its outcome
    # is unknown, never "not run"; only the entries after it did not run.
    kept = workspace / "batch.stopped-at-2.json"
    assert report == {
        "batch": "stopped",
        "digest": digest,
        "succeeded": [1],
        "unknown": 2,
        "op": "issue-add-label",
        "not_run": [3],
        "total": 3,
        "failed_before_request": False,
        "resume": {"manifest": str(kept), "start_at_if_not_landed": 2, "start_at_if_landed": 3},
    }
    assert "outcome is unknown" in captured.err
    assert "read the tracker" in captured.err
    assert "--start-at 2 if it did not take effect, or --start-at 3 if it did" in captured.err


def test_a_stopped_batch_keeps_every_file_so_the_recovery_manifest_validates(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = _three(workspace)
    digest = _check(cfg, "security-issue-import", manifest).short
    gh.fail_at = 2
    assert _main(cfg, monkeypatch, ["--caller", "security-issue-import", "--expect", digest, manifest]) == 4

    # Nothing is consumed on a stop, not even the files of the entry that succeeded.
    for name in ("title.txt", "created.md", "comment.md"):
        assert (workspace / name).exists(), name
    # The manifest keeps its bytes only under its stopped name, which a run refuses without
    # --start-at, so it cannot be rerun blindly (entry 1 would create a second tracker).
    assert not Path(manifest).exists()
    assert (workspace / "batch.stopped-at-2.json").exists()
    # A recovery manifest naming the unknown and not-run entries still checks.
    recovery = _manifest(
        workspace,
        [
            {"op": "issue-add-label", "params": ["12", "security issue"]},
            {"op": "issue-comment", "params": ["12", str(workspace / "comment.md")]},
        ],
        name="recovery.json",
    )
    assert len(_check(cfg, "security-issue-import", recovery).entries) == 2


def test_a_file_named_by_two_entries_is_consumed_once_after_full_success(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    body = _write(workspace, "shared.md", "same text twice")
    manifest = _manifest(
        workspace,
        [{"op": "issue-comment", "params": ["12", body]}, {"op": "issue-comment", "params": ["13", body]}],
    )
    digest = _check(cfg, "security-issue-import", manifest).short
    assert _main(cfg, monkeypatch, ["--caller", "security-issue-import", "--expect", digest, manifest]) == 0
    assert gh.writes[1][:4] == ["gh", "issue", "comment", "13"]
    assert os.listdir(workspace) == []
    assert "could not remove" not in capsys.readouterr().err


# ---- the digest binds the destination and the built commands -------------------


def test_a_batch_checked_under_one_policy_is_refused_under_another(
    tmp_path: Path, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    policy_a = _config(tmp_path, workspace)
    other = tmp_path / "other.toml"
    other.write_text(POLICY.format(workspace=workspace, mode="batch").replace(TRACKER, "acme/other-tracker"))
    policy_b = config.load(other)
    manifest = _manifest(workspace, [{"op": "issue-add-label", "params": ["12", "needs triage"]}])
    seen_under_a = _check(policy_a, "security-issue-import", manifest).short

    code = _main(
        policy_b, monkeypatch, ["--caller", "security-issue-import", "--expect", seen_under_a, manifest]
    )

    assert code == 3
    assert "policy it acts under changed" in capsys.readouterr().err
    assert gh.writes == []


def test_the_digest_binds_each_policy_identity_and_destination_field(
    cfg: config.Config, workspace: Path
) -> None:
    manifest = _manifest(workspace, [{"op": "issue-add-label", "params": ["12", "needs triage"]}])
    base = _check(cfg, "security-issue-import", manifest).digest
    for changed in (
        dataclasses.replace(cfg, policy_sha256="0" * 64),
        dataclasses.replace(cfg, values={**cfg.values, "board_project_id": "PVT_other"}),
    ):
        assert _check(changed, "security-issue-import", manifest).digest != base
    # The resolved workspace is part of the destination too (a manifest can only
    # be read from its own workspace, so this is checked on the destination itself).
    elsewhere = dataclasses.replace(cfg, workspace=workspace.parent / "other-ws")
    assert batch._destination(elsewhere) != batch._destination(cfg)
    assert (
        b'"policy_sha256"' in batch._destination(cfg)
        and cfg.policy_sha256 in batch._destination(cfg).decode()
    )


def test_the_digest_binds_the_built_command(cfg: config.Config, workspace: Path) -> None:
    # Same policy identity, same manifest; only what the builder produces differs
    # (another board column option id), so what was summarised is not what would run.
    manifest = _manifest(workspace, [{"op": "board-set-status", "params": ["PVTI_item1", "Assessed"]}])
    base = _check(cfg, "security-issue-import", manifest).digest
    moved = dataclasses.replace(cfg, values={**cfg.values, "board_columns": {"Assessed": "opt2"}})
    assert _check(moved, "security-issue-import", manifest).digest != base


# ---- the unprompted entry point -------------------------------------------------


def _unprompted(cfg: config.Config, monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> int:
    monkeypatch.setattr(batch, "load", lambda *_a, **_k: cfg)
    return cli.main_batch_unprompted(argv)


@pytest.mark.parametrize("mode", ["batch", "each"])
def test_the_unprompted_entry_point_refuses_a_policy_that_asked_for_a_prompt(
    tmp_path: Path, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any, mode: str
) -> None:
    # Under `none` the adopter allows the unprompted script; selecting (by
    # --policy-from or cd) another approved policy set to `batch` must not
    # turn that allow into an unprompted run of a batch that wanted a prompt.
    asked = _config(tmp_path, workspace, mode)
    manifest = _manifest(workspace, [{"op": "issue-add-label", "params": ["12", "needs triage"]}])
    argv = [
        "--caller",
        "security-issue-import",
        "--expect",
        "0" * 16,
        manifest,
    ]
    assert _unprompted(asked, monkeypatch, argv) == 3
    assert "private_tracker_writes = 'none'" in capsys.readouterr().err
    assert gh.writes == []


def test_the_unprompted_entry_point_runs_a_none_policy(
    tmp_path: Path, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch
) -> None:
    none = _config(tmp_path, workspace, "none")
    manifest = _manifest(workspace, [{"op": "issue-add-label", "params": ["12", "needs triage"]}])
    digest = _check(none, "security-issue-import", manifest).short
    assert (
        _unprompted(none, monkeypatch, ["--caller", "security-issue-import", "--expect", digest, manifest])
        == 0
    )
    assert len(gh.writes) == 1


@pytest.mark.parametrize("mode", ["batch", "none"])
def test_the_prompted_entry_point_runs_batch_and_none_policies(
    tmp_path: Path, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    policy = _config(tmp_path, workspace, mode)
    manifest = _manifest(workspace, [{"op": "issue-add-label", "params": ["12", "needs triage"]}])
    digest = _check(policy, "security-issue-import", manifest).short
    assert (
        _main(policy, monkeypatch, ["--caller", "security-issue-import", "--expect", digest, manifest]) == 0
    )


# ---- the read-side check and --policy-from ----------------------------------


def test_batch_check_on_the_read_entry_point_runs_no_write(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manifest = _three(workspace)
    monkeypatch.setattr(batch, "load", lambda *_a, **_k: cfg)
    _nothing_writes(monkeypatch)
    assert cli.main_read(["--caller", "security-issue-import", "batch-check", manifest]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    report = json.loads(lines[-1])
    assert report["entries"] == 3
    assert report["digest"] == _check(cfg, "security-issue-import", manifest).short
    assert Path(manifest).exists()


def test_batch_check_refuses_an_explicit_config(workspace: Path, capsys: Any) -> None:
    assert (
        cli.main_read(["--caller", "x", "--config", "/tmp/p.toml", "batch-check", str(workspace / "m.json")])
        == cli.EXIT_POLICY
    )
    assert "--config" in capsys.readouterr().err


def _operator(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, upstream: str, checkout: Path) -> Path:
    """The operator's own operator-git.toml, which alone decides what --policy-from may name."""
    from vetted_ops import git_ops

    home = tmp_path / "operator"
    home.mkdir()
    table = f'["{upstream}"]\ncheckouts = [{json.dumps(str(checkout))}]\n'
    (home / "operator-git.toml").write_text(table, encoding="utf-8")
    monkeypatch.setattr(git_ops, "approved_dir", lambda: home)
    monkeypatch.setattr(config, "approved_dir", lambda: home)
    return home


def _write_checkout_policy(site: Path, workspace: Path) -> bytes:
    policy = site / config.DEFAULT_RELATIVE_PATH
    policy.parent.mkdir(parents=True)
    data = POLICY.format(workspace=workspace, mode="batch").encode()
    policy.write_bytes(data)
    return data


def _recording_load(cfg: config.Config, seen: list[dict[str, object]]) -> Any:
    def fake_load(path: object, *, cwd: object = None, approved_only: bool = False) -> config.Config:
        seen.append({"path": path, "cwd": cwd, "approved_only": approved_only})
        return cfg

    return fake_load


@pytest.mark.parametrize("entry", ["main_batch", "main_batch_unprompted", "batch-check"])
def test_policy_from_on_a_batch_names_only_a_listed_checkout(
    cfg: config.Config,
    workspace: Path,
    gh: Gh,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: Any,
    entry: str,
) -> None:
    # The same confinement as vetted-op: an unlisted directory is refused before
    # anything on disk is looked at, so a batch cannot probe the host or read
    # through another project's policy.
    _operator(monkeypatch, tmp_path, "acme/product", tmp_path / "somewhere-else")
    seen: list[dict[str, object]] = []
    monkeypatch.setattr(batch, "load", _recording_load(cfg, seen))
    manifest = _manifest(workspace, [{"op": "issue-add-label", "params": ["12", "needs triage"]}])
    for probe in (tmp_path, Path("/etc"), tmp_path / "missing"):
        if entry == "batch-check":
            argv = ["--caller", "security-issue-import", "--policy-from", str(probe), "batch-check", manifest]
            code = cli.main_read(argv)
        else:
            argv = [
                "--caller",
                "security-issue-import",
                "--policy-from",
                str(probe),
                "--expect",
                "0" * 16,
                manifest,
            ]
            code = getattr(cli, entry)(argv)
        assert code == 3
        assert "is not a checkout your" in capsys.readouterr().err
    assert seen == []
    assert gh.writes == []


def test_policy_from_on_a_batch_needs_the_policy_to_list_that_checkout(
    workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    # Listed, but for another upstream than the approved policy found there names.
    site = tmp_path / "site"
    approved_dir = _operator(monkeypatch, tmp_path, "acme/other", site)
    (approved_dir / config.approved_copy_name(site)).write_bytes(_write_checkout_policy(site, workspace))
    manifest = _manifest(workspace, [{"op": "issue-add-label", "params": ["12", "needs triage"]}])
    argv = ["--caller", "security-issue-import", "--policy-from", str(site), "--expect", "0" * 16, manifest]
    assert cli.main_batch(argv) == 3
    assert "does not list" in capsys.readouterr().err
    assert gh.writes == []


def test_policy_from_on_a_batch_loads_the_approved_policy_of_a_listed_checkout(
    workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    site = tmp_path / "site"
    approved_dir = _operator(monkeypatch, tmp_path, "acme/product", site)
    data = _write_checkout_policy(site, workspace)
    manifest = _manifest(workspace, [{"op": "issue-add-label", "params": ["12", "needs triage"]}])
    argv = ["--caller", "security-issue-import", "--policy-from", str(site)]
    assert cli.main_batch([*argv, "--expect", "0" * 16, manifest]) == 3
    assert "not an approved copy" in capsys.readouterr().err
    assert gh.writes == []

    (approved_dir / config.approved_copy_name(site)).write_bytes(data)
    assert cli.main_read([*argv, "batch-check", manifest]) == 0
    digest = json.loads(capsys.readouterr().out.splitlines()[-1])["digest"]
    assert gh.writes == []
    assert cli.main_batch([*argv, "--expect", digest, manifest]) == 0
    assert len(gh.writes) == 1


def test_a_repeated_policy_from_is_refused_on_a_batch(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    # argparse keeps the last one; a rule matched on the first must not be steered by the second.
    monkeypatch.setattr(batch, "load", lambda *_a, **_k: cfg)
    manifest = _manifest(workspace, [{"op": "issue-add-label", "params": ["12", "needs triage"]}])
    argv = ["--caller", "c", "--policy-from", "/a", "--policy-from=/b", "--expect", "0" * 16, manifest]
    assert cli.main_batch(argv) == 3
    assert "--policy-from given more than once" in capsys.readouterr().err
    assert gh.writes == []


@pytest.mark.parametrize("entry", ["main_batch", "main_batch_unprompted"])
@pytest.mark.parametrize(
    "spelling",
    [
        ["--call", "security-issue-import", "--expect", "0" * 16],
        ["--caller", "security-issue-import", "--exp", "0" * 16],
        [
            "--caller",
            "security-issue-import",
            "--expect",
            "0" * 16,
            "--policy-f",
            "/tmp",
            "--policy-from",
            ".",
        ],
    ],
    ids=["caller", "expect", "policy-from"],
)
def test_abbreviated_long_options_are_not_accepted(
    entry: str, spelling: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    """Exact spellings only, so the repeated-option checks on the raw argv see every one."""
    with pytest.raises(SystemExit) as exc:
        getattr(cli, entry)([*spelling, "manifest.json"])
    assert exc.value.code == 2  # a usage error, before any policy is read
    assert "error:" in capsys.readouterr().err


# ---- retrying connect-time failures and resuming -------------------------------


def _run(cfg: config.Config, monkeypatch: pytest.MonkeyPatch, digest: str, manifest: str, *extra: str) -> int:
    return _main(
        cfg, monkeypatch, ["--caller", "security-issue-import", "--expect", digest, *extra, manifest]
    )


def test_a_connect_failure_is_retried_and_the_batch_completes(
    cfg: config.Config,
    workspace: Path,
    gh: Gh,
    slept: list[float],
    monkeypatch: pytest.MonkeyPatch,
    capsys: Any,
) -> None:
    manifest = _three(workspace)
    digest = _check(cfg, "security-issue-import", manifest).short
    # Entry 1 succeeds; entry 2's gh cannot get a local port twice, then goes through.
    calls = {"n": 0}
    original = gh.run

    def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        calls["n"] += 1
        if calls["n"] in (2, 3):
            gh.writes.append(argv)
            return subprocess.CompletedProcess(argv, 1, b"", NO_PORT)
        return original(argv, **kwargs)

    monkeypatch.setattr(cli.subprocess, "run", run)

    assert _run(cfg, monkeypatch, digest, manifest) == 0
    assert [w[:3] for w in gh.writes] == [
        ["gh", "api", f"repos/{TRACKER}/issues"],
        ["gh", "issue", "edit"],
        ["gh", "issue", "edit"],
        ["gh", "issue", "edit"],
        ["gh", "issue", "comment"],
    ]
    assert slept == list(transient.DELAYS[:2])
    err = capsys.readouterr().err
    assert "failed before reaching GitHub; retry 1/4" in err and "retry 2/4" in err
    assert os.listdir(workspace) == []


def test_a_failure_after_the_request_was_sent_is_never_retried(
    cfg: config.Config,
    workspace: Path,
    gh: Gh,
    slept: list[float],
    monkeypatch: pytest.MonkeyPatch,
    capsys: Any,
) -> None:
    """A reset on an open connection may follow a comment that landed: retrying would post it twice."""
    manifest = _manifest(
        workspace, [{"op": "issue-comment", "params": ["12", _write(workspace, "c.md", "x")]}]
    )
    digest = _check(cfg, "security-issue-import", manifest).short
    gh.errors = [RESET_AFTER_SEND]

    assert _run(cfg, monkeypatch, digest, manifest) == 4
    assert len(gh.writes) == 1 and slept == []
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert report["failed_before_request"] is False
    assert report["resume"]["start_at_if_not_landed"] == 1
    assert report["resume"]["start_at_if_landed"] is None  # nothing after it


def test_retries_are_bounded_and_the_stop_says_the_entry_did_not_run(
    cfg: config.Config,
    workspace: Path,
    gh: Gh,
    slept: list[float],
    monkeypatch: pytest.MonkeyPatch,
    capsys: Any,
) -> None:
    manifest = _three(workspace)
    digest = _check(cfg, "security-issue-import", manifest).short
    gh.errors = [NO_PORT] * (len(transient.DELAYS) + 1)

    assert _run(cfg, monkeypatch, digest, manifest) == 4
    assert len(gh.writes) == len(transient.DELAYS) + 1  # entry 1, every attempt; nothing after it
    assert slept == list(transient.DELAYS)
    captured = capsys.readouterr()
    report = json.loads(captured.out.strip().splitlines()[-1])
    kept = workspace / "batch.stopped-at-1.json"
    assert report["failed_before_request"] is True
    assert report["unknown"] == 1 and report["succeeded"] == [] and report["not_run"] == [2, 3]
    assert report["resume"] == {"manifest": str(kept), "start_at": 1}
    assert "failed before reaching GitHub, so it did not take effect" in captured.err
    assert "--start-at 1 on" in captured.err
    # Even stopped at entry 1, the stopped manifest runs only with an explicit --start-at.
    gh.writes.clear()
    assert _run(cfg, monkeypatch, digest, str(kept)) == 3
    assert "stopped at entry 1" in capsys.readouterr().err
    assert gh.writes == []
    assert _run(cfg, monkeypatch, digest, str(kept), "--start-at", "1") == 0
    assert len(gh.writes) == 3


def _stopped_at_two(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch
) -> tuple[str, str]:
    manifest = _three(workspace)
    digest = _check(cfg, "security-issue-import", manifest).short
    gh.fail_at = 2
    assert _run(cfg, monkeypatch, digest, manifest) == 4
    gh.fail_at = None
    gh.writes.clear()
    return digest, str(workspace / "batch.stopped-at-2.json")


def test_a_stopped_manifest_resumes_from_the_entry_it_stopped_at(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    digest, kept = _stopped_at_two(cfg, workspace, gh, monkeypatch)
    capsys.readouterr()
    # Same bytes under the new name: the digest the user approved still matches.
    assert _check(cfg, "security-issue-import", kept).short == digest

    assert _run(cfg, monkeypatch, digest, kept, "--start-at", "2") == 0
    assert [w[:3] for w in gh.writes] == [["gh", "issue", "edit"], ["gh", "issue", "comment"]]
    out = capsys.readouterr().out
    assert "resuming at entry 2: entries 1-1 are skipped" in out
    assert json.loads(out.strip().splitlines()[-1]) == {
        "batch": "done",
        "digest": digest,
        "ran": 2,
        "total": 3,
        "skipped": [1],
    }
    # Entry 1 ran in the stopped run, so its files are spent as well.
    assert os.listdir(workspace) == []


def test_a_stopped_manifest_is_never_rerun_from_the_start(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    digest, kept = _stopped_at_two(cfg, workspace, gh, monkeypatch)
    capsys.readouterr()
    assert _run(cfg, monkeypatch, digest, kept) == 3
    assert "stopped at entry 2" in capsys.readouterr().err
    assert _run(cfg, monkeypatch, digest, kept, "--start-at", "1") == 3
    assert "between 2 and 3" in capsys.readouterr().err
    assert gh.writes == []
    assert Path(kept).exists()


def test_start_at_runs_only_entries_of_the_approved_digest(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    """--start-at skips approved entries; it never stands in for the digest of the whole manifest."""
    digest, kept = _stopped_at_two(cfg, workspace, gh, monkeypatch)
    capsys.readouterr()
    (workspace / "comment.md").write_text("an entry nobody approved")
    assert _run(cfg, monkeypatch, digest, kept, "--start-at", "3") == 3
    assert "changed since it was checked" in capsys.readouterr().err
    assert gh.writes == []


@pytest.mark.parametrize("start_at", ["0", "4", "-1"])
def test_start_at_out_of_range_is_refused(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any, start_at: str
) -> None:
    manifest = _three(workspace)
    digest = _check(cfg, "security-issue-import", manifest).short
    assert _run(cfg, monkeypatch, digest, manifest, f"--start-at={start_at}") == 3
    assert "--start-at must be between 1 and 3" in capsys.readouterr().err
    assert gh.writes == []
    assert Path(manifest).exists()


def test_a_repeated_start_at_is_refused(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manifest = _three(workspace)
    digest = _check(cfg, "security-issue-import", manifest).short
    assert _run(cfg, monkeypatch, digest, manifest, "--start-at", "3", "--start-at", "2") == 3
    assert "--start-at given more than once" in capsys.readouterr().err
    assert gh.writes == []


def test_a_resume_that_stops_again_records_the_new_entry(
    cfg: config.Config,
    workspace: Path,
    gh: Gh,
    slept: list[float],
    monkeypatch: pytest.MonkeyPatch,
    capsys: Any,
) -> None:
    digest, kept = _stopped_at_two(cfg, workspace, gh, monkeypatch)
    gh.fail_at = 2  # the second call of the resumed run: entry 3
    assert _run(cfg, monkeypatch, digest, kept, "--start-at", "2") == 4
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert report["succeeded"] == [2] and report["unknown"] == 3 and report["skipped"] == [1]
    assert report["resume"]["manifest"] == str(workspace / "batch.stopped-at-3.json")
    assert not Path(kept).exists()


def test_a_stopped_manifest_is_renamed_without_following_a_symlink_or_replacing_a_file(
    tmp_path: Path, workspace: Path
) -> None:
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text("{}")
    (workspace / "link.json").symlink_to(elsewhere)
    assert rename_regular_file(workspace / "link.json", "moved.json", workspace) is None
    assert elsewhere.exists() and not (workspace / "moved.json").exists()

    (workspace / "a.json").write_text("a")
    (workspace / "b.json").write_text("b")
    assert rename_regular_file(workspace / "a.json", "b.json", workspace) is None
    assert (workspace / "b.json").read_text() == "b" and (workspace / "a.json").exists()
    assert rename_regular_file(workspace / "a.json", "../out.json", workspace) is None
    assert rename_regular_file(workspace / "a.json", "c.json", workspace) == workspace / "c.json"
    assert (workspace / "c.json").read_text() == "a" and not (workspace / "a.json").exists()


# ---- body rewrites, record pushes and security-report comments ------------------
#
# A bulk sync rewrites tracker bodies, pushes the regenerated records and posts
# comments the reporter sees on the upstream security report. The last two leave
# the private tracker, so each is held to one fixed destination, and the record
# push can never move a record to PUBLIC.

SYNC = "security-issue-sync"
GHSA = "GHSA-abcd-efgh-ijkl"
RECORD_ID = "CVE-2026-12345"


def _record(workspace: Path, state: object = "READY", name: str = "record.json", rid: str = RECORD_ID) -> str:
    document: dict[str, object] = {"dataType": "CVE_RECORD", "cveMetadata": {"cveId": rid}}
    if state is not None:
        document["CNA_private"] = {"state": state}
    return _write(workspace, name, json.dumps(document))


def _sync_three(workspace: Path) -> str:
    body = _write(workspace, "body-12.md", "### Summary\n\nregenerated body\n")
    record = _record(workspace)
    comment = _write(workspace, "comment.md", "\nThanks for the report; a fix is planned.\n\nMore text.\n")
    return _manifest(
        workspace,
        [
            {"op": "issue-edit-body", "params": ["12", body]},
            {"op": "cve-record-update", "params": ["acme", RECORD_ID, record]},
            {"op": "advisory-comment", "params": [GHSA, comment]},
        ],
    )


def test_a_sync_batch_rewrites_bodies_pushes_records_and_comments_in_order(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manifest = _sync_three(workspace)
    digest = _check(cfg, SYNC, manifest).short

    assert _main(cfg, monkeypatch, ["--caller", SYNC, "--expect", digest, manifest]) == 0

    edit, push, comment = gh.writes
    assert edit == ["gh", "issue", "edit", "12", "--repo", TRACKER, "--body-file", "-"]
    assert cve_tool.is_cve_tool_argv(push)
    assert push[5:] == [
        "vulnogram-api-record-update",
        "--pmc",
        "acme",
        "--cve-id",
        RECORD_ID,
        "--json-file",
        "-",
        "--no-promote-to-public",
    ]
    assert comment == [
        "gh",
        "api",
        "--method",
        "POST",
        f"repos/acme/product/security-advisories/{GHSA}/comments",
        "-F",
        "body=@-",
    ]
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["batch"] == "done"
    # Every body, record and comment file is consumed, and the manifest with them.
    assert os.listdir(workspace) == []


def test_the_summary_says_where_each_outbound_entry_writes(cfg: config.Config, workspace: Path) -> None:
    checked = _check(cfg, SYNC, _sync_three(workspace))
    text = batch.summary(checked, SYNC, f"{TRACKER} (private: confirmed)")
    head, edit, push, comment = text.splitlines()
    assert head.endswith(
        "1 private-tracker write(s) on acme/tracker (private: confirmed), and 2 outside the tracker (marked ->)"
    )
    body_sha = hashlib.sha256(b"### Summary\n\nregenerated body\n").hexdigest()[:12]
    assert edit.endswith(f"issue-edit-body  number=12  body=<file, 30 bytes, sha256 {body_sha}>")
    assert "->" not in edit
    assert f"cve_id={RECORD_ID}" in push
    assert push.endswith(f"-> CVE tool record {RECORD_ID} (acme), state READY, never to PUBLIC")
    assert f"ghsa={GHSA}" in comment
    assert comment.endswith(
        f"-> comment the reporter sees, on acme/product advisory {GHSA}: "
        '"Thanks for the report; a fix is planned."'
    )
    # Only the first line is previewed.
    assert "More text" not in text


def test_a_long_or_unprintable_first_line_is_cut_short_in_the_preview() -> None:
    preview = json.loads(batch._preview(("x\x1b[31m" + "y" * 200).encode()))
    assert "\x1b" not in preview
    assert len(preview) == batch._PREVIEW_CHARS
    assert preview.endswith("…")
    assert batch._preview(b"") == '""'


def test_batch_check_marks_a_batch_with_outbound_entries_prompted_only(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manifest = _sync_three(workspace)
    monkeypatch.setattr(batch, "load", lambda *_a, **_k: cfg)
    _nothing_writes(monkeypatch)
    assert cli.main_read(["--caller", SYNC, "batch-check", manifest]) == 0
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert report["outside_tracker"] == 2
    assert report["prompted_only"] is True


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ({"op": "issue-edit-body", "params": ["twelve", "BODY"]}, "number"),
        ({"op": "issue-edit-body", "params": ["12"]}, "entry 2"),
        ({"op": "advisory-comment", "params": ["GHSA-nope", "BODY"]}, "GHSA id"),
        ({"op": "cve-record-update", "params": ["acme", "CVE-26-1", "RECORD"]}, "CVE id"),
        ({"op": "cve-record-update", "params": ["../acme", RECORD_ID, "RECORD"]}, "entry 2"),
        ({"op": "cve-record-update", "params": ["acme", "CVE-2026-99999", "RECORD"]}, "not the target"),
    ],
)
def test_an_outbound_or_body_entry_with_bad_params_refuses_the_whole_batch(
    cfg: config.Config,
    workspace: Path,
    gh: Gh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: Any,
    entry: dict[str, Any],
    message: str,
) -> None:
    files = {"BODY": _write(workspace, "b.md", "text"), "RECORD": _record(workspace)}
    entry = {"op": entry["op"], "params": [files.get(p, p) for p in entry["params"]]}
    manifest = _manifest(workspace, [{"op": "issue-add-label", "params": ["12", "needs triage"]}, entry])
    _nothing_writes(monkeypatch)
    with pytest.raises(batch.BatchRefused, match=message):
        _check(cfg, SYNC, manifest)
    code = _main(cfg, monkeypatch, ["--caller", SYNC, "--expect", "0" * 16, manifest])
    assert code in (3, batch.EXIT_UNLISTED)
    assert "entry 2" in capsys.readouterr().err
    assert gh.writes == []


def test_a_pmc_the_policy_does_not_list_is_an_unlisted_value(cfg: config.Config, workspace: Path) -> None:
    record = _record(workspace)
    manifest = _manifest(workspace, [{"op": "cve-record-update", "params": ["other", RECORD_ID, record]}])
    with pytest.raises(batch.BatchUnlisted):
        _check(cfg, SYNC, manifest)


@pytest.mark.parametrize("op", ["issue-edit-body", "advisory-comment", "cve-record-update"])
def test_a_body_file_outside_the_workspace_is_refused(
    cfg: config.Config, workspace: Path, tmp_path: Path, op: str
) -> None:
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"cveMetadata": {"cveId": RECORD_ID}}))
    params = {
        "issue-edit-body": ["12", str(outside)],
        "advisory-comment": [GHSA, str(outside)],
        "cve-record-update": ["acme", RECORD_ID, str(outside)],
    }[op]
    manifest = _manifest(workspace, [{"op": op, "params": params}])
    with pytest.raises(batch.BatchRefused, match="workspace"):
        _check(cfg, SYNC, manifest)


@pytest.mark.parametrize(
    ("op", "params"),
    [
        ("issue-edit-body", ["12", "BODY"]),
        ("advisory-comment", [GHSA, "BODY"]),
        ("cve-record-update", ["acme", RECORD_ID, "RECORD"]),
    ],
)
def test_a_caller_lacking_the_grant_for_one_entry_refuses_the_whole_batch(
    cfg: config.Config,
    workspace: Path,
    gh: Gh,
    monkeypatch: pytest.MonkeyPatch,
    op: str,
    params: list[str],
) -> None:
    files = {"BODY": _write(workspace, "b.md", "text"), "RECORD": _record(workspace)}
    manifest = _manifest(
        workspace,
        [
            {"op": "issue-add-label", "params": ["12", "needs triage"]},
            {"op": op, "params": [files.get(p, p) for p in params]},
        ],
    )
    # The caller holds issue-add-label but not the entry under test.
    narrowed = dataclasses.replace(
        cfg, callers={**cfg.callers, "security-issue-triage": ("issue-add-label",)}
    )
    _nothing_writes(monkeypatch)
    with pytest.raises(batch.BatchRefused, match=f"not permitted to run '{op}'"):
        _check(narrowed, "security-issue-triage", manifest)
    code = _main(narrowed, monkeypatch, ["--caller", "security-issue-triage", "--expect", "0" * 16, manifest])
    assert code == 3
    assert gh.writes == []
    assert Path(manifest).exists()


@pytest.mark.parametrize("state", ["PUBLIC", "public", " Public "])
def test_a_batch_never_pushes_a_record_to_public(
    cfg: config.Config,
    workspace: Path,
    gh: Gh,
    monkeypatch: pytest.MonkeyPatch,
    capsys: Any,
    state: str,
) -> None:
    manifest = _manifest(
        workspace,
        [
            {"op": "issue-add-label", "params": ["12", "needs triage"]},
            {"op": "cve-record-update", "params": ["acme", RECORD_ID, _record(workspace, state)]},
        ],
    )
    _nothing_writes(monkeypatch)
    with pytest.raises(batch.BatchRefused, match="never pushes a record to PUBLIC"):
        _check(cfg, SYNC, manifest)
    assert _main(cfg, monkeypatch, ["--caller", SYNC, "--expect", "0" * 16, manifest]) == 3
    assert "never pushes a record to PUBLIC" in capsys.readouterr().err
    assert gh.writes == []


@pytest.mark.parametrize(
    "tamper",
    [
        lambda argv: [a for a in argv if a != "--no-promote-to-public"],
        lambda argv: [*argv, "--allow-state-downgrade"],
        lambda argv: [*argv, "--full-replace"],
    ],
)
def test_a_record_push_without_its_guard_flag_or_with_an_override_is_refused(
    cfg: config.Config, workspace: Path, monkeypatch: pytest.MonkeyPatch, tamper: Any
) -> None:
    # Should the catalogue's builder ever drift, the batch still refuses a push
    # that could move a record to PUBLIC or skip a merge-mode guard.
    real = ops.OPS["cve-record-update"]
    monkeypatch.setitem(
        ops.OPS,
        "cve-record-update",
        dataclasses.replace(real, build=lambda cfg_, **p: tamper(real.build(cfg_, **p))),
    )
    record = _record(workspace)
    manifest = _manifest(workspace, [{"op": "cve-record-update", "params": ["acme", RECORD_ID, record]}])
    with pytest.raises(batch.BatchRefused, match="no-promote-to-public"):
        _check(cfg, SYNC, manifest)


def test_allocation_and_record_publish_stay_out_of_a_batch(cfg: config.Config, workspace: Path) -> None:
    title = _write(workspace, "title.txt", "Importer reads outside its root")
    manifest = _manifest(workspace, [{"op": "cve-allocate", "params": ["acme", title]}])
    with pytest.raises(batch.BatchRefused, match="cannot be batched"):
        _check(cfg, SYNC, manifest)
    # Publishing a record is no vetted operation at all, so no manifest can name it.
    assert "vulnogram-api-record-publish" not in cve_tool.SCRIPTS
    assert not any("publish" in name and "record" in name for name in ops.OPS)


def test_an_advisory_comment_aimed_off_the_upstream_is_refused(
    cfg: config.Config, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = ops.OPS["advisory-comment"]

    def elsewhere(cfg_: dict[str, str], **p: str) -> list[str]:
        built = real.build(cfg_, **p)
        assert isinstance(built, list)
        return [a.replace("acme/product", "acme/elsewhere") for a in built]

    monkeypatch.setitem(ops.OPS, "advisory-comment", dataclasses.replace(real, build=elsewhere))
    comment = _write(workspace, "c.md", "hello")
    manifest = _manifest(workspace, [{"op": "advisory-comment", "params": [GHSA, comment]}])
    with pytest.raises(batch.BatchRefused, match="upstream repository"):
        _check(cfg, SYNC, manifest)


def test_the_unprompted_entry_point_refuses_a_batch_with_outbound_entries(
    tmp_path: Path, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    none = _config(tmp_path, workspace, "none")
    manifest = _sync_three(workspace)
    digest = _check(none, SYNC, manifest).short
    assert _unprompted(none, monkeypatch, ["--caller", SYNC, "--expect", digest, manifest]) == 3
    err = capsys.readouterr().err
    assert "runs only private-tracker writes" in err
    assert "advisory-comment" in err and "cve-record-update" in err
    assert gh.writes == []
    # The prompted entry point runs the same manifest under the same policy.
    assert _main(none, monkeypatch, ["--caller", SYNC, "--expect", digest, manifest]) == 0
    assert len(gh.writes) == 3


def test_an_unprompted_body_rewrite_batch_runs_under_none(
    tmp_path: Path, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch
) -> None:
    none = _config(tmp_path, workspace, "none")
    body = _write(workspace, "body-12.md", "regenerated")
    manifest = _manifest(workspace, [{"op": "issue-edit-body", "params": ["12", body]}])
    digest = _check(none, SYNC, manifest).short
    assert _unprompted(none, monkeypatch, ["--caller", SYNC, "--expect", digest, manifest]) == 0
    assert gh.writes[0][:4] == ["gh", "issue", "edit", "12"]


def test_a_changed_record_changes_the_digest(cfg: config.Config, workspace: Path) -> None:
    manifest = _sync_three(workspace)
    before = _check(cfg, SYNC, manifest).digest
    _record(workspace, "REVIEW")
    assert _check(cfg, SYNC, manifest).digest != before


def test_a_failed_record_push_stops_with_an_unknown_outcome_and_says_where_to_look(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manifest = _sync_three(workspace)
    digest = _check(cfg, SYNC, manifest).short
    gh.fail_at = 2
    assert _main(cfg, monkeypatch, ["--caller", SYNC, "--expect", digest, manifest]) == 4
    captured = capsys.readouterr()
    report = json.loads(captured.out.strip().splitlines()[-1])
    assert report["succeeded"] == [1] and report["unknown"] == 2 and report["not_run"] == [3]
    assert report["failed_before_request"] is False
    assert "read the record (cve-record-fetch)" in captured.err
    # Nothing is consumed on a stop; the resume runs from the record push on.
    assert (workspace / "record.json").exists() and (workspace / "comment.md").exists()
    kept = report["resume"]["manifest"]
    assert _main(cfg, monkeypatch, ["--caller", SYNC, "--expect", digest, "--start-at", "2", kept]) == 0
    assert os.listdir(workspace) == []


def test_identity_refusal_resumes_at_the_unsent_entry(
    cfg: config.Config, workspace: Path, gh: Gh, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    manifest = _three(workspace)
    digest = _check(cfg, "security-issue-import", manifest).short
    monkeypatch.setenv(agent_identity.INSTANCE, "session-1")
    operations = []

    def exchange(**event):
        operations.append(event["operation"])
        if len(operations) == 2:
            raise agent_identity.IdentityError
        return {"ok": True, "instance_id": "session-1", "principal_id": "person-1"}

    monkeypatch.setattr(agent_identity, "_exchange", exchange)
    assert _run(cfg, monkeypatch, digest, manifest) == cli.EXIT_POLICY
    assert operations == ["issue-create-labeled", "issue-add-label"]
    assert len(gh.writes) == 1
    captured = capsys.readouterr()
    report = json.loads(captured.out.strip().splitlines()[-1])
    kept = workspace / "batch.stopped-at-2.json"
    assert report["failed_before_request"] is True
    assert report["resume"] == {"manifest": str(kept), "start_at": 2}
    assert "outcome is unknown" not in captured.err
    assert _run(cfg, monkeypatch, digest, str(kept), "--start-at", "2") == cli.EXIT_OK
    assert operations == ["issue-create-labeled", "issue-add-label", "issue-add-label", "issue-comment"]
    assert len(gh.writes) == 3
