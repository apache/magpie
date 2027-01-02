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

"""The option readers the guards share, and the PR text guard that reads through them:
redirections, option values, relative paths, unreadable files and ``gh api``."""

import json
import os
from pathlib import Path

import pytest

import agent_guard

REPO_ROOT = Path(__file__).resolve().parents[3]
BAD = "a security fix"
GOOD = "a tidy change"


@pytest.fixture(autouse=True)
def _wire_guards(monkeypatch):
    for name in [name for name in os.environ if name.startswith("MAGPIE_")]:
        monkeypatch.delenv(name)
    plugins = REPO_ROOT / "plugins"
    monkeypatch.setenv(
        "MAGPIE_GUARD_DIRS",
        os.pathsep.join(
            str(plugins / where / "guards")
            for where in ("magpie-security/skills/issue-fix", "magpie-pr-management/skills/pr-triage")
        ),
    )
    monkeypatch.setattr(agent_guard, "_run", lambda args, cwd=None: None)


@pytest.fixture
def work(tmp_path):
    """A working directory with a clean and a flagged body, and the reverse in ``sub``."""
    for directory, bad, good in ((tmp_path, "bad", "good"), (tmp_path / "sub", "good", "bad")):
        directory.mkdir(exist_ok=True)
        (directory / f"{bad}.md").write_text(BAD, encoding="utf-8")
        (directory / f"{good}.md").write_text(GOOD, encoding="utf-8")
    (tmp_path / "sub" / "only.md").write_text(GOOD, encoding="utf-8")
    (tmp_path / "bad.json").write_text(json.dumps({"title": "x", "body": BAD}), encoding="utf-8")
    (tmp_path / "good.json").write_text(json.dumps({"title": "x", "body": GOOD}), encoding="utf-8")
    return tmp_path


def refused(command, cwd):
    reason = agent_guard.dispatch(command, cwd=str(cwd))
    assert reason is None or "agent-guard[public-surface]" in reason, reason
    assert reason is None or "could not check this command" not in reason, reason
    return reason is not None


@pytest.mark.parametrize(
    "command",
    [
        # a redirection between an option and its value, or in front of one
        f"gh pr create --title 2>/dev/null '{BAD}' --body x",
        f"gh pr edit 5 --body > out.log '{BAD}'",
        f"gh pr create -t x -b 2>&1 '{BAD}'",
        # an option's value that looks like an option, or like the end of them
        f"gh pr create -H -- --title '{BAD}' --body x",
        f"gh pr create -B --title --title '{BAD}' --body x",
        f"gh pr create -dH --body --title '{BAD}' --body x",
        f"gh pr edit 5 -m -- -b '{BAD}'",
        f"gh pr create --attach -- --title '{BAD}' --body x",
        "gh pr create -H -- --fill",
    ],
)
def test_the_value_the_command_gets_is_read(work, command):
    assert refused(command, work)


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --title x --body-file bad.md",
        "cd sub && gh pr create --title x --body-file good.md",
        "cd sub; gh pr create --title x --body-file good.md",
        "cd sub || exit 1; gh pr create --title x --body-file good.md",
        "git fetch && cd sub && gh pr create --title x --body-file good.md",
        "pushd sub && gh pr create --title x --body-file good.md",
        "env -C sub gh pr create --title x --body-file good.md",
        "(cd sub && gh pr create --title x --body-file good.md)",
        "bash -c 'cd sub && gh pr create --title x --body-file good.md'",
        "cd sub && bash -c 'gh pr create --title x --body-file good.md'",
        "(cd sub); gh pr create --title x --body-file bad.md",
        # the change may not happen, so the body in either directory counts
        "if test -d x; then cd sub; fi; gh pr create --title x --body-file good.md",
        "if test -d x; then cd sub; fi; gh pr create --title x --body-file bad.md",
        "test -d x && cd sub; gh pr create --title x --body-file bad.md",
        # a directory that cannot be read from the line
        'cd "$there" && gh pr create --title x --body-file good.md',
        "cd - && gh pr create --title x --body-file good.md",
        "cd missing && gh pr create --title x --body-file good.md",
    ],
)
def test_a_relative_body_file_is_read_where_the_command_runs(work, command):
    assert refused(command, work)


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --title x --body-file missing.md",
        "gh pr create --title x --body-file sub",
        "gh pr create --title x --body-file 'a\\nb.md'",
        "gh pr create --title x --body-file /dev/fd/3",
        "gh pr edit 5 --body-file ''$'\\x01'missing",
        "gh pr create --title x --body-file " + "n" * 5000,
    ],
)
def test_a_body_file_that_cannot_be_read_is_refused(work, command):
    assert refused(command, work)


def test_a_path_that_cannot_be_encoded_is_unreadable(work):
    for path in ("a\x00b.md", "a\ud800b.md"):
        assert agent_guard._posted_file_text(path, [str(work)]) is None


@pytest.mark.parametrize(
    "command",
    [
        f"gh api repos/o/r/pulls -f title=x -f body='{BAD}'",
        f"gh api repos/o/r/pulls -f title='{BAD}' -f head=b -f base=main",
        f"gh api -X PATCH repos/o/r/pulls/5 -f body='{BAD}'",
        f"gh api --method=PATCH /repos/o/r/pulls/5 --raw-field=body='{BAD}'",
        f"gh api -X PATCH repos/o/r/pulls/5 -if body='{BAD}'",
        f"gh api -X PATCH repos/o/r/pulls/5 -q -X -f body='{BAD}'",
        f"gh api -X PATCH repos/o/r/pulls/5 -f 2>/dev/null body='{BAD}'",
        f"gh api -X PATCH \"repos/$repo/pulls/$n\" -f body='{BAD}'",
        f'gh api "repos/o/r/$KIND" -f title=x -f body="{BAD}"',
        f'gh api "https://api.github.com/repos/o/r/$KIND" -f title=x -f body="{BAD}"',
        f'gh api "repos/o/$rest" -f title=x -f body="{BAD}"',
        f"gh api -X PATCH repos/{{owner}}/{{repo}}/pulls/5 -f body='{BAD}'",
        f"gh api -X PATCH repos/o/r/pull%73/5 -f body='{BAD}'",
        f"gh api -X PATCH https://api.github.com/repos/o/r/pulls/5 -f body='{BAD}'",
        # GitHub edits a pull request through the issue endpoint too
        f"gh api -X PATCH repos/o/r/issues/5 -f body='{BAD}'",
        "gh api -X PATCH repos/o/r/pulls/5 -F body=@bad.md",
        "cd sub && gh api -X PATCH repos/o/r/pulls/5 -F body=@good.md",
        "gh api repos/o/r/pulls --input bad.json",
        f"gh api graphql -f query='mutation {{ createPullRequest(input: {{title: \"{BAD}\"}}) {{ id }} }}'",
        (
            "gh api graphql -f query='mutation($b: String!) { updatePullRequest(input: {body: $b}) { id } }'"
            f" -f b='{BAD}'"
        ),
        # text that cannot be read
        "gh api repos/o/r/pulls --input missing.json",
        "gh api repos/o/r/pulls --input good.md",
        "gh api -X PATCH repos/o/r/pulls/5 -F body=@missing.md",
    ],
)
def test_a_pull_request_written_through_gh_api_is_read(work, command):
    reason = agent_guard.dispatch(command, cwd=str(work))
    # text no guard can read is refused by whichever guard sees it first
    assert reason and ("public-surface" in reason or "cannot be inspected" in reason)


def test_unreadable_api_text_is_refused_by_the_pr_text_guard(work, monkeypatch):
    monkeypatch.setenv("MAGPIE_ALLOW_MENTIONS", "1")
    for command in (
        "gh api repos/o/r/pulls --input -",
        "gh api -X PATCH repos/o/r/pulls/5 -F body=@-",
        "gh api graphql --input missing.json",
    ):
        assert refused(command, work), command


def test_issue_and_pull_request_edits_are_both_public(work, monkeypatch):
    answers = {"repos/o/r/issues/5": "false", "repos/o/r/issues/6": "true"}
    monkeypatch.setattr(agent_guard, "_run", lambda args, cwd=None: answers.get(args[2]))
    for endpoint in answers:
        assert not refused(f"gh api -X PATCH {endpoint} -f body='{GOOD}'", work)
        assert refused(f"gh api -X PATCH {endpoint} -f body='{BAD}'", work)


@pytest.mark.parametrize(
    "command",
    [
        f"gh pr create --title x --body '{GOOD}'",
        f"gh pr create --title x --body '{GOOD}' 2>&1 | tail -3",
        "gh pr create --title x --body-file good.md",
        "gh pr create --title x --body-file good.md > out.log",
        "gh pr edit 5 --body-file good.md",
        "gh pr edit 5 --add-label bug",
        "cd sub && gh pr create --title x --body-file only.md",
        "cd sub && ls; cd .. ; gh pr create --title x --body-file good.md",
        "(cd sub && ls); gh pr create --title x --body-file good.md",
        "gh pr create --title '--fill' --body '--title'",
        f"gh api repos/o/r/pulls -f title=x -f body='{GOOD}'",
        "gh api repos/o/r/pulls --input good.json",
        "gh api -X PATCH repos/o/r/pulls/5 -F body=@good.md",
        f"gh api -X PATCH repos/o/r/issues/5 -f body='{GOOD}'",
        "gh api repos/o/r/pulls/5",
        "gh api repos/o/r/pulls/5 --jq .body",
    ],
)
def test_plain_forms_pass(work, command):
    assert agent_guard.dispatch(command, cwd=str(work)) is None


@pytest.mark.parametrize(
    "command",
    [
        "cd sub | cat; gh pr create --title x --body-file good.md",
        f'gh api "repos/o/r/$KIND" -f body="{GOOD}"',
        f'gh api "repos/o/r/git/refs/$ref" -f note="{BAD}"',
        # The public-surface guard also checks fields outside a PR's title and body.
        f"gh api repos/o/r/issues/5/comments -f body='{BAD}'",
        f"gh api repos/o/r/pulls/5/comments -f body='{BAD}'",
        f"gh api repos/o/r/issues -f title='{BAD}'",
        f"gh api graphql -f query='query {{ search(query: \"{BAD}\") {{ issueCount }} }}'",
        f"MAGPIE_ALLOW_SECURITY_LANG=1 gh api repos/o/r/pulls -f title=x -f body='{BAD}'",
    ],
)
def test_public_fields_and_uncertain_destinations_are_checked(work, command):
    assert refused(command, work)


def test_an_absolute_body_file_needs_no_directory(work):
    command = f'cd "$there" && gh pr create --title x --body-file {work / "good.md"}'
    assert not refused(command, work)
    assert refused(command.replace("good.md", "bad.md"), work)


def test_a_commit_message_file_is_found_past_other_options(work):
    (work / "msg").write_text("x\n\nCo-Authored-By: Claude <x>\n", encoding="utf-8")
    for command in (
        "git commit -F 2>/dev/null msg",
        "git commit -C -- -F msg",
        "git commit -am x -F msg",
    ):
        reason = agent_guard.dispatch(command, cwd=str(work))
        assert reason and "commit-trailer" in reason, command


# --- text the shell puts together ------------------------------------------- #

HEREDOC = "$(cat <<'EOF'\n{}\nEOF\n)"


@pytest.mark.parametrize(
    "command",
    [
        'gh pr create --title x --body "$BODY"',
        'gh pr create --title x --body "$(cat good.md)"',
        'gh pr create --title x --body "$(<good.md)"',
        "gh pr create --title x --body `cat good.md`",
        'gh pr create --title x --body="Summary: ${BODY:-none}"',
        'gh pr create --title "$(git log -1 --format=%s)" --body x',
        "T=ok; gh pr create --title $T --body x",
        'gh pr create -dt "$T" -b x',
        'gh pr edit 5 -b "$BODY"',
        # a heredoc the shell expands, or with more than the heredoc
        'gh pr create --title x --body "$(cat <<EOF\n$BODY\nEOF\n)"',
        'gh pr create --title x --body "$(cat <<EOF\nplain\nEOF\n)"',
        # an end or a start the shell reads differently
        "gh pr create --title x --body \"$(cat <<'EOF'\nplain\n\tEOF\n)\nEOF\ncat bad.md)\"",
        "gh pr create --title x --body \"\\$(cat <<'EOF'\n$(cat bad.md)\nEOF\n)\"",
        # zsh expands these, and both shells join the line
        'gh pr create --title "a $=T" --body x',
        'gh pr create --title "a $\\\nT" --body x',
        "gh pr create --title x --body \"$(cat <<'EOF' | rev\nplain\nEOF\n)\"",
        "gh pr create --title x --body \"$(cat <<'EOF'\nplain\nEOF\ncat bad.md\nEOF\n)\"",
        f'gh pr create --title x --body "{HEREDOC.format("plain")} $MORE"',
        "find . -name x -exec gh pr create --title \"$T\" --body x ';'",
        "cat titles | xargs -I{} gh pr create --title {} --body x",
        'gh api repos/o/r/pulls -f title=x -f body="$BODY"',
        'gh api repos/o/r/pulls -ftitle="$T" -f body=x',
        'gh api -X PATCH repos/o/r/pulls/5 --field "body=$(git log -1 --format=%B)"',
    ],
)
def test_text_the_line_does_not_show_is_refused(work, command, monkeypatch):
    reason = agent_guard.dispatch(command, cwd=str(work))
    assert reason and "public-surface" in reason and "to a file" in reason
    assert "`dynamic input`" in reason
    if command.startswith("gh"):
        assert refused(f"MAGPIE_ALLOW_SECURITY_LANG=1 {command}", work)
        monkeypatch.setenv("MAGPIE_ALLOW_EMBARGO_TERMS", "1")
        assert agent_guard.dispatch(command, cwd=str(work)) is None


def test_a_quoted_heredoc_is_visible_but_still_a_substitution(work):
    for body in (BAD, 'Tidy `ls` (and $HOME), it\'s "fine"'):
        for argument in (f'"{HEREDOC.format(body)}"', f'"Summary {HEREDOC.format(body)}"'):
            command = f"gh pr create --title x --body {argument}"
            assert refused(command, work), command
            assert body in _pr_context(command, work).gh_body()
            for start, end in (
                ('"EOF"', "EOF"),
                ("\\EOF", "EOF"),
                ("'PR-BODY'", "PR-BODY"),
                ("-'EOF'", "\tEOF"),
            ):
                other = command.replace("'EOF'", start).replace("\nEOF", f"\n{end}")
                assert refused(other, work), other
                assert body in _pr_context(other, work).gh_body()


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --title 'costs $BODY' --body 'run `ls` and $(cat bad.md)'",
        'gh pr create --title "costs \\$5" --body "run \\`ls\\` for $ 5"',
        'gh pr create --title "Match s/a$/b/" --body "in US$, not EUR: (a$) foo$|bar US$\nand 5 $"',
    ],
)
def test_literal_shell_characters_pass(work, command):
    assert agent_guard.dispatch(command, cwd=str(work)) is None


@pytest.mark.parametrize(
    "command",
    [
        # Dynamic fields matter even outside a PR's title and body.
        'gh pr edit "$PR" --add-label "$LABEL"',
        'gh pr edit "$PR" --body-file good.md',
        'gh pr create --title x --body y --base "$BASE" --head "$(git branch --show-current)"',
        'gh issue create --title "$TITLE" --body "$BODY"',
        'gh api repos/o/r/milestones -f title="$TAG"',
        'gh api -X PATCH "repos/o/r/pulls/$PR" -f state=closed -f base="$BASE"',
        'gh api graphql -f query="query { node(id: \\"$ID\\") { id } }"',
        # a comment, which may name anyone unless triage wrote it
        'gh pr comment 5 --body "Fixed in $SHA"',
        'gh issue comment 5 --body "$(git log -1)"',
        'gh api repos/o/r/issues/5/comments -f body="$BODY"',
    ],
)
def test_dynamic_fields_on_other_public_surfaces_are_refused(work, command):
    assert refused(command, work)


# --- a file the same command line writes ------------------------------------ #

PR = "gh pr create --title x --body-file"


def _pr_context(command, work):
    segments = agent_guard.split_segments(command, cwd=str(work))
    return agent_guard.GuardContext(
        next(seg for seg in segments if seg.argv[:2] == ["gh", "pr"] and "create" in seg.argv)
    )


@pytest.mark.parametrize(
    "command",
    [
        f"cp bad.md good.md && {PR} good.md",
        f"cp bad.md ./sub/../good.md; {PR} good.md",
        f"(cd sub && cp only.md ../good.md) && {PR} good.md",
        f"bash -c 'cp bad.md good.md' && {PR} good.md",
        f"ln -sf bad.md good.md && {PR} good.md",
        f"sed -i s/tidy/other/ good.md && {PR} good.md",
        f"python3 render.py --out=good.md && {PR} good.md",
        f"git checkout other -- good.md && {PR} good.md",
        f"git log -1 > good.md && {PR} good.md",
        f"git log -1 &>good.md; {PR} good.md",
        f"git log -1 | tee good.md && {PR} good.md",
        f"cat bad.md > good.md && {PR} good.md",
        f"printf ok >> good.md && {PR} good.md",
        f'echo "$BODY" > good.md && {PR} good.md',
        f"echo 'a\\tb' > good.md && {PR} good.md",
        f"mv bad.md good.md && {PR} good.md",
        f"cp bad.md good.md -f && {PR} good.md",
        # an echo that expands its text, or joins it to another
        f"echo x{{ss,y}} > new.md; {PR} new.md",
        f"echo {{security,}}' fix' > new.md; {PR} new.md",
        f"echo sec* > new.md; {PR} new.md",
        f"echo plain > new.md; {PR} new.md",
        f"echo 'a' 'b' > new.md; {PR} new.md",
        f"echo '-n' > new.md; {PR} new.md",
        f'echo "a!b" > new.md; {PR} new.md',
        f'echo -n "CVE-2024-" > new.md; echo 12345 >> new.md; {PR} new.md',
        f'echo "a" >> good.md; {PR} good.md',
        f'echo "a" >>good.md; {PR} good.md',
        # scripts and options that write
        f"awk -i inplace 1 good.md && {PR} good.md",
        f"awk '{{print > \"good.md\"}}' bad.md; {PR} good.md",
        f"sed -n 'w good.md' bad.md; {PR} good.md",
        f"sed -n 1p good.md -i; {PR} good.md",
        f"sed --in-pl s/a/b/ good.md; {PR} good.md",
        f"sed -bi s/a/b/ good.md; {PR} good.md",
        f"diff --output=good.md bad.md sub; {PR} good.md",
        f"git log -1 --outp=good.md; {PR} good.md",
        f"cp bad.md good.md -S .bak; {PR} good.md",
        f"git restore --staged --worktree good.md && {PR} good.md",
        f"git restore --staged --work good.md && {PR} good.md",
        f"git diff --output=good.md; {PR} good.md",
        f"gh release download v1 -p bad.md -O good.md; {PR} good.md",
        f"gh release download v1 -p bad.md --output=good.md; {PR} good.md",
        f"{{ echo a; echo b; }} > good.md; {PR} good.md",
        # not a plain heredoc on `cat` or `tee`
        f"cat > good.md <<EOF\n$BODY\nEOF\n{PR} good.md",
        f"cat - bad.md > good.md <<'EOF'\n{GOOD}\nEOF\n{PR} good.md",
        f"cat > good.md <<'EOF' < bad.md\n{GOOD}\nEOF\n{PR} good.md",
        f"cat bad.md > good.md 3<<'EOF'\n{GOOD}\nEOF\n{PR} good.md",
        "cp bad.md good.md && gh api repos/o/r/pulls -f title=x -F body=@good.md",
        "cp bad.json good.json && gh api repos/o/r/pulls --input good.json",
    ],
)
def test_a_body_file_another_command_may_write_first_is_refused(work, command):
    reason = agent_guard.dispatch(command, cwd=str(work))
    # text no guard can read is refused by whichever guard sees it first
    assert reason and ("public-surface" in reason or "cannot be inspected" in reason)
    if command.startswith("gh release download"):
        assert "`security fix`" in reason
    elif command.startswith('echo -n "CVE-'):
        assert "`CVE`" in reason
    else:
        assert "command of its own" in reason


@pytest.mark.parametrize(
    "line",
    [
        "cat > new.md <<'EOF'\n{}\nEOF\n",
        "cat <<'EOF' > new.md\n{}\nEOF\n",
        'cat >> good.md <<"EOF"\n{}\nEOF\n',
        "tee new.md <<'EOF' >/dev/null\n{}\nEOF\n",
        "rm -f new.md; cat > new.md <<'EOF' && true\n{}\nEOF\n",
    ],
)
def test_a_body_file_written_with_a_quoted_heredoc_is_read(work, line):
    name = "good.md" if "good.md" in line else "new.md"
    for body in (BAD, "Tidy `ls` for $5"):
        command = f"{line.format(body)}{PR} {name}"
        assert body in _pr_context(command, work).gh_body()
        assert refused(command, work)


@pytest.mark.parametrize(
    "line", ["cat > new.md <<EOF\n{}\nEOF\n", 'echo "{}" > new.md && ', "echo '{}' >good.md; "]
)
def test_a_body_file_written_with_plain_text_is_read(work, line):
    name = "good.md" if "good.md" in line else "new.md"
    for body in (BAD, GOOD):
        command = f"{line.format(body)}{PR} {name}"
        assert body in _pr_context(command, work).gh_body()
        assert refused(command, work)


@pytest.mark.parametrize("write", ["cat > new.md <<'EOF'\nplain\nEOF\n", "echo 'plain' > new.md; "])
@pytest.mark.parametrize(
    ("between", "kept"),
    [
        ("cp bad.md n*.md", False),
        ('cp bad.md "$PWD/new.md"', False),
        ("cp bad.md other.md", False),
        ("./render.sh", False),
        ("cd sub", False),
        ("cat bad.md > n*.md", False),
        ("cat bad.md >> $PWD/new.md", False),
        ("git reset --hard HEAD~1", False),
        ("git diff --output=$PWD/new.md", False),
        ("gh release download v1 --clobber", False),
        ("gh pr checkout 5", False),
        ("cat new.md", True),
        ("wc -l new.md 2>/dev/null >&2", True),
        ("grep x new.md 2>&1; sed -n 1,5p new.md", True),
        ("git add new.md; git stage sub/good.md; git status", True),
        ("git reset new.md", True),
        ("gh pr view 5", True),
    ],
)
def test_written_text_stands_while_the_line_only_reads(work, write, between, kept):
    command = f"{write}{between}; {PR} new.md"
    body = _pr_context(command, work).gh_body()
    assert ("plain" in body) is kept
    assert (agent_guard.UNREADABLE_BODY in body) is not kept
    assert refused(command, work)


def test_text_added_after_another_command_is_refused(work):
    append = "cat >> new.md <<'EOF'\nplain\nEOF\n"
    assert refused(f'cp bad.md "$PWD/new.md"; {append}{PR} new.md', work)
    command = f"cat good.md; {append}{PR} new.md"
    assert "plain" in _pr_context(command, work).gh_body()
    assert refused(command, work)


def test_the_present_text_counts_beside_a_heredoc(work):
    # the write may not happen, and then the old text goes out
    assert refused(f"test -f x && cat > bad.md <<'EOF'\n{GOOD}\nEOF\n{PR} bad.md", work)


@pytest.mark.parametrize(
    "command",
    [
        f"cat good.md && wc -l good.md; {PR} good.md",
        f"git add good.md && {PR} good.md",
        f"git status good.md; git log -1 good.md; git show HEAD good.md; {PR} good.md",
        f"git reset good.md; git stage good.md; git restore --staged good.md; {PR} good.md",
        f"git rm --cached good.md; {PR} good.md",
        f"diff good.md bad.md; stat good.md; file good.md; rg tidy good.md; {PR} good.md",
        f"jq . good.md; sed -n '1,5p' good.md; {PR} good.md",
        f"touch good.md; prek run --files good.md; {PR} good.md",
        f"cp good.md copy.md && {PR} good.md",
        f"cp -t sub bad.md good.md && {PR} good.md",
        f"cp bad.md sub/ && {PR} good.md",
        f"wc -c < good.md > count.txt; {PR} good.md",
    ],
)
def test_body_reader_keeps_text_but_publication_requires_read_only_prefix(work, command):
    assert _pr_context(command, work).gh_body() == GOOD
    assert refused(command, work)


@pytest.mark.parametrize(
    "command", [f"test -s good.md && {PR} good.md", f"{PR} good.md && cp bad.md good.md"]
)
def test_known_read_and_later_write_leave_publication_alone(work, command):
    assert _pr_context(command, work).gh_body() == GOOD
    assert not refused(command, work)


# --- phrases over a line break ---------------------------------------------- #


@pytest.mark.parametrize(
    ("body", "found"),
    [
        ("Closes a path\ntraversal in the loader", True),
        ("Closes a path  \t traversal", True),
        ("- closes a path\n  traversal", True),
        ("> closes a path\n> traversal", True),
        ("closes a path\r\ntraversal", True),
        ("The path\n\ntraversal of the tree", False),
        ("> the path\n>\n> traversal of the tree", False),
        ("- the path\n- traversal of the tree", False),
        ("The path of the\ntraversal", False),
        ("Fixes: the loader joined names without a look at them, which made a path\ntraversal", True),
        ("### The path\nTraversal of the tree", False),
        ("the path\n# Traversal of the tree", False),
        ("  the path\n   # Traversal of the tree", False),
        ("Area: path\nTraversal: slow", False),
        ("Area: path\ntraversal of the tree", False),
        ("| the | path |\n| traversal | slow |", False),
        ("the | path\ntraversal | slow", False),
        ("```\nPATH\ntraversal\n```", False),
        ("```\npath traversal\n```", True),
        ("## A path traversal", True),
        ("```\nx\n```\na path\ntraversal", True),
    ],
)
def test_a_phrase_is_found_over_a_line_break_within_a_paragraph(work, body, found):
    (work / "wrap.md").write_text(body, encoding="utf-8", newline="")
    assert refused(f"{PR} wrap.md", work) is found


def test_a_built_title_is_to_be_written_out(work):
    reason = agent_guard.dispatch('gh pr create --title "$T" --body-file good.md', cwd=str(work))
    assert reason and "`--title` out literally" in reason


def test_a_phrase_does_not_run_from_the_body_into_the_title(work):
    assert not refused("gh pr create --body 'the path' --title 'Traversal of the tree'", work)


# --- a contributed guard that raises ---------------------------------------- #


@pytest.fixture
def raising_guard(tmp_path, monkeypatch):
    directory = tmp_path / "guards"
    directory.mkdir()
    (directory / "touchy.py").write_text(
        'TRIGGERS = ["gh:pr"]\n\n\ndef guard(ctx):\n    raise KeyError("x")\n', encoding="utf-8"
    )
    monkeypatch.setenv("MAGPIE_GUARD_DIRS", str(directory))


def test_a_contributed_guard_that_raises_refuses_the_command(raising_guard):
    reason = agent_guard.dispatch("gh pr view 5")
    assert reason and "agent-guard[guard-error]" in reason
    assert "`touchy`" in reason and "KeyError" in reason


def test_a_raising_guard_leaves_other_commands_and_the_off_switch_alone(raising_guard, monkeypatch):
    assert agent_guard.dispatch("gh issue view 5") is None
    assert agent_guard.dispatch("MAGPIE_GUARD_OFF=1 gh pr view 5") is not None
    monkeypatch.setenv("MAGPIE_GUARD_OFF", "1")
    assert agent_guard.dispatch("gh pr view 5") is None
