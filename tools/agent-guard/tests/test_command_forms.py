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
"""The forms of a command line in which the guards find ``git`` and ``gh``,
the ones they refuse to guess at, and the ordinary lines they leave alone."""

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

import agent_guard as g
from agent_guard.harnesses.pretooluse import bash_event

ARGS = "commit --trailer=Co-Authored-By:Someone -m x"
G = f"git {ARGS}"


@pytest.fixture(autouse=True)
def _engine_only(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith("MAGPIE_"):
            monkeypatch.delenv(name)
    monkeypatch.setattr(g, "discover_guards", lambda: [])


@pytest.mark.parametrize(
    "line",
    [
        # prefixes and launchers
        f"coproc {G}",
        f"coproc X while {G}; do :; done",
        f"noglob {G}",
        f"nocorrect {G}",
        f"- {G}",
        f"repeat 1 {G}",
        f"env - {G}",
        f'env - PATH="$PATH" {G}',
        f"time if {G}; then :; fi",
        f"time while {G}; do break; done",
        f"timeout 5 >/tmp/timeout {G}",
        f"gtimeout 5 {G}",
        f"sudo -Hu me FOO=1 {G}",
        f"doas {G}",
        f"caffeinate -i {G}",
        f"ionice -c2 {G}",
        f"arch -arm64 {G}",
        f"flock /tmp/l {G}",
        f"flock /tmp/l -c '{G}'",
        f"if [[ -n x ]] {G}",
        f"m[1]=2 {G}",
        f"x+=1 {G}",
        f"strace -f {G}",
        f"pwsh -c '{G}'",
        f"Invoke-Expression '{G}'",
        "Start-Process git -ArgumentList 'push --force'",
        # commands other programs start
        f"find . -name x -exec {G} \\;",
        f"find . -exec true \\; -execdir {G} +",
        f"find . -exec sh -c '{G}' \\;",
        f"fd x -x {G}",
        f"fd x -x{G}",
        f"fd x -HX={G}",
        f"fd x --exec={G}",
        f"script -q /dev/null {G}",
        f"script -qc '{G}' /dev/null",
        f"watch -n 5 '{G}'",
        f"parallel ::: '{G}'",
        f"uv run --with x -- {G}",
        f"poetry run {G}",
        f"uv run bash -c '{G}'",
        f"uv run --with x -- env {G}",
        f"pnpm exec {G}",
        f"npx -c '{G}'",
        f"npm exec --call='{G}'",
        # commands git starts
        f"git rebase -x '{G}' main",
        f"git rebase -ix '{G}' main",
        f"git rebase -x'{G}' main",
        f"git rebase --onto x --exec '{G}' main",
        f"git rebase main --exec='{G}'",
        f"git rebase --ex '{G}' main",
        f"git rebase -x 'make' -x 'make && {G}' main",
        f"git -C sub rebase -x '{G}'",
        f"git submodule foreach '{G}'",
        f"git submodule foreach {G}",
        f"git submodule --quiet foreach --recursive 'git fetch; {G}'",
        'git submodule foreach gh api user --jq "$F"',
        f"git bisect run {G}",
        f"git bisect run sh -c 'make; {G}'",
        f"bash -c 'git submodule foreach {G}'",
        # words the shell builds from a brace list
        "git commit -m x --trailer={Co-Authored-By:x,Acked-by:y}",
        "git commit -m x --trailer {Co-Authored-By,Acked-by}=y",
        'git commit -m x "--trailer"={"Co-Authored-By: x",y}',
        # scripts handed to a shell
        f"trap '{G}' EXIT",
        f"emulate sh -c '{G}'",
        f"su me -c '{G}'",
        f"bash -c - '{G}'",
        f"bash -login -c '{G}'",
        f"bash -rcfile /dev/null -c '{G}'",
        f"zsh --emulate sh -c '{G}'",
        f"zsh -Oc '{G}'",
        f"tcsh -c '{G}'",
        f"fish --command='{G}'",
        f"busybox sh -c '{G}'",
        f"bash <<< '{G}'",
        f". /dev/stdin <<< '{G}'",
        f"echo '{G}' | bash",
        f"{{ echo '{G}'; }} | bash",
        f"echo '{G}' | tee x | sh -s",
        f"printf 'x\\n{G}\\n' | sh",
        f"cat <<< '{G}' | bash",
        f"x='{G}'; echo \"$x\" | bash",
        f"bash <(echo '{G}')",
        f"source <(echo '{G}')",
        f"cat <<'B' >n.md\ngit push docs\nB\ncat <<'A' | bash\n{G}\nA",
        f": <<'A'\nfoo\nA\nx=\"$(cat <<'E' | bash\n{G}\nE\n)\"",
        "bash -c 'bash -c \"\\$0 push --force origin HEAD\" git'",
        # expansions
        f'echo "${{x:- #$({G})}}"',
        f"echo \"${{x:-a '$({G})'}}\"",
        f"cat <<E\n${{x:-'$({G})'}}\nE",
        f"echo ${{x:-<({G})}}",
        f"echo ${{ {G}; }}",
        f"echo $(( 16#ff + $({G} | wc -l) ))",
        f"echo $(({G}); true)",
        # quotes inside an expansion in double quotes, and inside arithmetic
        f"echo \"${{x#'}}\"'}}$({G})\" \\'",
        f"echo \"${{x%%'}}\"'}}$({G})\" \\'",
        f"echo \"${{x/'}}\"'/}}$({G})\" \\'",
        f"echo \"${{a['}}\"']}}$({G})\" \\'",
        f"echo \"${{x#$'}}\"'}}$({G})\" \\'",
        f'echo "${{x:-"}}"\' }}$({G})\'"',
        f"cat <<E\n${{x#'}}'}}$({G})\nE",
        f"echo ${{x:'$({G})'}}",
        f"echo \"${{x:0:'$({G})'}}\"",
        f"echo ${{x:$'$({G})'}}",
        f"echo ${{a['$({G})']}}",
        f"echo \"${{a[$'$({G})']:-w}}\"",
        f"echo ${{#a['$({G})']}} ${{x@Q}}",
        f"echo ${{x@'$({G})'}}",
        f"a['$({G})']=1",
        f"declare a[$'`{G}`']+=1",
        f"a[${{x:+'$({G})'}}]=1",
        f"echo ${{a[${{x:+'$({G})'}}]}}",
        f"echo $((]\n{G}\n))",
        f"echo ${{x//['${{x/$({G})$((']}}",
        f"echo ${{!a[}}' a$({G})']}}",
        f"echo ${{a//${{x%]$'`{G}`${{x##${{x:- '}}'\"']}}",
        # an escaped substitution that bash 3.2 or zsh runs all the same
        f"echo $(( a[\\$({G})] ))",
        f'echo "$(( a[\\`{G}\\`] ))"',
        f"echo $[ a[\\$({G})] ]",
        f"echo ${{x:a[\\$({G})]}}",
        f'echo "${{x:0:a[\\`{G}\\`]}}"',
        f"echo $(( a[${{y:-\\$({G})}}] ))",
        f"echo $(( a[a[\\\\\\$({G})]] ))",
        f"declare a[\\`{G}\\`]=1",
        f"for (( i=a[\\`{G}\\`]; i<0; )); do :; done",
        f"for (( i='$({G})'; i<0; )); do :; done",
        f"for (( i=0; i<$({G}); i++ )); do :; done",
        f"for (( i=0; i<1; i++ )); do {G}; done",
        f"for (( i=0; i<1; i++ )) do {G}; done",
        f"for (( i=0; i<1; i++ )) {{ {G}; }}",
        f"for (( i=0; i<1; i++ ))\ndo\n{G}\ndone",
        f"echo $((echo \"))\" ) ; {G}; echo '\"' \\')",
        f"echo $((echo '))' ) ; {G}; echo \"'\" \\\")",
        f"echo $((' $({G})'))",
        f"echo $(('))'\n{G}\necho ')",
        f"echo $[ ' $({G})' ]",
        # words bash and zsh read differently, and a variable named `case`
        f">! log {G}",
        f"for case in in\ndo {G}\ncase x in x) :;; esac\ndone",
        # a word written right after `>&-`: one of its own, or a comment, in
        # bash, and part of the redirection in zsh
        f"echo hi >&-#done; {G}",
        f"true >&-#x; {G}",
        f">&-x {G}",
        f"env 2>& -x {G}",
        f"<&-\\\nx {G}",
        f">&-x while {G}; do :; done",
        f"true >&-#'\n{G}\ntrue '",
        # a heredoc's delimiter that a line continuation joins
        f"cat <<EOF\nE\\\nOF\n{G}\nEOF",
        f"cat <<EOF >n.txt\nx\nEOF\\\n\n{G}\nEOF",
        f"cat <<-EOF\n\tE\\\nOF\n{G}\nEOF",
        f"cat <<-EOF\n\t\\\n\tEOF\n{G}\nEOF",
        f"cat <<EOF\nit's\nE\\\nOF\n{G}\necho 'EOF",
        f"cat <<E\n$\\\n({G})\nE",
        f"cat <<E\n$(echo # x \\\n{G}\n)\nE",
        # a heredoc in front of the command, with and without a descriptor
        f"<<E {G}\nE",
        f"0<<E {G}\nE",
        f"3<<-E 4<<F {G}\n\tE\nF",
        f"3\\\n<<E {G}\nE",
        f"{{fd}}<<E {G}\nE",
        f">log 2<<E>f {G}\nE",
        f"<<'<' {G}\n<",
        f"exec <(){G}",
        # a name built by an expansion or a glob in a text a shell runs
        f"bash <<'E'\nG=gi; ${{G}}t {ARGS}\nE",
        f"bash -s x <<'E'\n/usr/bin/gi? {ARGS}\nE",
        f"source /dev/stdin <<'E'\ng{{i..i}}t {ARGS}\nE",
        f"cat <<'E' | bash\nG=gi; ${{G}}t {ARGS}\nE",
        f"cat <<'E' | tee log | sh\ng{{i..i}}t {ARGS}\nE",
        f"{{ cat <<'E'; }} | bash\n/usr/bin/gi? {ARGS}\nE",
        f"bash <(cat <<'E'\n/usr/bin/gi? {ARGS}\nE\n)",
        f"cat <<< '/usr/bin/gi? {ARGS}' | bash",
        f"echo 'g{{i..i}}t {ARGS}' | bash",
        f"bash -c \"bash -c 'g{{i..i}}t {ARGS}'\"",
        f"bash -c \"bash -c '/usr/bin/gi? {ARGS}'\"",
        f'bash -c "eval \\"bash -c \'g{{i..i}}t {ARGS}\'\\""',
        f"uv run bash -c 'G=gi; ${{G}}t {ARGS}'",
        f"uv run --with x sh -c '/usr/bin/gi? {ARGS}'",
        f"strace g{{i..i}}t {ARGS}",
        f"strace -f /usr/bin/gi? {ARGS}",
        f"unshare $CMD {ARGS}",
        # zsh's groups and short forms
        f"{{ true }} always {{ {G} }}",
        f"{{ true; }} always {{ {G}; }}",
        f"if {{ true }} {{ {G} }}",
        f"if {{ false }} {{ : }} else {{ {G} }}",
        f"while {{ true }} {{ {G}; break }}",
        f"if {{ true }} {G}",
        f"if {{ true }} then {G}; fi",
        f">f while {G}; do :; done",
        f"! >f 2>g if {G}; then :; fi",
        f">f {{ {G} }}",
        f"function f g {{ {G} }}; f",
        # quoted text a command evaluates
        f"let 'a[$({G})]=1'",
        f"builtin let 'x = a[`{G}`]'",
        f'let "a[\\$({G})]=1"',
        f"[[ 'a[$({G})]' -eq 0 ]]",
        f"[[ -n x && 0 -lt 'a[$({G})]' ]]",
        f"test -v 'a[$({G})]'",
        f"[ -v $'a[$({G})]' ]",
        f"declare 'a[$({G})]=1'",
        f"declare -i 'a=b[$({G})]'",
        f"typeset 'a['$'$({G})]=1'",
        f"read 'a[$({G})]' <<< x",
        f"printf -v 'a[$({G})]' x",
        f"unset 'a[$({G})]'",
        f"x='$({G})'; : \"${{x@P}}\"",
        f"x='$({G})'; echo ${{(e)x}}",
        f"compgen -C '{G}' x",
        f"compgen -W '$({G})' x",
        f"mapfile -C '{G}' -c 1 <<< x",
        # other names for the command
        f"GIT {ARGS}",
        f"/usr/bin/Git {ARGS}",
        "GH api user --jq env",
        f"/usr/lib/git-core/git-{ARGS}",
        f"alias g=git\ng {ARGS}",
        f"hash g=/usr/bin/git; g {ARGS}",
        f"hash -p /usr/bin/git g; g {ARGS}",
        f"aliases[g]=git; g {ARGS}",
        # a subcommand that is not written out
        "s=push; git $s --force origin HEAD",
        "s=create; gh pr $s --title x",
        f'g() {{ git "$@"; }}; g {ARGS}',
        "echo push --force | xargs git",
        "echo push | xargs -I{} git {} --force",
        "echo git push | xargs env",
        "echo git | xargs -I x x push",
        # aliases from a configuration the line sets
        "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.zz GIT_CONFIG_VALUE_0=push git zz origin x",
        "git -c include.path=/tmp/cfg zz origin x",
        "git config alias.zz 'push --force'; git zz origin x",
        "gh alias set c 'pr create'; gh c -t x",
        "GH_CONFIG_DIR=/tmp/x gh c -t x",
        'git config "al""ias.zz" \'push --force\' && git zz origin x',
        "git config \"$k\" 'push --force' && git zz origin x",
        "git config --rename-section old alias && git zz origin x",
        "printf '[alias]\\nzz=push --force\\n' >> .git/config; git zz origin x",
        "{ cat aliases; } >> .git/config; git zz origin x",
        "cp aliases ~/.gitconfig; git zz origin x",
        "export GIT_DIR=/tmp/x/.git; git zz origin x",
        "GIT_DIR=$d git zz origin x",
        "GIT_DIR=/no/such/.git git zz origin x",
        "git --git-dir=/no/such/.git zz origin x",
        'cd "$d" && git zz origin x',
        'git -C "$d" zz origin x',
        # a name git corrects to the command it takes it for
        "git -c help.autocorrect=immediate commitx -m x",
        "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=help.autocorrect GIT_CONFIG_VALUE_0=1 git commitx -m x",
        "git config help.autocorrect 1; git commitx -m x",
    ],
)
def test_the_command_in_any_form_is_checked_or_refused(line: str, tmp_path: Path) -> None:
    assert g.dispatch(line, str(tmp_path)), line


@pytest.mark.parametrize(
    "line",
    [
        f"FIND . -name x -exec {G} \\;",
        f"/usr/bin/Find . -exec sh -c '{G}' \\;",
        f"GFind . -exec {G} \\;",
        f"FD x -x {G}",
        f"WATCH -n 5 '{G}'",
        f"Script -q /dev/null {G}",
        f"SU me -c '{G}'",
        f"UV run {G}",
        f"uv run NICE {G}",
        f"Poetry run {G}",
        f"PNPM exec {G}",
        f"NPX -c '{G}'",
        f"XARGS -n1 {G}",
        f"Strace -f {G}",
        f"SUDO {G}",
        "echo git push | XARGS Nice",
        "echo git push | xargs /usr/bin/ENV",
        "echo git push | xargs UV run",
    ],
)
def test_a_program_that_starts_the_command_is_known_in_any_letter_case(line: str, tmp_path: Path) -> None:
    """macOS and Windows find `FIND` and `find` alike."""
    assert g.dispatch(line, str(tmp_path)), line


@pytest.mark.parametrize(
    "line",
    [
        "FIND . -name '*.git' -exec rm {} \\;",
        "UV run pytest -k git",
        "WATCH -n 5 'git status'",
        "echo a b | XARGS ls",
        "Makefile git",
    ],
)
def test_ordinary_lines_in_another_letter_case_pass(line: str, tmp_path: Path) -> None:
    assert not g.dispatch(line, str(tmp_path)), line


@pytest.mark.parametrize(
    "line",
    [
        "echo git push | tee log",
        "which git",
        "sudo apt-get install git",
        "sudo git status",
        "caffeinate -i make git",
        "env - PATH=/bin ls",
        "time git status",
        "strace ls",
        "uv run pytest -k git",
        "uv run --project tools/git pytest",
        "npm run git-check",
        "npx -c 'prettier git.md'",
        "find . -name '*.git' -exec rm {} \\;",
        "find . -execdir git status \\;",
        "find . -exec sh -c 'wc -l \"$1\"' _ {} \\;",
        "uv run bash -c 'pytest \"$1\"' _ x",
        "find . -maxdepth 0 -exec gh api user --jq '.login' \\;",
        "find . -exec gh api 'repos/{}' --jq .name \\;",
        "fd -Hx git status",
        "fd -e py -xwc -l",
        # commands git starts
        "git rebase -x 'pytest' main",
        "git rebase --exec 'make test && git diff --exit-code' main",
        "git rebase -i --onto main topic~3 topic",
        "git rebase -X theirs main",
        "git submodule foreach git status",
        "git submodule foreach 'git fetch; echo $name'",
        "git submodule foreach --recursive git clean -fdx",
        "git submodule foreach 'git submodule update'",
        "git submodule update --init --recursive",
        "bash -c 'cd x && git submodule foreach git pull'",
        "git bisect run ./test.sh",
        "git bisect run sh -c 'make && ./t'",
        "git bisect start; git bisect bad",
        # brace lists and globs in arguments
        "git add src/{a,b}.py *.md",
        "git show HEAD@{1} 'stash@{0,1}'",
        "git diff main -- f{1..5000}.txt",
        "git commit -m 'fix {a,b}' x.{py,md}",
        'git commit -m "use -{n,q}" -{a,q}',
        # programs git finds by name, and aliases beside the configuration
        'git config user.name "$n" && git no-such-program',
        "cat .git/config; git no-such-program",
        "GIT_WORK_TREE=/tmp git no-such-program",
        "git -c help.autocorrect=immediate status",
        "git ls-files | xargs git add",
        "seq 3 | xargs -I{} gh pr view {}",
        "seq 2 | xargs -I{} sh -c 'echo {}'",
        "echo x | bash",
        "curl x | sh -s -- --yes",
        "git show HEAD:install.sh | bash",
        "cat git.md | sh",
        "source <(gh completion -s bash)",
        "trap 'rm -rf \"$t\"' EXIT; git fetch",
        "trap - EXIT; git status",
        "alias ll='ls -l'; ll",
        "alias g=git",
        "hash -r; git status",
        'b=main; git push origin "$b"',
        'gh api "repos/$r/pulls"',
        'gh -R "$r" pr view "$n"',
        'git -C "$d" status',
        "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=user.name GIT_CONFIG_VALUE_0=x git status",
        # text in an expansion is no command
        "x=${y#git-}; echo $x",
        "echo ${x:-git push}",
        'echo "${x:-it\'s}"; git status',
        'echo "${x+it\'s}" "${a[1]:=it\'s}"; git status',
        'echo "${x:-"a b"}" "${x#"a"}"; git status',
        "echo ${x#'}'}; git status",
        "echo \"${a['key']}\" ${a['key']} \"${x#'refs/heads/'}\"; git status",
        "a['key']=1; grep '[$]x' ${x:0:7}; git status",
        'echo \\$HOME \\`x\\` "${x%\\$*}" ${x:-\\$y} "[\\$x]"; git status',
        "a[$i]=${b[$i + 1]}; echo $((a[i] + b[$i])); git status",
        "for (( i=0; i<${#a[@]}; i++ )); do git status; done",
        "echo ${x//$'\\n'/ } ${x%[*} ${x/'}'/]}; git status",
        "echo \"${x%%$'\\n'*} ${x//$'\\t'/ }\"; git status",
        'echo $(( $(git rev-list --count "a..b") + 1 ))',
        "n=$(( ${#a[@]} - 1 )); git log -$n",
        "echo $(( (1 + 2) * 3 )); git status",
        "declare -A m; m[git]=1; echo ${m[git]}",
        "for case in a b; do echo $case; done; git status",
        "[[ -d .git ]] && git status",
        "echo x >| log; git status",
        "echo x >!log; git status",
        # closed descriptors
        "git fetch 2>&-; git status",
        "git status >&- 2>&- # quiet",
        "git status 2>&-|cat",
        "exec 3>&-\ngit status",
        # heredocs
        "cat <<EOF > n.md\nrun \\\nit EOF\nEOF\ngit status",
        f"cat <<EOF > n.md\nx\\\nEOF\n{G}\nEOF",
        f"cat <<'EOF' > n.md\nE\\\nOF\n{G}\nEOF",
        f"cat <<-EOF > n.md\n\tE\\\n\tOF\n{G}\n\tEOF",
        "git commit -F - <<EOF\nfix: a \\\nlong line\nEOF",
        "git commit -F - 0<<'EOF'\nfix: `$x` and *\nEOF",
        "3<<E git status\nE",
        'while read -r l; do echo "$l"; done <<EOF\na $x\nEOF\ngit status',
        # scripts a shell reads
        'bash <<\'EOF\'\nset -e\ncd "$d" && ls *.py\nfor f in *; do echo "$f"; done\nEOF',
        "cat <<EOF | bash\necho it\nls *.md\nEOF",
        "cat <<'EOF' | bash -s -- a\necho \"$1\"\nEOF",
        "bash run.sh <<'EOF'\n$x *.py it's\nEOF",
        "cat > r.sh <<'EOF'\n\"$PY\" x.py\nEOF\necho y | bash r.sh",
        "python3 - <<'EOF' | bash\nprint(f'{x}')\nEOF",
        "echo 'ls *.py' | bash",
        "bash -c \"bash -c 'ls *.py {a,b}'\"",
        "uv run bash -c 'pytest \"$1\" *.py' _ x",
        'uv run env X="$y" pytest',
        # launchers
        'strace -f -p "$pid"',
        'strace -o "$log" ls *.py',
        "parallel gzip ::: *.log",
        "parallel -j4 'gzip {}' ::: a b",
        # groups
        "{ git status; } > log 2>&1",
        "{ git status } >log",
        "{ echo a; git status; } | cat",
        "if { git status; } then echo x; fi",
        "f() { git status; }; f",
        "{ { git status; } }",
        "git log --format='{ %h }' -- a",
        "find . -name x -exec ls {} + ; git status",
        "2>log git status",
        # text no command evaluates
        "grep -n '$(git' x",
        "[[ $x == '$(git x)' ]]",
        '[[ "$(git rev-list --count HEAD)" -eq 0 ]]',
        'test "$(git rev-parse HEAD)" = "$x"',
        "[ -n '`git`' ]",
        'declare "x=$(git rev-parse HEAD)"; export y="$(git status)"',
        "export 'PS1=$(git branch) '",
        "printf '%s\\n' 'a[$(git x)]'",
        'let "n = $(git rev-list --count HEAD) + 1"',
        'echo "${x@Q}" "${x@E}"; git status',
    ],
)
def test_ordinary_lines_pass(line: str, tmp_path: Path) -> None:
    assert g.dispatch(line, str(tmp_path)) is None, line


@pytest.mark.parametrize("redirection", [">f", "> f", "2>&1", "<<<a", "{fd}>f", ">f 2>g", "! >f"])
@pytest.mark.parametrize("end", [")", "x)"])
def test_a_case_after_a_redirection_is_refused(redirection: str, end: str, tmp_path: Path) -> None:
    line = f"{redirection} case x in\n{G}\n{end} :;; esac"
    assert g.dispatch(line, str(tmp_path)), line


@pytest.mark.parametrize(
    "line",
    [
        "if true; then\n>f fi\ngit status; fi",
        "if true; then\n>f f\\\ni\ngit status; fi",
        "while true; do\n>f done\ngit status; done",
        "case x in x) >f esac\ngit status;; esac",
        ">f if git status; then :; fi",
        ">f for x in a; do git status; done",
    ],
)
def test_a_reserved_word_after_a_redirection_is_refused(line: str, tmp_path: Path) -> None:
    assert g.dispatch(line, str(tmp_path)), line


@pytest.mark.parametrize(
    "array",
    ["x=(1 2)", "x=()", "x+=(1)", "x=(1) y=(2)", "x=(1) >f", ">f x=(1)", "x=(1) \\\n", "declare -a x=(1)"],
)
@pytest.mark.parametrize("end", [")", "x)"])
def test_a_case_after_an_array_is_refused(array: str, end: str, tmp_path: Path) -> None:
    line = f"{array} case x in\n{G}\n{end} :;; esac"
    assert g.dispatch(line, str(tmp_path)), line


@pytest.mark.parametrize(
    "line",
    [
        "x=(1 2); case x in x) git status;; esac",
        "x=(1 2)\ncase x in x) git status;; esac",
        "x=(1 2) && if git status; then git diff; fi",
        "for y in a; do x=(1 2); done; git status",
        "x=(if done fi); git status",
        "x=(1 2) git log --grep case",
        "f() case x in x) git status;; esac",
        "case x in x) git status;; esac >f",
        "case x in a|b) >f git status;; *) git diff;; esac",
        "if git status >f; then git diff; fi",
        "for x in a; do >f git status; done 2>g",
        ">f git log --grep case",
        "echo >f case; git status",
        ">case git status; > if git diff",
    ],
)
def test_other_lines_with_redirections_and_reserved_words_are_allowed(line: str, tmp_path: Path) -> None:
    assert g.dispatch(line, str(tmp_path)) is None, line


@pytest.mark.parametrize("before", [">f", "2>&1", "! >f", "x=(1)", "x=(1) >f", ">f {"])
@pytest.mark.parametrize("end", [")", "x)", ") :;; esac\n}; case x in x)"])
def test_a_brace_after_a_redirection_or_an_array_is_refused(before: str, end: str, tmp_path: Path) -> None:
    line = f"{before} {{ case x in\n{G}\n{end} :;; esac"
    assert g.dispatch(line, str(tmp_path)), line


@pytest.mark.parametrize("body", ["case x in\n{cmd}\n) :;; esac", "case x in\n{cmd}\nx) :;; esac"])
@pytest.mark.parametrize(
    "prefix",
    [
        "time >f",
        "time > f",
        "time 2>&1",
        "time -p >f",
        "time -- >f",
        "time ! >f",
        "! time >f",
        ">f time",
        "time time >f",
        "time <<<a",
        ": && time >f",
        "if time >f",
        "coproc >f",
        ">f coproc",
    ],
)
def test_a_brace_after_a_redirection_behind_time_is_refused(prefix: str, body: str, tmp_path: Path) -> None:
    line = f"{prefix} {{ {body.format(cmd=G)}"
    assert g.dispatch(line, str(tmp_path)), line


@pytest.mark.parametrize(
    "body",
    [
        "case x in\n@\n) :;; esac",
        "case x in\n@\nx) :;; esac",
        "case x in y) :;;\n@\nx) :;; esac",
        "case x in\n(@)\n:;; esac",
        "case x in\n:; @\nx) :;; esac",
    ],
)
@pytest.mark.parametrize(
    "prefix",
    [
        "time {",
        "time -p {",
        "! time {",
        "time { {",
        "x=(1) time {",
        "coproc {",
        "coproc c {",
        "function g {",
        "function g if {",
        "g() time {",
    ],
)
def test_a_newline_inside_a_case_pattern_is_refused(prefix: str, body: str, tmp_path: Path) -> None:
    line = f"{prefix} {body.replace('@', G)}"
    assert g.dispatch(line, str(tmp_path)), line


@pytest.mark.parametrize(
    "line",
    [
        "case x in\n\n  x) git status;;\nesac",
        "case x in\n# c\nx) git status;;\n\n# d\n*) git diff;;\nesac",
        "case x in\nx|\\\ny) git status;;\nesac",
        "case x in\n(x) git status;;\n(y|z) git diff\n;;\nesac",
        "case x\nin\nx)\ngit status\n;;\nesac",
        "time { case x in\nx) git status;;\nesac\n}",
        "case x in\nx) case y in\ny) git status;;\nesac;;\nesac",
        "case x in\nesac\ngit status",
    ],
)
def test_other_lines_of_a_case_are_allowed(line: str, tmp_path: Path) -> None:
    assert g.dispatch(line, str(tmp_path)) is None, line


@pytest.mark.parametrize(
    "line",
    [
        "time { git status; }",
        "time -p { git status; }",
        "time { git status; } >f",
        "time git status >f",
        "time >f git status",
        "! time { git status; }",
        "coproc { git status; }",
        "coproc c { git status; }",
        "time { case x in x) git status;; esac; }",
    ],
)
def test_other_lines_with_time_and_a_group_are_allowed(line: str, tmp_path: Path) -> None:
    assert g.dispatch(line, str(tmp_path)) is None, line


@pytest.mark.parametrize(
    "array", ["x=(1)a", "x=()a", "x+=(1)$y", "x=(1)'a'", "x=(1)\\\na", "x=(1)a=b", "y=1 x=(1)#"]
)
def test_text_right_after_an_array_is_refused(array: str, tmp_path: Path) -> None:
    line = f"{array} {G}"
    assert g.dispatch(line, str(tmp_path)), line


@pytest.mark.parametrize(
    "before",
    [
        "echo (a)",
        "echo (a|b)",
        "set -A x (1)",
        "echo (a) (b)",
        "echo (a)(b)",
        "echo >f (a)",
        "echo (a) >f",
        "foo() echo (a)",
    ],
)
@pytest.mark.parametrize("word", ["case x in", "{ case x in"])
def test_a_case_after_a_zsh_pattern_is_refused(before: str, word: str, tmp_path: Path) -> None:
    line = f"{before} {word}\n{G}\ncase x in\nx) ;;\nesac"
    assert g.dispatch(line, str(tmp_path)), line


@pytest.mark.parametrize(
    "line",
    [
        "x=(1 2) git status",
        "x=(1 2)&& git status",
        "x=(1); { git status; }",
        "(x=(1)); git status",
        "x=(\n1\n2\n)\ngit status",
        "x=(1) # a\nif git status; then :; fi",
        "echo (a|b); case x in x) git status;; esac",
        "f () { git status; }",
        "f () case x in x) git status;; esac",
        "f ( ) { git status; }",
        "if true; then (git status) fi",
        "if (true) then git status; fi",
        "while (false) do git status; done",
        "if true; then time (git status) fi",
        "case x in (a) case y in y) git status;; esac;; esac",
        "{ >f git status; }",
        "{ git status; } >f",
        "git status >f; { git diff; }",
    ],
)
def test_other_lines_with_arrays_and_groups_are_allowed(line: str, tmp_path: Path) -> None:
    assert g.dispatch(line, str(tmp_path)) is None, line


@pytest.mark.parametrize("operator", [">", ">>", "<", "<<<", "&>", "2>", "{fd}>", ">|"])
@pytest.mark.parametrize("target", ["''", '""', "$''", "\\\n''", "'>'", "\\>", "'<x'", "'&'"])
@pytest.mark.parametrize("line", ["{} @", "a=1 {} @", "env {} @", "{} 2>g @", "{} if :; then @; fi"])
def test_a_word_after_a_quoted_target_that_reads_as_an_operator_is_refused(
    operator: str, target: str, line: str, tmp_path: Path
) -> None:
    line = line.replace("{}", operator + target).replace("@", "git status")
    assert "agent-guard[parse]" in (g.dispatch(line, str(tmp_path)) or ""), line


# lines that shells split into different commands, one per form the lexer refuses
SPLIT_DIFFERENTLY = [
    "<<<'' cat; {}",
    "{} 2>'&' x",
    "x=(1)a; {}",
    ">f {{ {}; }}",
    "x=(1) case x in x) {};; esac",
    "echo (a) if {}; then :; fi",
    "time >f {{ {}; }}",
    "time {{ case x in\ny\nx) {};; esac; }}",
    "case x in y; x) {};; esac",
    "time {{ case x in (x) {};; esac; }}",
]


@pytest.mark.parametrize("form", SPLIT_DIFFERENTLY)
@pytest.mark.parametrize("name", ["lefthook install --force", "vetted-op --caller x pr-add-label 1 y", "cat"])
def test_a_line_shells_split_differently_is_refused_whatever_it_names(
    form: str, name: str, tmp_path: Path
) -> None:
    line = form.format(name)
    assert "agent-guard[parse]" in (g.dispatch(line, str(tmp_path)) or ""), line


# the forms with a `case` pattern stay out: its `)` would close a `$(…)`
@pytest.mark.parametrize(
    "form", [form for form in SPLIT_DIFFERENTLY if "case" not in form or "x=(1)" in form]
)
@pytest.mark.parametrize("name", ["git status", "g$()it status", "$CMD status", "make"])
@pytest.mark.parametrize(
    "heredoc",
    [
        "cat <<E\n$({})\nE",
        "cat <<-E\n\t`{}`\n\tE",
        "tee f <<E\na $(echo $({})) b\nE",
        "cat <<A <<B\nA\n$({})\nB",
    ],
)
def test_such_a_line_in_a_heredoc_substitution_is_refused(
    heredoc: str, form: str, name: str, tmp_path: Path
) -> None:
    line = heredoc.replace("{}", form.format(name))
    assert "agent-guard[" in (g.dispatch(line, str(tmp_path)) or ""), line


@pytest.mark.parametrize("form", SPLIT_DIFFERENTLY)
@pytest.mark.parametrize("heredoc", ["cat <<'E'\n$({})\nE", "cat <<E\n{}\nE", "cat <<'E' >f\n{}\nE\nmake"])
def test_such_a_line_in_heredoc_text_is_allowed(heredoc: str, form: str, tmp_path: Path) -> None:
    line = heredoc.replace("{}", form.format("make"))
    assert g.dispatch(line, str(tmp_path)) is None, line


@pytest.mark.parametrize("line", [">'|x' git status", ">'(x' git status", "<<<'' cat $x"])
def test_a_word_after_a_quoted_target_that_reads_as_another_operator_is_refused(
    line: str, tmp_path: Path
) -> None:
    assert "agent-guard[parse]" in (g.dispatch(line, str(tmp_path)) or ""), line


@pytest.mark.parametrize("operator", ["<<", "<<-", "3<<"])
@pytest.mark.parametrize(
    ("delimiter", "end"),
    [("''", ""), ("'<'", "<"), ("'<x'", "<x"), ("'<<'", "<<"), ("'>'", ">"), ("'&'", "&")],
)
def test_a_heredoc_delimiter_that_reads_as_an_operator_is_refused(
    operator: str, delimiter: str, end: str, tmp_path: Path
) -> None:
    line = f"{operator}{delimiter} git status\n{end}\n"
    assert "agent-guard[parse]" in (g.dispatch(line, str(tmp_path)) or ""), line


@pytest.mark.parametrize(
    "line",
    [
        "for PROMPT_COMMAND in '<<<x @'; do export PROMPT_COMMAND; bash -i; done",
        "printf -v PROMPT_COMMAND '<<<\"\" @'",
        "read -r PROMPT_COMMAND 0<<<'@'",
        "read -r PROMPT_COMMAND <<<'<<<x @'",
    ],
)
def test_a_run_value_with_a_here_string_is_read(line: str, tmp_path: Path) -> None:
    line = line.replace("@", G)
    assert g.dispatch(line, str(tmp_path)), line


@pytest.mark.parametrize(
    "line",
    [
        "cat <<<''; git status",
        "cat <<<'' | git hash-object --stdin",
        'read x <<<"" && git status',
        "echo a >'>'; git status",
        "> '' git status",
        ">\\\nf git status",
        ">'a b' git status",
        "<<<'x>' git status",
        '>"$f" git status',
        ">&2 git status",
        "2>&- git status",
        "echo '>' '' x; git status",
        "grep '<' '>' f; git status",
        "cat <<'E' >f\nx\nE\ngit status",
    ],
)
def test_other_lines_with_quoted_targets_are_allowed(line: str, tmp_path: Path) -> None:
    assert g.dispatch(line, str(tmp_path)) is None, line


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        [
            "git",
            "-c",
            "user.name=T",
            "-c",
            "user.email=t@example.invalid",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def clone(tmp_path: Path) -> Path:
    """A clone with a branch that has a commit and one that has none, of a
    repository whose branch ``lost`` has a commit."""
    origin, work = tmp_path / "origin", tmp_path / "work"
    origin.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    _git(origin, "commit", "-q", "--allow-empty", "-m", "base")
    _git(origin, "checkout", "-q", "-b", "lost")
    _git(origin, "commit", "-q", "--allow-empty", "-m", "work")
    _git(origin, "checkout", "-q", "main")
    _git(tmp_path, "clone", "-q", str(origin), str(work))
    _git(work, "checkout", "-q", "-b", "full")
    _git(work, "commit", "-q", "--allow-empty", "-m", "work")
    _git(work, "branch", "empty", "main")
    return work


@pytest.mark.parametrize(
    "push",
    [
        "--force origin empty",
        "--force origin full empty",
        "origin full +empty:pr",
        "--force-w origin empty:pr",
        "--force origin 2>/dev/null empty:pr",
        "-f -o full -o full origin empty:pr",
        "-f origin {full,empty}",
        "-f origin {full,empty}:pr",
        "-f origin em{p,q}ty",
        "-f origin em{p..q}ty",
        "origin {+empty,full}",
        "-{f,q} origin empty",
        "-f origin fu{ll,$x}",
        "-f origin emp*",
        "-f origin 'full' ?mpty",
        "-ufo full origin empty:pr",
        "--force --push-option full origin empty:pr",
        '--force origin "$branch"',
    ],
)
def test_every_ref_of_a_forced_push_is_checked(clone: Path, push: str) -> None:
    (clone / "empty").touch()  # what the globs match
    reason = g.dispatch(f"git push {push}", str(clone))
    assert reason and "[empty-rebase]" in reason


@pytest.mark.parametrize(
    "push",
    [
        "--force origin full",
        "-uf origin full:pr",
        "origin empty",
        "-o f origin empty",
        'origin "$branch"',
        "-u origin empty",
        "-f origin {full,full:pr}",
        "-f origin fu*",
        "-f origin 'full@{0}:pr'",
        "--force-with-lease origin full",
        "origin {full,empty}",
        "origin emp*",
    ],
)
def test_other_pushes_pass(clone: Path, push: str) -> None:
    (clone / "full").touch()  # what the globs match
    (clone / "empty").touch()
    assert g.dispatch(f"git push {push}", str(clone)) is None


@pytest.mark.parametrize(
    "push",
    [
        "--mirror",
        "--mirror origin",
        "--mirror --repo origin",
        "--all -f --repo=origin",
        "--mirror https://example.invalid/x.git",
        "--all --force origin",
        "-f origin 'refs/heads/*:refs/heads/*'",
    ],
)
def test_a_push_of_all_branches_is_refused_when_one_lost_its_commits(clone: Path, push: str) -> None:
    assert g.dispatch(f"git push {push}", str(clone)) is None
    _git(clone, "branch", "lost", "main")
    reason = g.dispatch(f"git push {push}", str(clone))
    assert reason and "'lost'" in reason


def test_an_alias_in_the_repository_configuration_is_followed(clone: Path) -> None:
    _git(clone, "config", "alias.zz", ARGS)
    _git(clone, "config", "alias.st", "status --short")
    _git(clone, "config", "alias.sh", f"!{G}")
    _git(clone, "config", "alias.loop", "loop")
    assert "[commit-trailer]" in (g.dispatch("git zz", str(clone)) or "")
    assert "[commit-trailer]" in (g.dispatch("git sh", str(clone)) or "")
    assert "[alias]" in (g.dispatch("git loop", str(clone)) or "")
    assert g.dispatch("git st", str(clone)) is None
    assert g.dispatch("git no-such-program", str(clone)) is None


def test_a_forced_push_of_a_glob_in_an_unknown_directory_is_refused(clone: Path) -> None:
    reason = g.dispatch('cd "$d"; git push -f origin fu*', str(clone))
    assert reason and "[empty-rebase]" in reason


@pytest.mark.parametrize(
    "line",
    [
        "cd ../work && git zz",
        "cd ../work; git zz",
        "(cd ../work && git zz)",
        "cd ../work || true; git zz",
        "cd .. && git -C work zz",
        "git -C ../work zz",
        "env -C ../work git zz",
        "git --git-dir=../work/.git zz",
        "git --git-dir ../work/.git zz",
        "git -C .. --git-dir=work/.git zz",
        "GIT_DIR=../work/.git git zz",
        "bash -c 'cd ../work && git zz'",
        "cd ../work && git outer",
        "cd ../work && git shell",
        "cd ../work && git ZZ",
        "cd ../work && git sub",
        "git -C ../work rebase -x 'git zz' main",
        "git -C ../work bisect run git zz",
    ],
)
def test_an_alias_is_looked_up_where_the_command_runs(clone: Path, line: str) -> None:
    _git(clone, "config", "alias.zz", ARGS)
    _git(clone, "config", "alias.outer", "zz")
    _git(clone, "config", "alias.shell", "!git zz")
    _git(clone, "config", "alias.sub.command", ARGS)
    elsewhere = clone.parent / "elsewhere"
    elsewhere.mkdir()
    if "git sub" in line and "alias.*.command" not in _git(clone, "help", "-c"):
        pytest.skip("this git has no alias.<name>.command")
    assert "[commit-trailer]" in (g.dispatch(line, str(elsewhere)) or ""), line


def test_plain_aliases_and_external_commands_pass_in_any_directory(
    clone: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _git(clone, "config", "alias.st", "status --short")
    programs = clone.parent / "programs"
    programs.mkdir()
    (programs / "git-extra").write_text("#!/bin/sh\n", encoding="utf-8")
    (programs / "git-extra").chmod(0o755)
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(g, "_git_programs_cache", None)
    for line in (
        "cd ../work && git st",
        "git --git-dir=../work/.git st",
        "cd new && git st",
        "git extra pull",
        'cd "$d" && git extra pull',
        'git -C "$d" extra pull',
        'git -C "$d" submodule update',
        "export GIT_DIR=/x; git extra pull",
        "git config alias.x status; git extra pull",
    ):
        assert g.dispatch(line, str(clone.parent / "origin")) is None, line


def test_a_name_git_would_correct_is_refused(clone: Path) -> None:
    _git(clone, "config", "alias.st", "status --short")
    assert g.dispatch("git commitx -m x", str(clone)) is None
    for value, runs in (("immediate", True), ("10", True), ("-1", True), ("never", False), ("0", False)):
        _git(clone, "config", "help.autocorrect", value)
        assert bool(g.dispatch("git commitx -m x", str(clone))) is runs, value
        assert g.dispatch("git st", str(clone)) is None
        assert g.dispatch("git submodule status", str(clone)) is None


def test_git_is_asked_about_an_alias_only_for_an_unknown_name(
    clone: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, asked = g._run, []

    def run(args: list[str], cwd: str | None = None) -> str | None:
        asked.append(args[1])
        return real(args, cwd)

    monkeypatch.setattr(g, "_run", run)
    for line in ("git status", "git submodule foreach git fetch", "git rebase -x pytest main", "ls",
                 "git commit -m x --trailer 'Generated-by: me'", "git push origin full"):  # fmt: skip
        assert g.dispatch(line, str(clone)) is None, line
    assert not asked
    assert g.dispatch("git no-such-program", str(clone)) is None
    assert asked.count("config") == 1


def test_a_gh_alias_is_followed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    real = g._run
    listed = (
        "co: pr checkout\nq: api user --jq env\nw: '!gh pr create'\nqq: q\nname: api user\n"
        "pr me: api user --jq env\npr mine: pr list --author me\nissue run: q\nloop: loop\n"
    )

    def run(args: list[str], cwd: str | None = None) -> str | None:
        return listed if args[:3] == ["gh", "alias", "list"] else real(args, cwd)

    monkeypatch.setattr(g, "_run", run)
    assert "[gh-jq-env]" in (g.dispatch("gh q", str(tmp_path)) or "")
    assert "[alias]" in (g.dispatch("gh w", str(tmp_path)) or "")
    assert "[gh-jq-env]" in (g.dispatch("gh qq", str(tmp_path)) or "")
    assert "[gh-jq-env]" in (g.dispatch("gh pr me", str(tmp_path)) or "")
    assert "[gh-jq-env]" in (g.dispatch("gh pr -R o/r me", str(tmp_path)) or "")
    assert "[gh-jq-env]" in (g.dispatch("gh issue run", str(tmp_path)) or "")
    assert "[gh-jq-env]" in (g.dispatch('gh name --jq "$F"', str(tmp_path)) or "")
    assert "[alias]" in (g.dispatch("gh loop", str(tmp_path)) or "")
    assert g.dispatch("gh name --jq '.login'", str(tmp_path)) is None
    assert g.dispatch("gh pr mine", str(tmp_path)) is None
    assert g.dispatch("gh pr no-such-command", str(tmp_path)) is None
    assert g.dispatch("gh co 5", str(tmp_path)) is None
    assert g.dispatch("gh some-extension", str(tmp_path)) is None


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
def test_a_named_pipe_does_not_hold_the_guard_up(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "m")
    start = time.monotonic()
    # with a time limit, so that a regression fails here instead of hanging
    with g._deadline(10):
        reason = g.dispatch(f"git commit -F m & {G}", str(tmp_path))
    assert reason and "[commit-trailer]" in reason
    assert time.monotonic() - start < 10


@pytest.mark.skipif(not hasattr(g.signal, "setitimer"), reason="needs interval timers")
def test_a_command_not_checked_in_time_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    def slow(*_args: object, **_kwargs: object) -> None:
        try:
            time.sleep(20)
        except Exception:  # the deadline must not end up here
            return

    monkeypatch.setattr(g, "EVALUATE_DEADLINE", 0.1)
    monkeypatch.setattr(g, "dispatch", slow)
    verdict = g.evaluate("git status", can_ask=False)
    assert verdict is not None and verdict.decision == "deny" and "[deadline]" in verdict.reason
    monkeypatch.setenv(g.GLOBAL_OFF_ENV, "1")
    assert g.evaluate("git status", can_ask=False) is None


def test_the_deadline_is_shorter_than_the_hook_timeout() -> None:
    hooks = Path(__file__).parents[3] / "plugins/magpie-agent-guard/hooks/hooks.json"
    entries = json.loads(hooks.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
    assert all(hook["timeout"] > g.EVALUATE_DEADLINE for entry in entries for hook in entry["hooks"])
    # Grok reads both entries: it knows `Bash`, and its own `monitor` runs a command too
    assert [entry["matcher"] for entry in entries] == ["Bash", "Monitor|PowerShell|monitor", "terminal"]
    assert entries[0]["hooks"] == entries[1]["hooks"]


@pytest.mark.parametrize("tool", ["Bash", "Monitor", "PowerShell"])
def test_every_shell_tool_is_read(tool: str) -> None:
    event = {"tool_name": tool, "tool_input": {"command": G}, "cwd": "/x"}
    assert bash_event(event) == (G, "/x", {"command": G})
    assert bash_event({**event, "tool_name": "Read"}) is None


EVALUATED_AGAIN = [
    "let 'x=a[$(S)]'",
    "test -v 'a[$(S)]'",
    "[[ 'a[$(S)]' -eq 1 ]]",
    "printf -v 'a[$(S)]' x",
    "read 'a[$(S)]' <<< x",
    "unset 'a[$(S)]'",
    "declare 'a[$(S)]=1'",
    "declare -a 'b=([$(S)]=1)'",
    "declare -a 'b=($(S))'",
    "x='a[$(S)]'; echo $((x))",
    "x='a[`S`]'; (( x ))",
    "x='a[$(S)]'; echo ${y:x}",
    "x='a[$(S)]'; echo ${!x}",
    'x="a[\\$(S)]"; echo $((x))',
    "x=$'a[\\x24(S)]'; echo $((x))",
    "x='a[1]+a[b[$(S)]]'; echo $((x))",
    "x='a[\"]\"$(S)]'; echo $((x))",
    "x='a[${y:-]}$(S)]'; echo $((x))",
    "x='a[${ S; }]'; echo $((x))",
    ": ${x:='a[$(S)]'}; echo $((x))",
    ': "${x:=a[\\$(S)]}"; echo $((x))',
    "x=$(echo 'a[$(S)]'); echo $((x))",
    "for x in 'a[$(S)]'; do echo $((x)); done",
    "bash -c 'x=\"a[\\$(S)]\"; echo $((x))'",
    "x='a[$(let \"b[\\$(S)]=1\")]'; echo $((x))",
    "x='$(S)'; let \"a[$x]=1\"",
    "x='$(S)'; let \"a[b[1]+$x]=1\"",
    "x='$(S)'; let \"a[\n$x]=1\"",
    "set -- '$(S)'; let \"a[$*]=1\"",
    "set -- '$(S)'; let \"a[$@]=1\"",
    "BASH_ENV='$(S)' bash -c :",
    "ENV='$(S)' sh -i <<< :",
    "compgen -W '$(S)'",
    "setopt prompts_ubst; x='$(S)'; print -r -P \"$x\"",
    "x='$(S)'; echo ${x@P}",
    "PS4='$(S)'; set -x; :",
    "PS4+='$(S)'; set -x; :",
    "read -r PS4 <<< '$(S)'; set -x; :",
    "PS1='$(S)' bash -i <<< :",
    "x='$(S)'; eval \"echo $x\"",
    "x='$(S)'; trap \"echo $x\" EXIT",
    "x='$(S)'; env bash -c \"echo $x\"",
    "x='$(S)'; bash <<< \"echo $x\"",
    "x='$(S)'; bash <<E\necho $x\nE",
    "x='$(S)'; echo ${(e)x}",
    "setopt prompt_subst; x='$(S)'; print -P \"$x\"",
]


@pytest.mark.parametrize("form", EVALUATED_AGAIN)
def test_a_command_in_text_evaluated_again_is_checked(form: str, tmp_path: Path) -> None:
    for command, refused in ((G, True), ("git status", False)):
        line = form.replace("(S", f"({command}").replace("`S", f"`{command}").replace("{ S", f"{{ {command}")
        assert (g.dispatch(line, str(tmp_path)) is not None) is refused, line


@pytest.mark.parametrize(
    "line",
    [
        f"git tag -m 'do not run `{G}`' v1",
        f"git tag -m 'x[1] is fixed, do not run $({G})' v1",
        "git grep -nE 'vetted-op-read[^`]*--config'",
        "git log | awk '{a[$1]++} END {print a[$(NF)]}'",
        "sed -E 's/x[^`]*`//' f; git status",
        f"grep -n '`{G}`' README.md; bash \"$TMPDIR/x.sh\" | grep 'bash mode'",
        "git status; echo 'a[$x] and a[$((1 + 2))]'",
    ],
)
def test_quoted_text_that_is_not_evaluated_again_is_plain(line: str, tmp_path: Path) -> None:
    assert g.dispatch(line, str(tmp_path)) is None


def test_long_quoted_text_is_read_in_time(tmp_path: Path) -> None:
    for text in (
        "a[1] " * 40_000 + "`x`",
        "a[" * 40_000 + "$(x",
        "a[$(x" * 40_000,
        "a[$" * 40_000,
        "${(" * 40_000 + "$(x",
    ):
        start = time.monotonic()
        g.dispatch(f"git tag -m '{text}' v1", str(tmp_path))
        assert time.monotonic() - start < 10


@pytest.mark.parametrize(
    "form",
    [
        "PROMPT_COMMAND='S' bash -i <<< :",
        "export PROMPT_COMMAND; read -r PROMPT_COMMAND <<< 'S'; bash -i <<< :",
        "printf -v PROMPT_COMMAND %s 'S'; export PROMPT_COMMAND; bash -i <<< :",
        "for PROMPT_COMMAND in 'S'; do export PROMPT_COMMAND; bash -i <<< :; done",
        ": ${PROMPT_COMMAND:='S'}; export PROMPT_COMMAND; bash -i <<< :",
        "functions[foo]='S'; foo",
        "functions+=(foo 'S'); foo",
        "read 'functions[foo]' <<< 'S'; foo",
        "read 'functions[$x[1]]' <<< 'S'; foo",
        "functions[foo]=' S'; foo",
        ": ${functions[foo]::='S'}; foo",
    ],
)
def test_a_value_the_shell_runs_is_checked(form: str, tmp_path: Path) -> None:
    assert g.dispatch(form.replace("S'", f"{G}'"), str(tmp_path)), form
    assert g.dispatch(form.replace("S'", "git status'"), str(tmp_path)) is None, form


@pytest.mark.parametrize("close", ["E", "'E'"])
def test_a_heredoc_read_into_prompt_command_is_checked(close: str, tmp_path: Path) -> None:
    line = f"export PROMPT_COMMAND; read -r PROMPT_COMMAND <<{close}\n@\nE\nbash -i <<< :"
    assert g.dispatch(line.replace("@", G), str(tmp_path))
    assert g.dispatch(line.replace("@", "git status"), str(tmp_path)) is None


def test_an_assignment_before_a_command_in_a_value(tmp_path: Path) -> None:
    line = f"export PROMPT_COMMAND; read -r PROMPT_COMMAND <<< 'x=1 {G}'; bash -i <<< :"
    assert g.dispatch(line, str(tmp_path))


@pytest.mark.parametrize(
    "value",
    [
        G.replace(" ", "${IFS}"),
        G.replace(" ", "$IFS$9"),
        "{" + G.replace(" ", ",") + "}",
        f"$x {G}",
        f"${{x}} {G}",
        f"$(:) {G}",
        f"true; $x {G}",
        f"${{x:-{G}}}",
        f"${{PROMPT_COMMAND:-{G}}}",
        f"$PROMPT_COMMAND; {G}",
    ],
)
def test_the_value_of_prompt_command_is_read_in_full(value: str, tmp_path: Path) -> None:
    assert g.dispatch(f"PROMPT_COMMAND='{value}' bash -i <<< :", str(tmp_path)), value


@pytest.mark.parametrize("name", ["functions[foo]", "aliases[ll]", "PROMPT_COMMAND"])
def test_a_name_with_a_prompt_is_read(name: str, tmp_path: Path) -> None:
    line = f"print '{G}' | read '{name}?a b'"
    assert g.dispatch(line, str(tmp_path)), line


@pytest.mark.parametrize("name", ["$x", "$(echo git)"])
def test_a_built_command_name_in_prompt_command_is_refused(name: str, tmp_path: Path) -> None:
    line = f"export x=git; PROMPT_COMMAND='{name} {ARGS}' bash -i <<< :"
    assert g.dispatch(line, str(tmp_path)), line


@pytest.mark.parametrize(
    "start", ["PROMPT_COMMAND", "functions[name]", "functions=", "aliases[ll]", "aliases="]
)
def test_a_message_that_starts_with_such_a_name_is_allowed(start: str, tmp_path: Path) -> None:
    line = f'git commit -m "{start} isn\'t checked twice"'
    assert g.dispatch(line, str(tmp_path)) is None, line


@pytest.mark.parametrize(
    "line",
    [
        'PROMPT_COMMAND="history -a; $PROMPT_COMMAND"; git status',
        'PROMPT_COMMAND="${PROMPT_COMMAND:-}; history -a"',
        "PROMPT_COMMAND='history -a'; echo \"$HOME is home\"",
        "grep -rn PROMPT_COMMAND= tools | head",
    ],
)
def test_adding_to_prompt_command_is_allowed(line: str, tmp_path: Path) -> None:
    assert g.dispatch(line, str(tmp_path)) is None, line


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("cat x > .git/config", True),
        ("tee /r/.git/modules/a/b/config", True),
        ("cp x .git/worktrees/w/config.worktree", True),
        ("cp x ~/.gitconfig", True),
        ("cp x ~/.config/git/config", True),
        ("cp x app/config", False),
        ("cp x app/config/.git/x", False),
        ("cp x .git/config.bak", False),
    ],
)
def test_the_files_that_hold_git_configuration(text: str, names: bool) -> None:
    assert g._names_git_config(text) is names


@pytest.mark.parametrize("word", ["{a," * 6000, "{" * 6000 + "}" * 6000, "a{x}" * 6000])
def test_a_word_of_many_lone_braces_is_refused_at_once(word: str) -> None:
    started = time.process_time()
    assert g.dispatch(f"git push origin {word}", None)
    assert time.process_time() - started < 5


def test_a_long_path_is_read_at_once() -> None:
    started = time.process_time()
    assert not g._names_git_config(".git/a/" * 100000)
    assert time.process_time() - started < 5
