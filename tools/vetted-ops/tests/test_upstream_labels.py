# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""Which upstream labels the label operations admit: listed, patterned, defined on the repo, never guarded."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from vetted_ops import cli, config, ops

POLICY = """
workspace = '{workspace}'

[repos]
upstream = "acme/product"

[values]
upstream_labels = {labels}
{extra}

[callers]
"pr-management-triage" = ["pr-add-label", "pr-remove-label", "pr-list-label", "repo-issue-add-label"]
"""


def _policy(
    tmp_path: Path, extra: str = "", labels: str = '["ready for maintainer review", "use project ci"]'
) -> Path:
    workspace = tmp_path / "scratch"
    workspace.mkdir(mode=0o700, exist_ok=True)
    path = tmp_path / "config.toml"
    path.write_text(POLICY.format(workspace=workspace, extra=extra, labels=labels))
    return path


class _Gh:
    """A fake `gh`: answers `gh label list` with the given names and records every call."""

    def __init__(
        self, names: list[str] | None = None, returncode: int = 0, stdout: bytes | None = None
    ) -> None:
        self.calls: list[list[str]] = []
        self.returncode = returncode
        self.stdout = (
            stdout if stdout is not None else json.dumps([{"name": n} for n in names or []]).encode()
        )

    def __call__(self, argv: list[str], **_k: object) -> Any:
        self.calls.append(argv)
        return type("Done", (), {"returncode": self.returncode, "stdout": self.stdout})()


def _run(path: Path, *argv: str) -> int:
    return cli.main(["--caller", "pr-management-triage", "--config", str(path), "--dry-run", *argv])


@pytest.fixture()
def gh(monkeypatch: pytest.MonkeyPatch) -> _Gh:
    fake = _Gh(["ready for maintainer review", "area:scheduler", "Good First Issue", "use project ci"])
    monkeypatch.setattr(cli.subprocess, "run", fake)
    return fake


# -- listed and patterned ------------------------------------------------------


def test_a_listed_label_is_admitted_without_reading_the_repository(tmp_path: Path, gh: _Gh) -> None:
    path = _policy(tmp_path, "upstream_labels_from_repo = true")
    assert _run(path, "pr-add-label", "7", "ready for maintainer review") == cli.EXIT_OK
    assert gh.calls == []


def test_a_listed_guarded_label_is_still_admitted(tmp_path: Path, gh: _Gh) -> None:
    # The policy's author named it: the guard only stops the widening routes.
    assert _run(_policy(tmp_path), "pr-add-label", "7", "use project ci") == cli.EXIT_OK


def test_a_pattern_admits_a_label_family(tmp_path: Path, gh: _Gh) -> None:
    path = _policy(tmp_path, "upstream_labels_patterns = ['area:[a-z-]+']")
    assert _run(path, "pr-add-label", "7", "area:scheduler") == cli.EXIT_OK
    assert _run(path, "pr-add-label", "7", "kind:bug") == cli.EXIT_UNLISTED


def test_a_pattern_never_admits_a_guarded_label_to_a_write(tmp_path: Path, gh: _Gh) -> None:
    path = _policy(tmp_path, "upstream_labels_patterns = ['kind:[a-z ]+']")
    assert _run(path, "pr-add-label", "7", "kind:testing") == cli.EXIT_UNLISTED
    assert _run(path, "pr-remove-label", "7", "kind:release") == cli.EXIT_UNLISTED


def test_a_read_may_filter_by_a_patterned_guarded_label(tmp_path: Path, gh: _Gh) -> None:
    path = _policy(tmp_path, "upstream_labels_patterns = ['kind:[a-z ]+']")
    assert _run(path, "pr-list-label", "kind:testing") == cli.EXIT_OK


@pytest.mark.parametrize("value", ['area:x" is:closed', "area:a,area:b", "area:x\\y", " area:x"])
def test_a_pattern_admits_only_a_plain_name(value: str) -> None:
    validate = ops.upstream_label([], [re.compile(r"area:.+")])
    with pytest.raises(ops.ParamError):
        validate(value)


# -- defined on the repository -------------------------------------------------


def test_a_label_the_repository_defines_is_admitted(tmp_path: Path, gh: _Gh) -> None:
    path = _policy(tmp_path, "upstream_labels_from_repo = true")
    assert _run(path, "pr-add-label", "7", "area:scheduler") == cli.EXIT_OK
    assert gh.calls[0][:5] == ["gh", "label", "list", "--repo", "acme/product"]


@pytest.mark.parametrize("value", ["good first issue", "GOOD FIRST ISSUE"])
def test_only_the_exact_spelling_on_the_repository_is_admitted(value: str) -> None:
    # A respelling from the forge would reach gh without passing the guard or the plain-name check.
    validate = ops.upstream_label([], repo_labels=lambda: ["Good First Issue"])
    assert validate("Good First Issue") == "Good First Issue"
    with pytest.raises(ops.ParamError):
        validate(value)


def test_a_case_sensitive_guard_cannot_be_dodged_by_case() -> None:
    validate = ops.upstream_label([], guards=[re.compile("^OK to run$")], repo_labels=lambda: ["OK to run"])
    with pytest.raises(ops.ParamError, match="guarded"):
        validate("OK to run")
    with pytest.raises(ops.ParamError):
        validate("ok to run")


def test_a_label_the_repository_lacks_is_refused(tmp_path: Path, gh: _Gh) -> None:
    path = _policy(tmp_path, "upstream_labels_from_repo = true")
    assert _run(path, "pr-add-label", "7", "area:nowhere") == cli.EXIT_UNLISTED


def test_a_guarded_label_the_repository_defines_is_refused_unless_listed(tmp_path: Path, gh: _Gh) -> None:
    path = _policy(tmp_path, "upstream_labels_from_repo = true", labels='["ready for maintainer review"]')
    assert _run(path, "pr-add-label", "7", "use project ci") == cli.EXIT_UNLISTED
    assert gh.calls == []


@pytest.mark.parametrize(("returncode", "stdout"), [(1, b""), (0, b"not json"), (0, b'{"name": 1}')])
def test_an_unreadable_label_list_admits_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, returncode: int, stdout: bytes
) -> None:
    monkeypatch.setattr(cli.subprocess, "run", _Gh(returncode=returncode, stdout=stdout))
    path = _policy(tmp_path, "upstream_labels_from_repo = true")
    assert _run(path, "pr-add-label", "7", "area:scheduler") != cli.EXIT_OK


def test_without_the_opt_in_the_repository_is_never_read(tmp_path: Path, gh: _Gh) -> None:
    assert _run(_policy(tmp_path), "pr-add-label", "7", "area:scheduler") == cli.EXIT_UNLISTED
    assert gh.calls == []


# -- the guard ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "label",
    [
        "use project ci",
        "area:CI",
        "safe to test",
        "kind:testing",
        "auto-merge",
        "automerge",
        "backport-to-v3-1",
        "needs release",
        "deploy:staging",
    ],
)
def test_the_default_guard_catches_labels_that_make_the_forge_act(label: str) -> None:
    guards = [re.compile(p) for p in config.DEFAULT_LABEL_GUARDS]
    with pytest.raises(ops.ParamError, match="guarded"):
        ops.upstream_label([], [re.compile(".+")], guards)(label)


@pytest.mark.parametrize(
    "label", ["area:scheduler", "kind:bug", "family:tools", "good first issue", "latest"]
)
def test_the_default_guard_lets_ordinary_labels_through(label: str) -> None:
    guards = [re.compile(p) for p in config.DEFAULT_LABEL_GUARDS]
    assert ops.upstream_label([], [re.compile(".+")], guards)(label) == label


def test_a_policy_may_name_its_own_guards(tmp_path: Path, gh: _Gh) -> None:
    path = _policy(
        tmp_path, "upstream_labels_patterns = ['[a-z: ]+']\nupstream_labels_guarded = ['(?i)^ok to run$']"
    )
    assert _run(path, "pr-add-label", "7", "ok to run") == cli.EXIT_UNLISTED
    assert _run(path, "pr-add-label", "7", "kind:testing") == cli.EXIT_OK


def test_an_empty_guard_list_turns_the_guard_off(tmp_path: Path) -> None:
    assert config.load(_policy(tmp_path, "upstream_labels_guarded = []")).label_guards() == []


def test_a_missing_guard_key_keeps_the_defaults(tmp_path: Path) -> None:
    guards = config.load(_policy(tmp_path)).label_guards()
    assert [g.pattern for g in guards] == list(config.DEFAULT_LABEL_GUARDS)


# -- the policy keys are checked when it loads -----------------------------------------


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ('upstream_labels_from_repo = "yes"', "true or false"),
        ("upstream_labels_guarded = ['(unclosed']", "not a valid regular expression"),
        ("upstream_labels_guarded = 'ci'", "must be a list"),
        ("upstream_labels_patterns = ['.*']", "matches the empty string"),
    ],
)
def test_malformed_label_keys_are_refused_at_load(tmp_path: Path, extra: str, message: str) -> None:
    with pytest.raises(config.ConfigError, match=message):
        config.load(_policy(tmp_path, extra))


# -- the unprompted label dispatcher ---------------------------------------------------


def _label(path: Path, *argv: str) -> int:
    return cli.main_label(["--caller", "pr-management-triage", "--config", str(path), "--dry-run", *argv])


def test_the_label_dispatcher_adds_and_removes_an_ordinary_label(tmp_path: Path, gh: _Gh) -> None:
    path = _policy(tmp_path, "upstream_labels_patterns = ['area:[a-z-]+']")
    assert _label(path, "pr-add-label", "7", "ready for maintainer review") == cli.EXIT_OK
    assert _label(path, "pr-remove-label", "7", "area:scheduler") == cli.EXIT_OK
    assert _label(path, "repo-issue-add-label", "7", "area:scheduler") == cli.EXIT_OK


def test_the_label_dispatcher_refuses_a_listed_guarded_label(
    tmp_path: Path, gh: _Gh, capsys: pytest.CaptureFixture[str]
) -> None:
    # `vetted-op` admits it (the policy names it); the unprompted entry point never does.
    path = _policy(tmp_path)
    assert _run(path, "pr-add-label", "7", "use project ci") == cli.EXIT_OK
    assert _label(path, "pr-add-label", "7", "use project ci") == cli.EXIT_POLICY
    assert "run it through 'vetted-op'" in capsys.readouterr().err


def test_the_label_dispatcher_keeps_the_default_guards_when_the_policy_drops_them(
    tmp_path: Path, gh: _Gh
) -> None:
    path = _policy(tmp_path, "upstream_labels_guarded = []")
    assert _run(path, "pr-add-label", "7", "use project ci") == cli.EXIT_OK
    assert _label(path, "pr-add-label", "7", "use project ci") == cli.EXIT_POLICY


def test_the_label_dispatcher_also_applies_the_guards_the_policy_names(tmp_path: Path, gh: _Gh) -> None:
    path = _policy(tmp_path, "upstream_labels_guarded = ['(?i)maintainer']")
    assert _label(path, "pr-add-label", "7", "ready for maintainer review") == cli.EXIT_POLICY


def test_the_label_dispatcher_still_offers_to_list_an_unlisted_label(tmp_path: Path, gh: _Gh) -> None:
    assert _label(_policy(tmp_path), "pr-add-label", "7", "area:nowhere") == cli.EXIT_UNLISTED


@pytest.mark.parametrize("operation", ["pr-list-label", "pr-comment", "pr-close"])
def test_the_label_dispatcher_runs_nothing_but_the_label_writes(
    tmp_path: Path, gh: _Gh, operation: str, capsys: pytest.CaptureFixture[str]
) -> None:
    # pr-list-label is granted to the caller: the entry point refuses it anyway.
    assert _label(_policy(tmp_path), operation, "7", "area:scheduler") == cli.EXIT_POLICY
    assert "this is the label dispatcher" in capsys.readouterr().err


def test_the_label_dispatcher_still_needs_the_callers_grant(tmp_path: Path, gh: _Gh) -> None:
    path = _policy(tmp_path)
    path.write_text(path.read_text().replace('"pr-add-label", ', ""))
    assert _label(path, "pr-add-label", "7", "ready for maintainer review") == cli.EXIT_POLICY


def test_the_label_dispatcher_lists_only_the_label_writes(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main_label(["list-ops"]) == cli.EXIT_OK
    listed = {line.split()[1] for line in capsys.readouterr().out.splitlines() if line.startswith("write")}
    assert listed == set(cli.LABEL_OPS)


def test_every_label_operation_is_an_upstream_label_write() -> None:
    for name in cli.LABEL_OPS:
        op = ops.resolve(name)
        assert op.writes and op.params == ("number", "label") and op.enums == {"label": "upstream_labels"}
