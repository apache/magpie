# SPDX-License-Identifier: Apache-2.0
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

"""The runner `ci.yml` picks for prek and pytest from a `ci-runner:<label>` pull request label.

Reads the workflow text with regular expressions, as `test_ci_gate.py` does: no
YAML dependency, and only the literal shapes these workflows use.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from textwrap import dedent

import pytest

_WORKFLOWS = Path(__file__).resolve().parents[3] / ".github/workflows"
_CI = (_WORKFLOWS / "ci.yml").read_text(encoding="utf-8")

#: GitHub-hosted Linux runners for public repositories (docs.github.com,
#: "GitHub-hosted runners" reference). A label outside this list would queue
#: forever, so the expression may name only these.
_HOSTED = {
    "ubuntu-latest",
    "ubuntu-slim",
    "ubuntu-22.04",
    "ubuntu-24.04",
    "ubuntu-26.04",
    "ubuntu-22.04-arm",
    "ubuntu-24.04-arm",
    "ubuntu-26.04-arm",
}
_NO_SLIM = "ci-runner:no-slim"
_GUARD = f" && !contains(github.event.pull_request.labels.*.name, '{_NO_SLIM}')"
_PAIR = re.compile(
    r"contains\(github\.event\.pull_request\.labels\.\*\.name, '(ci-runner:[^']+)'\)"
    rf"({re.escape(_GUARD)})? && '([^']+)'"
)
#: `runs-on` of a job that runs on `ubuntu-slim` unless the pull request says no.
_SLIM_UNLESS_NO = f"${{{{ contains(github.event.pull_request.labels.*.name, '{_NO_SLIM}') && 'ubuntu-latest' || 'ubuntu-slim' }}}}"
_PICK = "- id: pytest"
_HELPER = 'sh plugins/magpie-setup/launcher/magpie-python tools/dev/ci-pytest-batches.py "${args[@]}"'


def _job(text: str, name: str) -> str:
    match = re.search(rf"(?ms)^  {re.escape(name)}:\n(.*?)(?=^  \S|\Z)", text)
    assert match is not None, f"no {name} job"
    return match[1]


def _folded(block: str, key: str, indent: int) -> str:
    """The `key: >-` scalar at `indent`, folded into one line."""
    match = re.search(rf"(?m)^ {{{indent}}}{re.escape(key)}: >-\n((?: {{{indent + 2}}}.*\n)+)", block)
    assert match is not None, f"no folded {key}"
    return " ".join(line.strip() for line in match[1].splitlines())


def _expressions() -> dict[str, str]:
    return {
        "changes": _folded(_job(_CI, "changes"), "RUNNER", 10),
        "prek": _folded(_job(_CI, "prek"), "runner", 6),
        "changes runs-on": _folded(_job(_CI, "changes"), "runs-on", 4),
    }


def _pairs(expression: str) -> list[tuple[str, str]]:
    return [(label, value) for label, _, value in _PAIR.findall(expression)]


def _evaluate(expression: str, labels: list[str]) -> str:
    """What the `a && 'x' || b && 'y' || 'default'` chain yields for these labels."""
    for label, guard, value in _PAIR.findall(expression):
        if label in labels and not (guard and _NO_SLIM in labels):
            return value
    default = re.search(r"\|\| '([^']+)' \}\}$", expression)
    assert default is not None, "the chain must end in a quoted default"
    return default[1]


def test_prek_pytest_and_the_first_job_use_the_same_runner_expression():
    expressions = _expressions()
    assert expressions["changes"] == expressions["prek"] == expressions["changes runs-on"]


def test_the_expression_is_only_label_checks_and_literals():
    expression = _expressions()["changes"]
    assert expression.startswith("${{ ") and expression.endswith(" }}")
    body = expression[4:-3]
    rest = _PAIR.sub("PAIR", body)
    assert re.fullmatch(r"PAIR(?: \|\| PAIR)* \|\| '[^']+'", rest), rest


def test_each_label_names_the_runner_it_selects():
    pairs = _pairs(_expressions()["changes"])
    assert pairs, "no ci-runner labels"
    for label, value in pairs:
        assert label == f"ci-runner:{value}"
    values = [value for _, value in pairs]
    assert len(values) == len(set(values))


def test_only_github_hosted_runners_can_be_selected():
    expression = _expressions()["changes"]
    values = {value for _, value in _pairs(expression)} | {_evaluate(expression, [])}
    assert values <= _HOSTED
    assert "ubuntu-slim" in values


@pytest.mark.parametrize(
    ("labels", "runner"),
    [
        ([], "ubuntu-latest"),
        (["family:ci", "capability:platform"], "ubuntu-latest"),
        (["ci-runner:ubuntu-latest"], "ubuntu-latest"),
        (["ci-runner:ubuntu-24.04"], "ubuntu-24.04"),
        (["ci-runner:ubuntu-slim"], "ubuntu-slim"),
        (["ci-runner:ubuntu-24.04-arm"], "ubuntu-24.04-arm"),
        (["ci-runner:self-hosted"], "ubuntu-latest"),
        (["ci-runner:ubuntu-24.04-arm", "ci-runner:ubuntu-slim"], "ubuntu-slim"),
        ([_NO_SLIM], "ubuntu-latest"),
        ([_NO_SLIM, "ci-runner:ubuntu-slim"], "ubuntu-latest"),
        ([_NO_SLIM, "ci-runner:ubuntu-slim", "ci-runner:ubuntu-24.04-arm"], "ubuntu-24.04-arm"),
    ],
)
def test_the_runner_for_these_labels(labels, runner):
    assert _evaluate(_expressions()["changes"], labels) == runner


def test_the_called_workflows_run_on_the_picked_runner():
    tests = (_WORKFLOWS / "tests.yml").read_text(encoding="utf-8")
    prek = (_WORKFLOWS / "pre-commit.yml").read_text(encoding="utf-8")
    assert "    runs-on: ${{ inputs.runner }}\n" in _job(tests, "pytest")
    for name in ("hooks", "types-links-mods"):
        assert "    runs-on: ${{ inputs.runner }}\n" in _job(prek, name)
    assert "      runner: ${{ needs.changes.outputs.runner }}\n" in _job(_CI, "tests")


def test_only_the_slim_choice_yields_to_no_slim():
    guarded = [value for _, guard, value in _PAIR.findall(_expressions()["changes"]) if guard]
    assert guarded == ["ubuntu-slim"]


def test_the_gate_runs_on_ubuntu_latest():
    assert "    runs-on: ubuntu-latest\n" in _job(_CI, "ci-ok")


def test_no_slim_moves_every_slim_job():
    tests = (_WORKFLOWS / "tests.yml").read_text(encoding="utf-8")
    codeql = (_WORKFLOWS / "codeql.yml").read_text(encoding="utf-8")
    assert f"    runs-on: {_SLIM_UNLESS_NO}\n" in _job(tests, "packaged-tools")
    assert (
        "    runs-on: ${{ (matrix.language == 'python' || contains(github.event.pull_request.labels.*.name, "
        f"'{_NO_SLIM}')) && 'ubuntu-latest' || 'ubuntu-slim' }}}}\n"
    ) in _job(codeql, "analyze")
    # No other job of this run is left on a bare `ubuntu-slim`.
    for name, text in (("ci.yml", _CI), ("tests.yml", tests), ("codeql.yml", codeql)):
        bare = re.findall(r"(?m)^    runs-on: ubuntu-slim$", text)
        assert not bare, name


def _pick_script() -> str:
    step = _job(_CI, "changes").split(_PICK, 1)[1]
    run = re.search(r"(?m)^        run: \|\n((?:          [^\n]*\n|\n)+)", step)
    assert run is not None, "the pick step has no run block"
    script = dedent(run[1])
    assert script.count(_HELPER) == 1
    # Stand in for the helper: print the arguments it would get, as JSON.
    return script.replace(_HELPER, """jq -cn '$ARGS.positional' --args -- "${args[@]}\"""")


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("jq") is None, reason="needs bash and jq")
@pytest.mark.parametrize(
    ("event", "runner", "args"),
    [
        (
            "pull_request",
            "ubuntu-latest",
            ["--changed-file", "CHANGED", "--base-ref", "BASE", "--single-job"],
        ),
        (
            "pull_request",
            "ubuntu-24.04-arm",
            ["--changed-file", "CHANGED", "--base-ref", "BASE", "--single-job"],
        ),
        ("pull_request", "ubuntu-slim", ["--changed-file", "CHANGED", "--base-ref", "BASE"]),
        ("schedule", "ubuntu-latest", ["--single-job"]),
        ("workflow_dispatch", "ubuntu-slim", []),
    ],
)
def test_one_job_on_a_multi_core_runner_and_batches_on_slim(tmp_path, event, runner, args):
    output = tmp_path / "output"
    env = {
        **os.environ,
        "EVENT": event,
        "RUNNER": runner,
        "BASE_SHA": "BASE",
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_OUTPUT": str(output),
    }
    completed = subprocess.run(
        ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", _pick_script()],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    lines = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert lines["runner"] == runner
    expected = [str(tmp_path / "changed-files.txt") if a == "CHANGED" else a for a in args]
    assert json.loads(lines["batches"]) == expected
