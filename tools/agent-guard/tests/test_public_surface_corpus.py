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

"""Every case of the public-surface corpus, through `agent_guard.dispatch` and the guard.

The corpus (`public-surface-corpus.json`, described in `public-surface-corpus.md`
beside it) names, per case, the command, the directory it starts in, the
inherited environment, the files the scrub may read and the answers of the git
and gh lookups that confirm an exemption. Here the guard reads `files` instead
of the disk, `_run` answers from `lookups`, and the environment is the case's.
A case without `cwd` starts in the session directory, as a harness that
tracks the shell's directory reports it.
"""

import importlib.util
import json
import os
import re
from pathlib import Path

import pytest

import agent_guard

REPO_ROOT = Path(__file__).resolve().parents[3]
CORPUS = Path(__file__).resolve().parent / "public-surface-corpus.json"
GUARD = REPO_ROOT / "plugins" / "magpie-security" / "skills" / "issue-fix" / "guards" / "public_surface.py"
#: The session directory; a relative `files` path lives there.
SESSION = "/session"
#: How a corpus lookup key names a `git` lookup run in SESSION.
SESSION_KEY = "(session directory)"
#: The variables a case's environment may set, cleared for every other case.
CASE_ENV = (
    "HOME",
    "CDPATH",
    "MAGPIE_ALLOW_EMBARGO_TERMS",
    "MAGPIE_GUARD_OFF",
    *sorted(agent_guard.REPOSITORY_SELECTING_ENV_VARS),
    "GH_CONFIG_DIR",
    "GH_ENTERPRISE_TOKEN",
    "GITHUB_ENTERPRISE_TOKEN",
    "XDG_CONFIG_HOME",
)
#: The labels of a refusal the engine makes before any guard runs.
ENGINE_LABELS = {
    "agent-guard[parse]": {"unclosed quote", "dynamic input"},
    "agent-guard[wrapper]": {"wrapped command", "dynamic input"},
    "agent-guard[expansion]": {"dynamic input"},
}
#: The guard's own error, which blocks but is never the decision a case expects.
CRASH = "could not check this command"

CASES = json.loads(CORPUS.read_text(encoding="utf-8"))


def _load_guard():
    spec = importlib.util.spec_from_file_location("public_surface_under_test", GUARD)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _labels(reason: str) -> set[str]:
    """The labels a refusal names: the backticked words of the guard's
    finding, before its explanation, or the engine's."""
    for prefix, labels in ENGINE_LABELS.items():
        if reason.startswith(prefix):
            return labels
    assert reason.startswith("agent-guard[public-surface]"), reason
    finding = reason.split("\n", 1)[0].split(" This guard stops", 1)[0]
    return set(re.findall(r"`([^`]+)`", finding))


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_corpus_case(case, monkeypatch):
    guard = _load_guard()
    files = {
        os.path.normpath(os.path.join(SESSION, path)): text for path, text in case.get("files", {}).items()
    }
    # A null file exists but cannot be read.
    monkeypatch.setattr(guard, "_read_file", files.get)
    monkeypatch.setattr(guard, "_on_disk", lambda path: "file" if path in files else "missing")
    lookups = case.get("lookups", {})

    def run(args, cwd=None, timeout=None, spawn=None):
        if args[0] == "git":
            # Every git lookup keeps a partial clone from fetching (see GIT_LOOKUP_OPTIONS).
            assert args[1 : 1 + len(agent_guard.GIT_LOOKUP_OPTIONS)] == list(
                agent_guard.GIT_LOOKUP_OPTIONS
            ), args
            args = ["git", *args[1 + len(agent_guard.GIT_LOOKUP_OPTIONS) :]]
        key = " ".join(args)
        if args[0] == "git":
            key += " @ " + (SESSION_KEY if cwd == SESSION else str(cwd))
        answer = lookups.get(key)
        return None if answer is None else answer.strip()

    monkeypatch.setattr(agent_guard, "_run", run)
    monkeypatch.setattr(agent_guard, "discover_guards", lambda: [(guard.guard, set(guard.TRIGGERS))])
    # Every directory a case names exists: the case's filesystem is its `files`.
    monkeypatch.setattr(agent_guard, "_cd_lands", lambda path: path)
    # The hook's own directory, where the guard also reads the local manifests.
    monkeypatch.setattr(agent_guard.os, "getcwd", lambda: SESSION)
    for name in CASE_ENV:
        monkeypatch.delenv(name, raising=False)
    for name, value in case.get("env", {}).items():
        monkeypatch.setenv(name, value)

    reason = agent_guard.dispatch(case["command"], cwd=case.get("cwd", SESSION))

    expect = case["expect"]
    if not expect["blocked"]:
        assert reason is None, reason
        return
    assert reason is not None
    assert CRASH not in reason, reason
    # A built-in can refuse before the contributed guard runs. Require both
    # the engine's refusal and the guard's own decision for those cases.
    if reason.startswith("agent-guard[commit-trailer]") or (
        reason.startswith("agent-guard[wrapper]") and set(expect.get("terms", [])) - _labels(reason)
    ):
        segments = agent_guard.split_segments(case["command"], cwd=case.get("cwd", SESSION))
        reason = guard.guard(agent_guard.GuardContext(segments[-1], earlier=segments[:-1]))
        assert reason is not None and CRASH not in reason, reason
        assert reason.startswith("agent-guard[public-surface]"), reason
    labels = _labels(reason)
    if "exactTerms" in expect:
        assert labels == set(expect["exactTerms"]), reason
    missing = set(expect.get("terms", [])) - labels
    assert not missing, f"{sorted(missing)} not among the matched terms of: {reason}"
