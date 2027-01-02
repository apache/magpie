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

"""Exercise the actual `ci-ok` shell gate of `ci.yml`, and the skips it relies on.

The field reader supports literal needs lists (inline or block), scalar
conditions, quotes, and comments. It is not a general YAML parser: aliases,
tags, and folded scalars are outside this workflow test's supported syntax.
"""

import itertools
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from textwrap import dedent
from typing import NoReturn

import pytest

_WORKFLOWS = Path(__file__).resolve().parents[3] / ".github/workflows"
_RESULTS = ("success", "failure", "cancelled", "skipped")
_NEEDS = ("changes", "prek", "tests", "codeql")
_ENV = {"changes": "CHANGES", "prek": "PREK", "tests": "TESTS", "codeql": "CODEQL"}
_BASH_FLAGS = ("--noprofile", "--norc", "-e", "-o", "pipefail")
_STEP = "- name: Assert every CI job passed"


def _job(workflow: str, name: str) -> str:
    # Read only this job's literal block; no YAML dependency is needed.
    text = (_WORKFLOWS / workflow).read_text(encoding="utf-8")
    match = re.search(rf"(?ms)^  {re.escape(name)}:\n(.*?)(?=^  \S|\Z)", text)
    assert match is not None, f"{workflow} has no {name} job"
    return match[1]


def _field(job: str, name: str, indent: int = 4) -> str:
    lines = job.splitlines()
    for index, line in enumerate(lines):
        match = re.fullmatch(rf" {{{indent}}}{re.escape(name)}:[ \t]*(.*)", line)
        if match is None:
            continue
        value = [match[1]]
        for following in lines[index + 1 :]:
            stripped = following.lstrip()
            if not stripped or stripped.startswith("#"):
                continue
            depth = len(following) - len(stripped)
            if depth < indent or (depth == indent and not stripped.startswith("- ")):
                break
            value.append(stripped)
        return "\n".join(value)
    raise AssertionError(f"the job is missing {name}")


def _tokens(value: str, sequence: bool = False) -> list[str]:
    lexer = shlex.shlex(value, posix=True)
    lexer.whitespace_split = True
    if sequence:
        lexer.whitespace += ",[]"
    return list(lexer)


def _expression(value: str, require_wrapper: bool = False) -> str:
    value = " ".join(_tokens(value)).strip()
    wrapped = value.startswith("${{") and value.endswith("}}")
    if require_wrapper:
        assert wrapped, "the value must evaluate an Actions expression"
    if wrapped:
        value = value[3:-2].strip()
    return value


def _assert_dependencies(job: str) -> None:
    needs = [token for token in _tokens(_field(job, "needs"), sequence=True) if token != "-"]
    assert set(needs) == set(_NEEDS)
    assert _expression(_field(job, "if")) == "!cancelled()"


def _unusable_bash(reason: str) -> NoReturn:
    # Skip only off CI: on the Linux runner a broken Bash must fail, or every
    # gate test would quietly skip and the required check would stay green.
    message = f"the workflow gate needs a working Bash ({reason})"
    if os.environ.get("CI"):
        pytest.fail(message)
    pytest.skip(message)


def _working_bash() -> str:
    executable = shutil.which("bash")
    if executable is None:
        _unusable_bash("not found")
    try:
        probe = subprocess.run(
            [executable, *_BASH_FLAGS, "-c", '[ "${CHANGES:-}" = "success" ]'],
            env={**os.environ, "CHANGES": "success"},
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        _unusable_bash(type(error).__name__)
    else:
        if probe.returncode != 0:
            _unusable_bash(f"probe exit {probe.returncode}")
    return executable


@pytest.fixture(scope="module")
def gate_job() -> str:
    return _job("ci.yml", "ci-ok")


@pytest.fixture(scope="module")
def bash() -> str:
    return _working_bash()


def test_gate_waits_for_every_job_and_runs_after_failure(gate_job: str) -> None:
    _assert_dependencies(gate_job)


@pytest.mark.parametrize("need", _NEEDS)
def test_gate_reads_each_result(gate_job: str, need: str) -> None:
    value = _field(gate_job, _ENV[need], indent=10)
    assert _expression(value, require_wrapper=True) == f"needs.{need}.result"


def test_gate_reads_the_codeql_selection(gate_job: str) -> None:
    value = _field(gate_job, "LANGUAGES", indent=10)
    assert _expression(value, require_wrapper=True) == "needs.changes.outputs.languages"


def _run_gate(
    gate_job: str, bash: str, results: dict[str, str], languages: str = '["python"]'
) -> subprocess.CompletedProcess[str]:
    # The assert step's own `run: |` block, found by its name, so a step added
    # before it can never be the script under test.
    run = re.search(
        rf"(?ms)^      {re.escape(_STEP)}\n.*?^        run: \|\n((?:          .*\n|\n)+)",
        gate_job,
    )
    assert run is not None, "ci-ok shell assertion is missing"
    script = dedent(run[1])
    assert "${{" not in script, "the gate must read its results from env, not expressions"
    env = {key: value for key, value in os.environ.items() if key not in _ENV.values()}
    env.update({_ENV[need]: result for need, result in results.items()})
    env["LANGUAGES"] = languages
    return subprocess.run(
        [bash, *_BASH_FLAGS, "-c", script],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


@pytest.mark.parametrize("languages", ["[]", '["python"]'])
@pytest.mark.parametrize(
    "combination",
    list(itertools.product(_RESULTS, repeat=len(_NEEDS))),
    ids=lambda combination: "-".join(combination),
)
def test_gate_results(gate_job: str, bash: str, combination: tuple[str, ...], languages: str) -> None:
    results = dict(zip(_NEEDS, combination, strict=True))
    completed = _run_gate(gate_job, bash, results, languages)
    details = f"exit={completed.returncode}\n{completed.stdout}{completed.stderr}"
    for need, result in results.items():
        assert f"{need}={result}" in completed.stdout, details
    # GitHub reports a called workflow whose jobs were all skipped as `skipped`:
    # `codeql` on a pull request with nothing for CodeQL to analyse.
    no_codeql = languages == "[]" and results["codeql"] == "skipped"
    if all(result == "success" or (need == "codeql" and no_codeql) for need, result in results.items()):
        assert completed.returncode == 0, details
        assert "CI gate satisfied" in completed.stdout, details
    else:
        assert completed.returncode == 1, details
        assert "CI gate failed" in completed.stdout, details


@pytest.mark.parametrize("languages", ["", " ", "null", "[ ]", '[""]'])
def test_only_an_exactly_empty_selection_excuses_a_skipped_codeql(
    gate_job: str, bash: str, languages: str
) -> None:
    results = {"changes": "success", "prek": "success", "tests": "success", "codeql": "skipped"}
    completed = _run_gate(gate_job, bash, results, languages)
    assert completed.returncode == 1, completed.stdout


def test_missing_results_fail_the_gate(gate_job: str, bash: str) -> None:
    completed = _run_gate(gate_job, bash, {})
    assert completed.returncode == 1, completed.stdout


# The gate accepts a called workflow's `success`, which a job skipped by its
# own `if:` does not spoil, and `codeql`'s `skipped` on an empty selection. So
# each skip must be exactly an empty selection: any other value runs the
# matrix, and a malformed one fails it.
@pytest.mark.parametrize(
    ("workflow", "job", "condition"),
    [
        ("tests.yml", "pytest", "inputs.batches != '[]'"),
        ("codeql.yml", "analyze", """(inputs.languages || '["python","actions"]') != '[]'"""),
    ],
)
def test_matrix_skips_only_an_empty_selection(workflow: str, job: str, condition: str) -> None:
    assert " ".join(_field(_job(workflow, job), "if").split()) == f"${{{{ {condition} }}}}"


@pytest.mark.parametrize(
    ("workflow", "job", "output"),
    [("tests", "batches", "batches"), ("codeql", "languages", "languages")],
)
def test_called_workflows_take_the_changes_selection(workflow: str, job: str, output: str) -> None:
    caller = _job("ci.yml", workflow)
    assert _expression(_field(caller, "needs")) == "changes"
    value = _field(caller, job, indent=6)
    assert _expression(value, require_wrapper=True) == f"needs.changes.outputs.{output}"


@pytest.mark.parametrize(
    ("needs", "condition"),
    [
        ("[changes, prek, tests, codeql]", "${{ !cancelled() }}"),
        ("[changes, prek, tests, codeql]  # comment", "${{ !cancelled() }}"),
        ("['changes', 'prek', 'tests', 'codeql']", "${{ !cancelled() }}"),
        ("\n      - changes\n      - prek\n      - tests\n      - codeql", "${{ !cancelled() }}"),
        ("[changes, prek, tests, codeql]", "'${{ !cancelled() }}'  # comment"),
    ],
)
def test_equivalent_dependency_declarations(needs: str, condition: str) -> None:
    _assert_dependencies(f"    needs: {needs}\n    if: {condition}\n")


@pytest.mark.parametrize(
    ("needs", "condition"),
    [
        ("[prek, tests, codeql]", "${{ !cancelled() }}"),
        ("[changes, prek, tests]", "${{ !cancelled() }}"),
        ("[changes, prek, tests, codeql]", "success()"),
        # `always()` runs the gate in a cancelled run, which then holds the
        # concurrency group and stalls the pull request's next run.
        ("[changes, prek, tests, codeql]", "always()"),
        ("[changes, prek, tests, codeql]", "${{ ! cancelled() }}"),
        ("[changes, prek, tests, codeql, other]", "${{ !cancelled() }}"),
    ],
)
def test_incorrect_dependency_declarations_are_rejected(needs: str, condition: str) -> None:
    with pytest.raises(AssertionError):
        _assert_dependencies(f"    needs: {needs}\n    if: {condition}\n")


@pytest.mark.parametrize("mode", ["missing", "launch-error", "timeout", "nonzero"])
def test_unusable_bash_is_skipped(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: None if mode == "missing" else "/probe/bash")

    def probe(*args, **kwargs):
        if mode == "launch-error":
            raise OSError("cannot launch Bash")
        if mode == "timeout":
            raise subprocess.TimeoutExpired("bash", 5)
        return subprocess.CompletedProcess(args[0], 1, "", "WSL launcher unavailable")

    monkeypatch.setattr(subprocess, "run", probe)
    with pytest.raises(pytest.skip.Exception, match="needs a working Bash"):
        _working_bash()


def test_bash_probe_skips_shell_without_gate_environment(bash: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: bash)
    run = subprocess.run

    def without_results(*args, **kwargs):
        env = kwargs.get("env", os.environ).copy()
        env.pop("CHANGES", None)
        return run(*args, **{**kwargs, "env": env})

    monkeypatch.setattr(subprocess, "run", without_results)
    with pytest.raises(pytest.skip.Exception, match="needs a working Bash"):
        _working_bash()


def test_unusable_bash_fails_on_ci(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CI", "true")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(pytest.fail.Exception, match="needs a working Bash"):
        _working_bash()


def test_gate_step_runs_with_the_tested_shell_flags(gate_job: str) -> None:
    step = gate_job.split(_STEP, 1)[1]
    assert re.search(r"(?m)^        shell: bash\s*$", step), (
        "the gate step must set `shell: bash` to match _BASH_FLAGS"
    )
