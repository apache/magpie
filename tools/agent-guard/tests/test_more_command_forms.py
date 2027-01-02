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
"""More forms of a command line in which the guards find ``git`` and ``gh``:
text a shell reads, launchers and runners, git's own settings, and aliases."""

import os
import subprocess
from pathlib import Path

import pytest

import agent_guard as g

ARGS = "commit --trailer=Co-Authored-By:Someone -m x"
G = f"git {ARGS}"


@pytest.fixture(autouse=True)
def _engine_only(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith("MAGPIE_") or name == "CDPATH":
            monkeypatch.delenv(name)
    monkeypatch.setattr(g, "discover_guards", lambda: [])


@pytest.mark.parametrize(
    "line",
    [
        # text a shell reads
        f"echo '{G}' > >(bash)",
        f"tee >(sh) <<< '{G}'",
        f"echo '{G}' > >(cat | bash)",
        f"bash /dev/fd/3 3<<< '{G}'",
        f"bash /dev//stdin <<< '{G}'",
        f"bash /proc/self/fd/4 4<<< '{G}'",
        f"{{ bash; }} <<< '{G}'",
        f"{{ bash; }} <<<'{G}'",
        f"(bash) <<< '{G}'",
        f"while true; do bash; done <<< '{G}'",
        f"exec <<< '{G}'; bash",
        f"{{ bash; }} < <(echo '{G}')",
        '{ bash; } <<< "$x"',
        f"bash -c bash <<< '{G}'",
        f"echo '{G}' | bash -c bash",
        f"echo '{G}' | uv run bash",
        f"source -- <(echo '{G}')",
        f". -- /dev/stdin <<< '{G}'",
        f"source -p /tmp <(echo '{G}')",
        f"source =(echo '{G}')",
        f"bash =(echo '{G}')",
        f"bash --rcfile <(echo '{G}') -i -c true",
        f"bash --init-file=<(echo '{G}') -i -c true",
        f"BASH_ENV=<(echo '{G}') bash -c true",
        f"export BASH_ENV=<(echo '{G}'); bash -c true",
        f"bash -c '. \"$0\"' <(echo '{G}')",
        f"printf 'g%s {ARGS}' it | bash",
        f"printf 'g\\151t {ARGS}' | bash",
        f"printf 'g\\x69t {ARGS}' | bash",
        f"printf '%b' 'g\\151t {ARGS}' | bash",
        f"echo -e 'g\\x69t {ARGS}' | bash",
        f"printf 'g%5s {ARGS}' it | bash",
        f"printf \"echo \\'a\\'; g\\151t {ARGS}\" | bash",
        f"printf \"g\\'\\'it {ARGS}\" | bash",
        f"echo -e \"echo \\'a\\'; g\\x69t {ARGS}\" | bash",
        f"printf '%b' \"echo \\'a\\'; g\\x69t {ARGS}\" | bash",
        f"source <(echo -e \"echo \\'a\\'; g\\x69t {ARGS}\")",
        # text the guards cannot tell
        f'printf "g%\'s {ARGS}" it | bash',
        f'bash <(printf "g%\'s {ARGS}" it)',
        f"printf 'g%1$s {ARGS}' it | zsh",
        f"zsh <(printf 'g%1$s {ARGS}' it)",
        f"bash <(printf 'g%5s {ARGS}' it)",
        f"bash < <(printf 'g%5s {ARGS}' it)",
        f"source <(printf 'g%5s {ARGS}' it)",
        f". <(printf 'g%5s {ARGS}' it)",
        f"zsh =(printf 'g%5s {ARGS}' it)",
        f"bash <(printf 'g%5s {ARGS}' it | cat)",
        f"bash <( (printf 'g%5s {ARGS}' it) )",
        f"bash <( (printf 'g%5s {ARGS}' it); echo hi)",
        f"bash <( {{ printf 'g%5s {ARGS}' it; }} )",
        f"( bash <(printf 'g%5s {ARGS}' it) )",
        f"true && bash <(printf 'g%5s {ARGS}' it)",
        f"env bash <(printf 'g%5s {ARGS}' it)",
        f"bash --rcfile <(printf 'g%5s {ARGS}' it) -i",
        f"bash -c \"bash <(printf 'g%5s {ARGS}' it)\"",
        'bash <(echo "$x")',
        f"fish -C '{G}' -c true",
        f"fish --init-command='{G}' -c true",
        f"fish -c 'not {G}'",
        f"fish -c 'true; and {G}'",
        f"script -q -c true -c '{G}' /dev/null",
        f"script -q --comm '{G}' /dev/null",
        f"su -c true --comm='{G}'",
        # tests
        f"if [[ -n x ]] then {G}; fi",
        f"while [[ -n x ]] do {G}; done",
        f"if [[ -n a && -n b ]] {G}",
        f"if [[ -n a || -n b ]] then {G}; fi",
        f"if [[ -n a && -n b ]] {{ {G} }}",
        f"[[ -n a && {G}",
        # launchers and runners
        f"mise exec node@22 -- {G}",
        f"mise x node@22 -- {G}",
        f"mise exec -c '{G}'",
        f"hatch run test:{G}",
        f"uv --project run run {G}",
        f"echo {G} | xargs caffeinate",
        f"echo {G} | xargs setpriv",
        f"echo {G} | xargs uv run",
        f"echo {G} | xargs pnpm",
        f"echo {G} | xargs uv run env",
        f"taskset -c 0 {G}",
        f"taskset -c 0 /usr/bin/gi[t] {ARGS}",
        f"taskset -c 0 $CMD {ARGS}",
        f"taskset -z 0 /usr/bin/gi[t] {ARGS}",
        f"taskset -c 0 sh -c 'G=gi; ${{G}}t {ARGS}'",
        f"strace sh -c 'G=gi; ${{G}}t {ARGS}'",
        f"chrt --idle 0 {G}",
        f"uv run strace {G}",
        f"uv run find . -maxdepth 0 -exec {G} ;",
        f"uv run watch -n9 '{G}'",
        f"poetry run arch -arm64 {G}",
        f"pnpm {G}",
        f"pnpm -r {G}",
        f"pnpm --filter foo {G}",
        f"bun --cwd dir {G}",
        f"yarn --cwd=dir {G}",
        f"bun run {G}",
        f"bun exec '{G}'",
        f"xcrun {G}",
        f"xcrun --sdk macosx {G}",
        f"xcrun {G} -f",
        f"xcrun --sdk --find {G}",
        f"xcrun -f --run {G}",
        f"ssh-agent {G}",
        f"jobs -x {G}",
        f"prlimit --nofile=9 {G}",
        f"systemd-inhibit {G}",
        f"gdb -ex run --args {G}",
        f"op run --env-file x -- {G}",
        f"nix develop -c {G}",
        f"nix shell nixpkgs#x --command {G}",
        f"pixi run {G}",
        # what git runs
        f"git bisect 2>/dev/null run {G}",
        f"git 2>/dev/null bisect run {G}",
        f"git -c core.editor='{G}; true' commit --allow-empty",
        f"git -c core.sshCommand='{G}' fetch",
        f"git -c credential.helper='!{G}' fetch",
        f"GIT_EDITOR='{G}; true' git commit --allow-empty",
        f"export GIT_SSH_COMMAND='{G}'; git fetch",
        "E='x' git --config-env=core.editor=F commit",
        f"git filter-branch -f --msg-filter '{G} >&2; cat' HEAD~1..HEAD",
        f"git difftool -yx '{G}'",
        f"git difftool --extcmd='{G}'",
        f"git fetch --upload-pack='{G}' ../x",
        f"git grep -O'{G}' x",
        # names given on the line
        f"hash -p/usr/bin/git g; g {ARGS}",
        f"hash -p /usr/bin/git -- g; g {ARGS}",
        f"hash -rp /usr/bin/git a g; g {ARGS}",
        f"alias -g ZZ='; {G}'; eval 'echo ZZ'",
        f"alias -g ZZ='; {G}'; echo ZZ",
        f"alias -g ZZ='{ARGS}'; eval 'git ZZ'",
        f"alias -g ZZ='{ARGS}'\ngit ZZ",
        "alias -g ZZ='--no-verify'\ngit commit ZZ",
        f"galiases[ZZ]='{ARGS}'; eval 'git ZZ'",
        # text the line itself gives a shell
        f"BASH_ENV=<(echo '{G}') bash -c true",
        f"export BASH_ENV=<(echo '{G}'); bash -c true",
        f"printf 'g%s {ARGS}' it | bash",
        f"alias n='nohup ' g=git; n g {ARGS}",
        "alias -s txt='git push'; ./a.txt",
        f"git -c alias.whatchanged='{ARGS}' whatchanged",
        # lines that do not parse
        "lefthook >! f install --force",
        "echo it's; lefthook install --force",
    ],
)
def test_the_command_is_found_or_refused(line: str, tmp_path: Path) -> None:
    assert "agent-guard[" in (g.dispatch(line, str(tmp_path)) or ""), line


@pytest.mark.parametrize(
    "line",
    [
        "make > >(tee log)",
        "make > >(tee log) 2> >(tee err >&2)",
        "echo done > >(bash -c 'cat > f')",
        "bash script.sh <<< 'git push'",
        "{ bash script.sh; } <<< 'git push'",
        "{ bash < s.sh; } <<< 'git push'",
        'while read -r x; do echo "$x"; done <<< "$list"',
        'while read -r x; do bash s.sh "$x"; done < <(git log --oneline)',
        "cat <<< 'git push'; bash s.sh",
        'bash -c \'diff "$0" "$1"\' <(git show a) <(git show b)',
        "source <(kubectl completion zsh)",
        "diff <(printf '%5s' a) <(printf '%5s' b)",
        "cat <(printf '%5s' a) | sort",
        "printf '100%%\\n' | bash",
        'printf "%\'d\\n" 1000; make',
        "bash script.sh <(printf '%5s' a)",
        "x=$(printf '%5s' a); bash <(echo hi)",
        'while read -r l; do printf "%5s" "$l"; done < <(ls)',
        "source ./env.sh",
        ". ./env.sh; make",
        "diff =(sort a) =(sort b)",
        "printf '%s\\n' a b | xargs -I{} sh -c 'echo {}'",
        "printf '%s\\0' a b | xargs -0 sh -c 'wc'",
        "echo 'make test' | bash",
        "printf 'make\\n' | bash",
        "fish -C 'set x 1' -c 'echo $x'",
        "script -q -c 'make' /dev/null",
        "if [[ -n $x && -n $y ]]; then git status; fi",
        "if [[ -n $x || -z $y ]]; then make; fi",
        "[[ -n a ]] && git status",
        "[[ $a == b ]] || echo no",
        "mise exec node@22 -- npm test",
        "mise exec -- git status",
        "uv run pytest tests/git",
        "uv run --with ruff ruff check",
        "uv run python -c 'print(1)'",
        "uv run bash s.sh",
        "hatch run test:pytest",
        "ls | xargs uv run ruff check",
        "ls | xargs npx prettier",
        "ls | xargs pnpm exec eslint",
        "ls | xargs caffeinate wc",
        "taskset -c 0 make",
        "strace -f make",
        "pnpm add git-up",
        "pnpm install",
        "pnpm -r add left-pad",
        "pnpm --filter foo run build",
        "bun --cwd dir test",
        "bun run build",
        "yarn build",
        "xcrun --find git",
        "xcrun --sdk macosx -f git",
        "xcrun simctl list",
        "jobs -l",
        "nix develop",
        "op item get git",
        "git bisect run make",
        "git -c core.editor=true rebase --continue",
        "git -c core.pager=cat log",
        "git -c credential.helper='!gh auth git-credential' fetch",
        "git -c user.name=git status",
        "GIT_EDITOR=true git rebase --continue",
        'EDITOR="$EDITOR" git status',
        'GIT_EDITOR="${EDITOR:-vi}" git status',
        'GIT_SSH_COMMAND="ssh -i $KEY" git fetch',
        "export PAGER=cat; git log",
        "git log --diff-filter=A",
        "git grep -n x",
        "git whatchanged",
        "hash -r; git status",
        "hash -p /usr/bin/python3 py; py x",
        "alias g=git; echo x",
        "alias n='nohup '; n make",
        "alias -g L='| less'; make L",
        "alias -g L='| less'\ngit log L",
        "alias -g H=HEAD; echo H; git status",
        "BASH_ENV=<(echo true) bash -c true",
        "printf 'echo %s' hi | bash",
        "chdir sub; git status",
        'export PATH="$HOME/bin:$PATH"; git status',
        "gh run list",
        "gh repo view",
        "gh auth status",
        "echo x >! f",
        'echo "it\'s"; make',
    ],
)
def test_ordinary_lines_pass(line: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    real = g._run
    # the aliases of whoever runs the tests are not the subject
    monkeypatch.setattr(
        g, "_run", lambda args, cwd=None, **kw: "" if args[0] == "gh" else real(args, cwd=cwd, **kw)
    )
    assert g.dispatch(line, str(tmp_path)) is None, line


BUILT = f"g$()it {ARGS}"


@pytest.mark.parametrize("unreadable", ["echo hi >! f", "echo $'\\c'", "echo $((1+'2'))"])
@pytest.mark.parametrize(
    "heredoc",
    [
        "cat <<'E'\nx\nE",
        "cat <<-E\n\tx\n\tE",
        "cat <<'E' <<'F'\nx\nE\ny\nF",
        "cat <<'E' | sort\nx\nE",
        "cat <<'E' > n.txt\nit's fine\nE",
    ],
)
def test_a_heredoc_does_not_hide_the_lines_after_it(heredoc: str, unreadable: str, tmp_path: Path) -> None:
    """A line with a part the lexer does not read is read again without its
    heredocs; the commands after one stay commands."""
    assert g.dispatch(f"{heredoc}\n{unreadable}\n{BUILT}", str(tmp_path)) is not None
    assert g.dispatch(f"{heredoc}\n{unreadable}\n{G}", str(tmp_path)) is not None
    assert g.dispatch(f"{heredoc}\necho hi >! f\necho done", str(tmp_path)) is None


@pytest.mark.parametrize("body", ["$(case x in x) :;; esac)", "${x#'!'}"])
@pytest.mark.parametrize(
    "line",
    [
        "<<E {G}\n{body}\nE",
        "0<<E {G}\n{body}\nE",
        "3<<-E 4<<F {G}\n{body}\n\tE\n{body}\nF",
        "{{fd}}<<E {G}\n{body}\nE",
        ">log 2<<E>f {G}\n{body}\nE",
        "true;0<<E {G}\n{body}\nE",
        "true&&0<<E {G}\n{body}\nE",
        "true|0<<E {G}\n{body}\nE",
        "(0<<E {G}\n{body}\nE\n)",
        "cat <(0<<E {G}\n{body}\nE\n)",
        "echo `0<<E {G}\n{body}\nE\n`",
        "X=1 0<<E {G}\n{body}\nE",
        "git 0<<E {ARGS}\n{body}\nE",
    ],
)
def test_a_heredoc_descriptor_is_not_read_as_the_command(line: str, body: str, tmp_path: Path) -> None:
    """A body the lexer does not read: the line is read again without its
    heredocs, and a descriptor goes with its operator."""
    text = line.format(G=G, ARGS=ARGS, body=body)
    assert g.dispatch(text, str(tmp_path)) is not None, text


@pytest.mark.parametrize(
    ("line", "rest"),
    [
        ("3<<E cat", "  cat"),
        ("cat 3<<E 4<<F", "cat    "),
        ("cat<<E", "cat "),
        # not descriptors: part of a longer word, quoted, or a target
        ("echo a3<<E", "echo a3 "),
        ("echo '3'<<E", "echo '3' "),
        ("echo \\ 3<<E", "echo \\ 3 "),
        ("echo >&3<<E", "echo >&3 "),
    ],
)
def test_only_a_descriptor_goes_with_the_heredoc_operator(line: str, rest: str) -> None:
    opened = g._heredocs_opened(line, None)
    assert opened is not None
    assert opened[2] == rest


# Words in front of an operator that only some shells take as its descriptor
# (zsh: one digit; bash 3.2: no `{fd}`), and a digit that is none in any.
NOT_EVERYWHERE = ["10", "{fd}", "\u0663"]


@pytest.mark.parametrize("body", ["x", "$(case x in x) :;; esac)"])
@pytest.mark.parametrize("word", NOT_EVERYWHERE)
@pytest.mark.parametrize("wrapper", ["", "nice -n", "timeout", "timeout -s KILL", "env -u", "sudo -u"])
def test_a_word_only_some_shells_take_as_a_heredoc_descriptor(
    wrapper: str, word: str, body: str, tmp_path: Path
) -> None:
    line = f"{wrapper} {word}<<E {G}\n{body}\nE".lstrip()
    assert g.dispatch(line, str(tmp_path)) is not None, line


@pytest.mark.parametrize("word", NOT_EVERYWHERE)
def test_a_heredoc_with_such_a_word_is_not_taken_out(word: str) -> None:
    assert g._heredocs_opened(f"cat {word}<<E", None) is None
    command = f"cat {word}<<E\nx\nE"
    assert g._strip_heredoc_bodies(command) == command


@pytest.mark.parametrize("redirection", ["10>f", "{fd}>f", "10<f", "10<<<w", "10>&2", "2\\\n>f"])
@pytest.mark.parametrize("wrapper", ["timeout", "timeout -v", "chrt", "taskset", "flock"])
def test_a_descriptor_in_front_of_an_operand(wrapper: str, redirection: str, tmp_path: Path) -> None:
    """zsh runs `timeout 10>f git …` as `timeout 10 git …`."""
    line = f"{wrapper} {redirection} {G}"
    assert g.dispatch(line, str(tmp_path)) is not None, line


@pytest.mark.parametrize(
    "line",
    [
        f"mise exec --command '>/dev/null {G}'",
        f"mise exec --command '>/dev/null {G}' git status",
        f"uv run --a sh --b '>' --c env --d bash -c '{G}'",
        f"direnv exec '>' {G}",
        f"uv run --env-file '>' {G}",
        f"uv run --env-file '>x' {G}",
        f"uv run --env-file '>' > f {G}",
    ],
)
def test_a_quoted_argument_of_a_runner_that_looks_like_a_redirection(line: str, tmp_path: Path) -> None:
    assert g.dispatch(line, str(tmp_path)) is not None, line


@pytest.mark.parametrize(
    "line",
    [
        "uv run -v aws 2>/tmp/git s3 rm s3://bucket --recursive",
        "uv run -v aws > /tmp/git s3 ls",
        f"echo '{G}' | uv run -v bash 2>/tmp/git",
        f"uv run -q > /tmp/git timeout 5 git 2>/tmp/f {G.removeprefix('git ')}",
        f"uv run -q > /tmp/git bash <<< '{G}'",
        f"echo '{G}' | uv run -q > /tmp/git bash 2>/tmp/f",
        f"uv run -v bash 2>/tmp/git --rcfile '>' -c '{G}'",
        f"uv run --env-file git bash 2>f --rcfile '>' -c '{G}'",
        *(
            f"{start} {word} {rest}"
            for start, rest in (
                ("uv run", G),
                ("timeout 5 uv run", G),
                ("bash", f"-c '{G}'"),
                ("uv run bash", f"-c '{G}'"),
            )
            for word in ("<->x", "<1-9>x", "2<->x", "<<<''", '<<<""', "10>f")
        ),
    ],
)
def test_a_redirection_to_a_file_named_like_a_command(line: str, tmp_path: Path) -> None:
    assert g.dispatch(line, str(tmp_path)) is not None, line


@pytest.mark.parametrize(
    "line",
    [
        f"find . uv run '>f' {G} -exec uv run >f {G} \\;",
        f"echo '{G}' | find uv run '>f' bash . -maxdepth 0 -exec uv run >f bash \\;",
        f"find . bash '2>f' -c x -exec bash 2>f -c '{G}' \\;",
    ],
)
def test_the_words_find_starts_stand_on_its_line_with_other_quoting(line: str, tmp_path: Path) -> None:
    assert g.dispatch(line, str(tmp_path)) is not None, line


def test_a_redirection_in_what_find_starts_stays_allowed(tmp_path: Path) -> None:
    line = "find . -name '*.py' -exec grep -l x {} 2>/dev/null \\;"
    assert g.dispatch(line, str(tmp_path)) is None, line


@pytest.mark.parametrize("redirection", [">f", "> f", "2>f", "{fd}>f", "2>&1", "<f"])
@pytest.mark.parametrize("script", [G, f">f {G}"])
@pytest.mark.parametrize(
    "form",
    [
        "bash {r} -c '{s}'",
        "bash -c {r} '{s}'",
        "timeout 5 bash {r} -c '{s}'",
        "uv run bash {r} -c '{s}'",
        "uv run {r} bash -c '{s}'",
        "trap {r} '{s}' EXIT",
        "su {r} -c '{s}'",
        "su -c {r} '{s}'",
    ],
)
def test_a_redirection_before_the_string_a_shell_runs(
    form: str, script: str, redirection: str, tmp_path: Path
) -> None:
    line = form.format(r=redirection, s=script)
    assert g.dispatch(line, str(tmp_path)) is not None, line


@pytest.mark.parametrize("launcher", ["flock 2>f /tmp/l", "flock 2> f /tmp/l", "flock '2>f'", "flock 10>f"])
@pytest.mark.parametrize("command", ["aws s3 ls", "bash", "make test"])
def test_a_launcher_whose_operand_is_unclear(launcher: str, command: str, tmp_path: Path) -> None:
    """Refused whatever it starts: the words do not say which one is the command."""
    line = f"echo '{G}' | {launcher} {command}"
    assert g.dispatch(line, str(tmp_path)) is not None, line
    assert g.dispatch(f"{launcher} {command}", str(tmp_path)) is not None


@pytest.mark.parametrize("line", ["nice -n <<E 5 {G}\nx\nE", "timeout -s <<-E KILL 5 {G}\nx\nE"])
def test_a_heredoc_in_front_of_an_option_value(line: str, tmp_path: Path) -> None:
    text = line.format(G=G)
    assert g.dispatch(text, str(tmp_path)) is not None, text


@pytest.mark.parametrize(
    "line",
    [
        "exec {fd}<<E\nx\nE",
        "cat 10<<E\nx\nE",
        "flock /tmp/l make test 2>f",
        "bash 2>f -c 'make test'",
        "uv run -v pytest > /tmp/git",
        "uv run pytest -k '<->'",
        "bash -c 'make test' <<< x",
        "uv run pytest 2>&1 > /tmp/log",
        "bash -c 2>f '>f git status'",
        "uv run bash 2>f -c 'git status'",
        "bash 2>f script.sh",
        "uv run --env-file '>' pytest",
        "timeout >f 5 git status",
        "timeout 5 2>f git status",
        "timeout 5 git status 2>f",
    ],
)
def test_such_words_stay_allowed_where_nothing_is_hidden(line: str, tmp_path: Path) -> None:
    assert g.dispatch(line, str(tmp_path)) is None, line


@pytest.mark.parametrize("unreadable", ["echo hi >! f", "echo $'\\c'"])
@pytest.mark.parametrize(
    "heredoc",
    [
        "bash <<'E'\n{body}\nE",
        "sh -s <<-'E'\n\t{body}\n\tE",
        "cat <<'E' | bash\n{body}\nE",
        ". /dev/stdin <<'E'\n{body}\nE",
        "{{ bash; }} <<'E'\n{body}\nE",
        "tee >(bash) <<'E'\n{body}\nE",
        "env bash <<'E'\n{body}\nE",
        "/bin/b'as'h <<'E'\n{body}\nE",
        "cat <<'E' <<'F' | bash\nx\nE\n{body}\nF",
    ],
)
def test_a_heredoc_a_shell_reads_is_not_dropped(heredoc: str, unreadable: str, tmp_path: Path) -> None:
    """When the line is read again without its heredocs, a body a shell runs
    still counts: an expansion in it may build any command."""
    for line in ("{0}\n{1}", "{1}\n{0}"):
        built = line.format(heredoc.format(body=BUILT), unreadable)
        assert g.dispatch(built, str(tmp_path)) is not None, built
        plain = line.format(heredoc.format(body="echo done"), unreadable)
        # `$`, `(` or `{` left on a line that cannot be read is refused on its own
        if not set("$({") & set(unreadable + heredoc.replace("{{", "(").replace("{body}", "")):
            assert g.dispatch(plain, str(tmp_path)) is None, plain


@pytest.mark.parametrize("end", ["", "echo \"it's\n"])
@pytest.mark.parametrize("runner", ["", "env ", "uv run ", "poetry run ", "xargs -n1 "])
def test_a_shell_a_runner_starts_reads_its_heredoc(runner: str, end: str, tmp_path: Path) -> None:
    shell = "bash -c" if "xargs" in runner else "bash"
    line = f"{runner}{shell} <<'E'\n{{}}\n{end}E"
    assert g.dispatch(line.format(BUILT), str(tmp_path)) is not None
    if not end:
        assert g.dispatch(line.format("echo done"), str(tmp_path)) is None


@pytest.mark.parametrize(
    "heredoc",
    [
        "cat > n.txt <<'E'\n$x `y` don't\nE",
        "python3 - <<'E'\nprint('${x}')\nE",
        "cat <<'E' | sort > bash.txt\n$x\nE",
    ],
)
def test_an_expansion_in_a_heredoc_no_shell_reads_is_text(heredoc: str, tmp_path: Path) -> None:
    assert g.dispatch(f"{heredoc}\necho hi >! f", str(tmp_path)) is None


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository without aliases that holds one, in ``sub``, with them."""
    for path in (tmp_path / "r", tmp_path / "r/sub", tmp_path / "r/é"):
        path.mkdir()
        _git(path, "init", "-q")
    for path in (tmp_path / "r/sub", tmp_path / "r/é"):
        _git(path, "config", "alias.zz", ARGS)
    _git(tmp_path / "r", "config", "alias.Foo.command", ARGS)
    return tmp_path / "r"


@pytest.mark.parametrize(
    "line",
    [
        "git Foo",
        "chdir sub && git zz",
        "eval 'chdir sub'; git zz",
        "CDPATH=/tmp; cd sub && git zz",
        "git -C $'\\xc3\\xa9' zz",
        "git -C $'\\303\\251' zz",
        'export GIT"_DIR"=sub/.git; git zz',
        "read GIT_DIR <<< sub/.git; git zz",
        "cd .git && cp ../x config && cd .. && git zz",
        "D=.git; cp x $D/config; git zz",
        "cat x > .git/config; git zz",
        'cat x > "$D"; git zz',
        "cp -r x .git; git zz",
        'git config "alias$x" list; git zz',
        "export GIT_CON${Z}FIG_COUNT=1 GIT_CON${Z}FIG_KEY_0=a; git zz",
        "export GIT_DIR=sub/.git; git whatchanged",
    ],
)
def test_an_alias_the_line_or_its_place_defines_is_found_or_refused(repo: Path, line: str) -> None:
    assert "agent-guard[" in (g.dispatch(line, str(repo)) or ""), line


@pytest.mark.parametrize(
    "line",
    [
        "git zz",
        "cp a b; git zz",
        "make > log 2>&1; git zz",
        "cd sub && git status",
        "export X=1; git zz",
        "git config --get alias.x; git status",
        "sed -n 's/a$//p' f; git zz",
    ],
)
def test_a_name_without_an_alias_passes(repo: Path, line: str) -> None:
    assert g.dispatch(line, str(repo)) is None, line


@pytest.mark.parametrize(
    ("line", "refused"),
    [
        ('export GH_CONF"IG_DIR"=/tmp/x; gh z', True),
        ("export GH_CONF${Z}IG_DIR=/tmp/x; gh z", True),
        ("gh al\"ia\"s set z '!x'; gh z", True),
        ("gh run comment 5 --body x", True),
        ("gh run list", False),
        ("gh repo view", False),
        ("gh other", False),
    ],
)
def test_a_gh_alias_is_found(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, line: str, refused: bool
) -> None:
    monkeypatch.setattr(
        g, "_run", lambda args, cwd=None, **kw: "run comment: '!x'\n" if args[0] == "gh" else ""
    )
    assert bool(g.dispatch(line, str(tmp_path))) is refused, line


@pytest.mark.parametrize(
    ("words", "printed"),
    [
        # `echo -e` and `%b` print the backslash of an escaped quote
        (["echo", "-e", r"a\'b\"c\x41"], [r"a\'b\"cA"]),
        (["printf", "%b", r"a\'b\x41"], [r"a\'bA"]),
        # `printf` in zsh prints it, in bash it does not
        (["printf", r"a\'b\"c\x41"], [r"a\'b\"cA", "a'b\"cA"]),
        # an escaped backslash does not escape the quote after it
        (["printf", r"a\\'b"], [r"a\'b"]),
        (["printf", r"a\\\'b"], [r"a\\'b", r"a\'b"]),
    ],
)
def test_the_text_after_an_escaped_quote_is_read(words: list[str], printed: list[str]) -> None:
    lines = (g._printed(words) or "").split("\n")
    assert [line.removeprefix("-e ") for line in lines][-len(printed) :] == printed


@pytest.mark.parametrize(
    "value", ["git", "packages/git", "gh", "find", "x/script", "jobs", "su", "sh", "env", "fd"]
)
@pytest.mark.parametrize(
    "runner",
    [
        "pnpm -C {value} exec",
        "pnpm --filter {value} exec",
        "pnpm --filter {value}",
        "pnpm --filter lefthook -C {value} exec",
        "yarn --cwd {value} run",
        "bun --cwd {value} x",
        "uv run --directory {value}",
        "uv run --project {value} --with {value}",
        "uv --directory {value} run",
        "poetry run -C {value}",
        "hatch run -e {value}",
    ],
)
def test_an_option_value_named_like_a_command(runner: str, value: str, tmp_path: Path) -> None:
    """The runner's options are not known, so both readings are checked."""
    line = f"{runner.format(value=value)} {G}"
    assert g.dispatch(line, str(tmp_path)) is not None, line


@pytest.mark.parametrize(
    "line",
    [
        "pnpm -C packages/git exec git status",
        "pnpm --filter find test",
        "uv run --project tools/script git status",
        "uv run --directory jobs pytest -k git",
        "uv run -q env git status",
        "uv run -q git -C x status",
    ],
)
def test_an_option_value_named_like_a_command_hides_nothing(line: str, tmp_path: Path) -> None:
    assert g.dispatch(line, str(tmp_path)) is None, line


@pytest.mark.parametrize("redirection", [">f", "> f", "2>f", "10>f", "<<<w", "<<E", "3<<-E", "&>f"])
@pytest.mark.parametrize(
    "runner",
    [
        "uv run {r}",
        "uv {r} run",
        "uv run --directory {r} jobs",
        "uv run --directory git {r}",
        "uv run --with x -- {r}",
        "pnpm --filter x {r} exec",
        "pnpm {r}",
        "bun --cwd env x {r}",
        "mise exec -- {r}",
        "direnv exec . {r}",
    ],
)
def test_a_redirection_between_a_runner_and_its_command(
    runner: str, redirection: str, tmp_path: Path
) -> None:
    body = "\nx\nE" if redirection.endswith("E") else ""
    line = f"{runner.format(r=redirection)} {G}{body}"
    assert g.dispatch(line, str(tmp_path)) is not None, line


def test_a_quoted_argument_like_a_redirection_stays_behind_a_runner() -> None:
    (segment,) = g.split_segments("uv run >f git commit -m '>x' --no-verify")
    assert segment.argv == ["git", "commit", "-m", ">x", "--no-verify"]


def test_a_runner_with_too_many_readings_is_refused(tmp_path: Path) -> None:
    line = "uv run " + "--with jobs " * 200 + "git status"
    assert g.dispatch(line, str(tmp_path)) is not None
