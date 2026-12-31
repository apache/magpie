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
import dataclasses
import inspect
import os
import subprocess

import pytest

from adversarial_review.prompt import (
    PROMPT_RULES,
    InputError,
    ReviewInput,
    diff_for_branch,
    files_from_diff,
    make_input,
    pinned_git_env,
    pr_input,
    render_prompt,
    tracker_warning,
    without_filters,
)

DIFF = "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"


def test_files_from_diff_keeps_order_and_dedupes():
    diff = DIFF + "diff --git a/docs/a.md b/docs/a.md\n" + DIFF
    assert files_from_diff(diff) == ("app.py", "docs/a.md")


def test_render_prompt_is_exactly_rules_plus_the_three_inputs():
    prompt = render_prompt(make_input(DIFF, "Harden the allowlist", "Deny by default."))
    assert prompt == (
        PROMPT_RULES
        + "\n\nPR title:\n<<<TITLE\nHarden the allowlist\nTITLE>>>\n\n"
        + "PR description:\n<<<BODY\nDeny by default.\nBODY>>>\n\n"
        + "Changed files:\n- app.py\n\n"
        + "Diff:\n<<<DIFF\n"
        + DIFF
        + "\nDIFF>>>\n"
    )


def test_input_builder_accepts_no_other_context():
    """This is what makes the absence of a privacy gate safe: there is no
    parameter through which tracker, mail or advisory text can be passed."""
    assert list(inspect.signature(make_input).parameters) == ["diff", "title", "body", "max_chars"]
    assert [f.name for f in dataclasses.fields(ReviewInput)] == [
        "diff",
        "files",
        "title",
        "body",
        "truncated",
    ]


def test_tracker_shaped_context_never_reaches_the_prompt(git_repo, monkeypatch):
    (git_repo / "tracker-issue.md").write_text(
        "CVE-2026-12345 reported by alice@example.org\n", encoding="utf-8"
    )
    (git_repo / ".apache-magpie-overrides").mkdir()
    (git_repo / ".apache-magpie-overrides" / "project.md").write_text(
        "| `tracker_repo` | `acme/tracker` | private |\n", encoding="utf-8"
    )
    monkeypatch.setenv("TRACKER_BODY", "CVE-2026-12345")
    prompt = render_prompt(make_input(diff_for_branch(git_repo, "main"), "Fix f", "Return 2."))
    assert "app.py" in prompt and "return 2" in prompt
    for private in ("CVE-2026-12345", "alice@example.org", "acme/tracker", "tracker-issue.md"):
        assert private not in prompt


def test_large_diff_is_truncated_with_marker():
    diff = "diff --git a/x b/x\n" + "+" * 500
    inp = make_input(diff, "", "", max_chars=100)
    assert inp.truncated
    assert inp.diff.startswith("diff --git a/x b/x\n")
    assert "diff truncated by adversarial-review" in inp.diff
    assert len(inp.diff) < 250
    assert inp.files == ("x",)


def test_diff_for_branch(git_repo):
    diff = diff_for_branch(git_repo, "main")
    assert "-    return 1" in diff and "+    return 2" in diff


def test_diff_for_branch_bad_base_is_an_input_error(git_repo):
    with pytest.raises(InputError, match="--base 'no-such-ref'"):
        diff_for_branch(git_repo, "no-such-ref")


@pytest.mark.parametrize("base", ["--output=out.txt", "-p", ""])
def test_diff_for_branch_refuses_an_option_as_the_base(git_repo, base):
    with pytest.raises(InputError, match="not an option"):
        diff_for_branch(git_repo, base)
    assert not (git_repo / "out.txt").exists()


def _with_a_clean_filter(git_repo, marker, path):
    """Track ``path`` under a filter driver whose command writes ``marker``, then change it."""

    def run(*args):
        subprocess.run(["git", "-C", str(git_repo), *args], check=True, capture_output=True)

    (git_repo / path).write_text("one\n", encoding="utf-8")
    run("add", path)
    run("commit", "-q", "-m", "add a file")
    (git_repo / ".git" / "info" / "attributes").write_text("* filter=a.b\n", encoding="utf-8")
    run("config", "filter.a.b.clean", f"touch '{marker}'; cat")
    run("config", "filter.a.b.required", "true")
    (git_repo / path).write_text("another line\n", encoding="utf-8")


def test_diff_for_branch_never_reads_the_base_as_a_file_name(git_repo, tmp_path):
    marker = tmp_path / "marker"
    _with_a_clean_filter(git_repo, marker, "no-such-ref...HEAD")
    with pytest.raises(InputError, match="--base 'no-such-ref'"):
        diff_for_branch(git_repo, "no-such-ref")
    assert not marker.exists()


def test_without_filters_runs_no_configured_filter(git_repo, tmp_path):
    marker = tmp_path / "marker"
    _with_a_clean_filter(git_repo, marker, "notes.txt")
    env = without_filters(os.environ, git_repo)
    shown = subprocess.run(
        ["git", "-C", str(git_repo), "diff"], env=env, capture_output=True, text=True, check=True
    ).stdout
    assert "+another line" in shown
    assert not marker.exists()


def test_diff_for_branch_runs_no_textconv_filter(git_repo, tmp_path):
    marker = tmp_path / "marker"
    conv = tmp_path / "conv.sh"
    conv.write_text(f'#!/bin/sh\necho ran >> "{marker}"\ncat "$1"\n', encoding="utf-8")
    conv.chmod(0o755)
    (git_repo / ".git" / "info" / "attributes").write_text("*.py diff=conv\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(git_repo), "config", "diff.conv.textconv", str(conv)], check=True)
    assert "+    return 2" in diff_for_branch(git_repo, "main")
    assert not marker.exists()


def test_diff_for_branch_shows_a_submodule_as_its_changed_pointer(git_repo, tmp_path):
    """The diff names the old and new submodule commit and starts nothing in the submodule."""
    identity = {
        f"GIT_{who}_{what}": "t@example.invalid"
        for who in ("AUTHOR", "COMMITTER")
        for what in ("NAME", "EMAIL")
    }

    def git(repo, *args):
        return subprocess.run(
            ["git", "-c", "protocol.file.allow=always", "-c", "commit.gpgsign=false", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, **identity},
        ).stdout.strip()

    library = tmp_path / "library"
    library.mkdir()
    git(library, "init", "-q", "-b", "main")
    (library / "f").write_text("a\n", encoding="utf-8")
    git(library, "add", "f")
    git(library, "commit", "-qm", "a")
    git(git_repo, "submodule", "add", "-q", str(library), "sub")
    git(git_repo, "commit", "-qm", "add sub")
    git(git_repo, "branch", "with-sub")
    sub = git_repo / "sub"
    old = git(sub, "rev-parse", "HEAD")
    (sub / "f").write_text("b\n", encoding="utf-8")
    git(sub, "commit", "-qam", "b")
    new = git(sub, "rev-parse", "HEAD")
    git(git_repo, "commit", "-qm", "bump", "sub")
    marker = tmp_path / "marker"
    external = tmp_path / "external.sh"
    external.write_text(f'#!/bin/sh\ntouch "{marker}"\n', encoding="utf-8")
    external.chmod(0o755)
    git(git_repo, "config", "diff.submodule", "diff")
    git(sub, "config", "diff.external", str(external))

    diff = diff_for_branch(git_repo, "with-sub")
    assert f"-Subproject commit {old}" in diff and f"+Subproject commit {new}" in diff
    assert not marker.exists()
    # A plain `git diff` in the pinned environment, as a reviewer may run it.
    plain = subprocess.run(
        ["git", "-C", str(git_repo), "diff", "with-sub...HEAD"],
        env=pinned_git_env(os.environ),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert f"+Subproject commit {new}" in plain
    assert not marker.exists()


def test_pinned_git_env_drops_git_variables_and_overrides_repository_config(git_repo):
    subprocess.run(["git", "-C", str(git_repo), "config", "core.sshCommand", "other"], check=True)
    env = pinned_git_env({**os.environ, "GIT_DIR": "/elsewhere", "GIT_CONFIG_COUNT": "9"})
    assert "GIT_DIR" not in env
    assert env["GIT_NO_LAZY_FETCH"] == "1"
    shown = subprocess.run(
        ["git", "-C", str(git_repo), "config", "--show-scope", "core.sshCommand"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert shown == "command\tssh\n"
    allowed = subprocess.run(
        ["git", "-C", str(git_repo), "config", "protocol.allow"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert allowed == "never\n"


def test_pr_input_uses_gh(stub_bin, tmp_path):
    bin_dir, make = stub_bin
    make(
        "gh",
        "import json, sys\n"
        f"diff = {DIFF!r}\n"
        "if sys.argv[1:3] == ['pr', 'diff']: print(diff, end='')\n"
        "elif sys.argv[1:3] == ['pr', 'view']: print(json.dumps({'title': 'T', 'body': 'B'}))\n"
        "else: sys.exit(9)\n",
    )
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    assert pr_input(tmp_path, 7, "acme/product", env) == (DIFF, "T", "B")


@pytest.mark.parametrize(
    "stderr",
    [
        "failed to run git: fatal: not a git repository (or any of the parent directories): .git",
        "none of the git remotes configured for this repository point to a known GitHub host",
    ],
)
def test_pr_input_without_repo_outside_a_checkout_names_the_fix(stub_bin, tmp_path, stderr):
    """An exported PR head has no git remotes, so gh cannot infer the repository."""
    bin_dir, make = stub_bin
    make("gh", f"import sys\nsys.stderr.write({stderr!r} + '\\n')\nsys.exit(1)\n")
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    with pytest.raises(InputError, match="pass --repo OWNER/NAME"):
        pr_input(tmp_path, 7, None, env)
    with pytest.raises(InputError) as exc:
        pr_input(tmp_path, 7, "acme/product", env)
    assert "pass --repo" not in str(exc.value)


def test_tracker_checkout_warns(git_repo):
    subprocess.run(
        ["git", "-C", str(git_repo), "remote", "add", "origin", "git@github.com:acme/tracker.git"], check=True
    )
    overrides = git_repo / ".apache-magpie-overrides"
    overrides.mkdir()
    (overrides / "project.md").write_text("| `tracker_repo` | `acme/tracker` | private |\n", encoding="utf-8")
    warning = tracker_warning(git_repo)
    assert warning is not None and "acme/tracker" in warning


def test_tracker_checkout_warns_from_the_personal_layer(git_repo):
    """An unadopted tracker clone configured only for this user still warns."""
    subprocess.run(
        ["git", "-C", str(git_repo), "remote", "add", "origin", "git@github.com:acme/tracker.git"], check=True
    )
    home = git_repo / ".git" / "apache-magpie"
    home.mkdir()
    (home / "project.md").write_text("| `tracker_repo` | `acme/tracker` | private |\n", encoding="utf-8")
    warning = tracker_warning(git_repo)
    assert warning is not None and ".git/apache-magpie/project.md" in warning


def test_other_checkout_does_not_warn(git_repo):
    subprocess.run(
        ["git", "-C", str(git_repo), "remote", "add", "origin", "https://github.com/acme/product.git"],
        check=True,
    )
    overrides = git_repo / ".apache-magpie-overrides"
    overrides.mkdir()
    (overrides / "project.md").write_text("tracker_repo: acme/tracker\n", encoding="utf-8")
    assert tracker_warning(git_repo) is None


def test_pr_view_with_null_body(stub_bin, tmp_path):
    bin_dir, make = stub_bin
    make(
        "gh",
        "import json, sys\n"
        "if sys.argv[1:3] == ['pr', 'diff']: print('', end='')\n"
        "else: print(json.dumps({'title': 'T', 'body': None}))\n",
    )
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    assert pr_input(tmp_path, 7, None, env) == ("", "T", "")
