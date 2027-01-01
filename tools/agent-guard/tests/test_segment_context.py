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

"""Per-segment context: the directory each segment runs in and whether its
repository may be redirected (``split_segments``, ``GuardContext``)."""

import os

import pytest

import agent_guard

# Directories the commands below `cd` into, under a temporary root `{R}`: a
# `cd` to a directory that does not exist fails, so the tracking reads the
# file system. The lines start in `{R}/w`, where `l` is a symlink to `x/y`.
TREE = ("w/sub", "w/x/y", "w/x/+0", "w/a", "w/b", "w/child", "w/.hidden", "abs", "child", "up", "tracker")


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    base = tmp_path_factory.mktemp("tree")
    for rel in TREE:
        (base / rel).mkdir(parents=True)
    (base / "w" / "README.md").write_text("x\n", encoding="utf-8")
    (base / "w" / "l").symlink_to(base / "w" / "x" / "y")
    return os.path.realpath(base)


@pytest.fixture(autouse=True)
def _clear_env(monkeypatch):
    # the shell's inherited variables: see conftest's `_shell_environment`
    for name in ("MAGPIE_GUARD_OFF", "MAGPIE_GUARD_DIRS"):
        monkeypatch.delenv(name, raising=False)


def start(root):
    return os.path.join(root, "w")


def last(command, cwd):
    """The last ``git`` / ``gh`` segment of ``command``."""
    segments = [s for s in agent_guard.split_segments(command, cwd=cwd) if s.argv[:1] in (["git"], ["gh"])]
    assert segments, command
    return segments[-1]


def path(root, *parts):
    return os.path.normpath(os.path.join(root, *parts))


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("gh pr view", "w"),
        ("cd sub && gh pr view", "w/sub"),
        ("cd sub; gh pr view", "w/sub"),
        ("cd sub\ngh pr view", "w/sub"),
        ("cd {R}/abs; gh pr view", "abs"),
        ("cd ..; gh pr view", ""),
        ("cd a/../b && git status", "w/b"),
        ("cd ./child && gh pr view", "w/child"),
        # a subshell starts where its parent is and leaves it there
        ("(cd x; gh pr view)", "w/x"),
        ("(cd x); gh pr view", "w"),
        ("cd x && (cd y; true); gh pr view", "w/x"),
        ("gh pr view $(cd x; pwd)", "w"),
        ("bash -c 'cd x && gh pr view'", "w/x"),
        ("cd x && bash -c 'gh pr view'", "w/x"),
        ("env -C sub gh pr view", "w/sub"),
        ("env --chdir={R}/abs gh pr view", "abs"),
        # `chdir()` takes a `..` after a symlink physically, as does a `cd`
        # made physical by an option the tracking cannot see (a snapshot)
        ("cd x/y/.. && gh pr view", "w/x"),
        ("cd l && gh pr view", "w/l"),
        ("cd l/.. && gh pr view", None),
        ("cd l && cd .. && gh pr view", None),
        ("env -C x/y/.. gh pr view", "w/x"),
        ("env -C l/.. gh pr view", None),
        ("env -C {R}/w/l/.. gh pr view", None),
        ("cd l && env -C .. gh pr view", None),
        ("env -C missing/.. gh pr view", None),
        # an earlier command may have replaced a directory with a symlink
        ("git fetch; env -C x/y/.. gh pr view", None),
        # a `cd` inside an `&&` chain moves what the chain still joins: it runs
        # only if the `cd` did
        ("true && cd x && gh pr view", "w/x"),
        ("git fetch && cd ../child && gh pr view", "child"),
        ("(true) && cd x && gh pr view", "w/x"),
        ("if true; then true; fi && cd x && gh pr view", "w/x"),
        ("true && cd x && gh pr view | cat", "w/x"),
        ("true; cd x; gh pr view", "w/x"),
        # a `cd` that may not run: after an `||`, or past the end of its chain
        ("true && cd x; gh pr view", None),
        ("true && cd x\ngh pr view", None),
        ("true && cd x && true || gh pr view", None),
        ("true || cd x && gh pr view", None),
        ("(false) || cd x && gh pr view", None),
        ("false || cd x; gh pr view", None),
        ("cd {R}/up || cd {R}/tracker; gh pr view", None),
        ("test -d /nope && cd {R}/tracker; git commit -m x", None),
        ("if true; then cd x; fi; gh pr view", None),
        ("if true; then :; else cd x; fi; git status", None),
        ("while false; do cd x; done; gh pr view", None),
        ("for d in a; do cd x; done; gh pr view", None),
        ("case a in a) cd x;; esac; gh pr view", None),
        ("{ cd x; }; gh pr view", None),
        ("false && { true; cd x; }; gh pr view", None),
        ("true && cd x && { true || true; }; gh pr view", None),
        # a `cd` that may fail: what an `||` runs, runs where it failed
        ("cd x || exit 1; gh pr view", None),
        ("cd x || gh pr view", None),
        ("cd x || true; gh pr view", None),
        # a `cd` to a directory that does not exist, or to a file, fails
        ("cd missing; gh pr view", None),
        ("cd missing && gh pr view", None),
        ("cd README.md; gh pr view", None),
        ("cd sub/missing\ngh pr view", None),
        # a `cd` in a pipeline or the background runs in a subshell
        ("cd x | cat; gh pr view", None),
        ("echo x | cd x; gh pr view", None),
        ("echo x | { true; cd x; }; gh pr view", None),
        ("sleep 1 & cd x | cat; gh pr view", None),
        # a lone command before a `&` runs in the background; of a longer
        # and-or list, bash backgrounds all of it, zsh runs the first command
        # in the shell itself
        ("cd x & gh pr view", "w"),
        ("cd x && true & gh pr view", None),
        ("cd x && { true; true; } & gh pr view", None),
        ("cd x || true & gh pr view", None),
        ("cd x && true | true & gh pr view", None),
        ("cd x && gh pr view &\nwait\ngh pr view", None),
        ("cd x && true &| gh pr view", None),
        ("(cd x) && true & gh pr view", "w"),
        ("cd x && gh pr view &", "w/x"),
        # the operator after a subshell or group reaches its shell before a
        # subshell, group or substitution that follows it opens
        ("false && cd x && (true); (gh pr view)", None),
        ("false && cd x && (true); { gh pr view; }", None),
        ("false && cd x && (true); echo $(gh pr view)", None),
        ('false && cd x && (true); echo "$(gh pr view)"', None),
        ("false && cd x && { true; }; (gh pr view)", None),
        ("cd x && (true) & (gh pr view)", None),
        ("cd x || (true); (false) & if true; then gh pr view; fi", None),
        ("cd x; (true) && (gh pr view)", "w/x"),
        # an earlier command may have removed the directory since the hook
        # looked: the `cd` holds only for what its `&&` chain still joins
        ("rm -rf ./x; cd ./x; gh pr view", None),
        ("mv {R}/abs {R}/abs2; cd {R}/abs; gh pr view", None),
        ("rm -rf ./x; cd ./x && gh pr view", "w/x"),
        # a `cd` the tracking cannot read
        ("cd $X && gh pr view", None),
        ('cd "$(mktemp -d)" && gh pr view', None),
        ("cd ~nobody/x && gh pr view", None),
        ("cd x* && gh pr view", None),
        ("cd && gh pr view", None),
        ("cd -; gh pr view", None),
        # zsh's directory stack
        ("cd x; cd +0; gh pr view", None),
        ("cd x; cd -1; gh pr view", None),
        # POSIX leaves a leading `//` to the shell
        ("cd //; gh pr view", None),
        ("cd -P x; gh pr view", None),
        ("cd x unused extra; gh pr view", None),
        ("builtin cd x; gh pr view", None),
        ("command cd x; gh pr view", None),
        ("HOME=/h cd; gh pr view", None),
        # commands that may move the shell themselves
        ("pushd x; gh pr view", None),
        ("pushd {R}/abs && popd && gh pr view", None),
        ("eval 'cd x'; gh pr view", None),
        ("source env.sh; gh pr view", None),
        (". env.sh && gh pr view", None),
        ("alias cd=pushd; gh pr view", None),
        ("chdir x; gh pr view", None),
        ("cd a; chdir ../b; gh pr view", None),
        ("chdir {R}/abs && gh pr view", None),
        ("cd a; builtin chdir ../b; gh pr view", None),
        # and everything after a command that runs code the tracking does not
        # read: it may redefine `cd` or make it physical
        ("eval true; cd {R}/abs && gh pr view", None),
        ("builtin eval true && cd {R}/abs && gh pr view", None),
        ("source env.sh && cd {R}/abs && gh pr view", None),
        (". env.sh && cd {R}/abs && gh pr view", None),
        ("alias x=y && cd {R}/abs && gh pr view", None),
        ("eval true; env -C {R}/abs gh pr view", None),
        ("cd() { builtin cd /; }; cd {R}/abs && gh pr view", None),
        ("function cd { builtin cd /; }; cd {R}/abs && gh pr view", None),
        ("noglob setopt chaselinks && cd {R}/abs && gh pr view", None),
        ("nocorrect setopt chaselinks && cd {R}/abs && gh pr view", None),
        ("- setopt chaselinks && cd {R}/abs && gh pr view", None),
        ("repeat 1 setopt chaselinks && cd {R}/abs && gh pr view", None),
        # zsh's precommand modifiers run the `cd` in the shell
        ("cd x; noglob cd ../a; gh pr view", None),
        ("cd x; nocorrect cd ../a; gh pr view", None),
        ("cd x; - cd ../a; gh pr view", None),
        ("cd x; repeat 1 cd ../a; gh pr view", None),
        ("f() { :; }; gh pr view", None),
        ("function f { :; }; gh pr view", None),
        # every way to write a definition: spaced, as `declare -f` prints it,
        # zsh's several names at once, and zsh's function table
        ("cd () { builtin cd /; }; cd {R}/abs && gh pr view", None),
        ("cd( ) { builtin cd /; }; cd {R}/abs && gh pr view", None),
        ("cd (\\\n) { builtin cd /; }; cd {R}/abs && gh pr view", None),
        ("cd ( \\\n ) { builtin cd /; }; cd {R}/abs && gh pr view", None),
        ("f (\t\\\n\t) { cd /; }\ncd {R}/abs && f && gh pr view", None),
        ("f () { cd /; }\ncd {R}/abs && f && gh pr view", None),
        ("x cd () { builtin cd /; }; cd {R}/abs && gh pr view", None),
        ("f g () { cd /; }; cd {R}/abs && g && gh pr view", None),
        ('functions[cd]="builtin cd /"; cd {R}/abs && gh pr view', None),
        ('functions+=( cd "builtin cd /" ); cd {R}/abs && gh pr view', None),
        ('x=1 functions[cd]="builtin cd /"; cd {R}/abs && gh pr view', None),
        ('functions=( cd "builtin cd /" ); cd {R}/abs && gh pr view', None),
        ('dis_functions[cd]="builtin cd /"; cd {R}/abs && gh pr view', None),
        ('set -A functions cd "builtin cd /"; cd {R}/abs && gh pr view', None),
        ('typeset functions[cd]="builtin cd /"; cd {R}/abs && gh pr view', None),
        (': ${functions[cd]::="builtin cd /"}; cd {R}/abs && gh pr view', None),
        ("(( functions[cd] = 0 )); cd {R}/abs && gh pr view", None),
        ("n=functions; : ${(P)n::=x}; cd {R}/abs && gh pr view", None),
        ("functions -c pwd cd; cd {R}/abs && gh pr view", None),
        ("fpath=(./fn $fpath); autoload -Uz cd; cd {R}/abs && gh pr view", None),
        ("zmodload ./cd; cd {R}/abs && gh pr view", None),
        ("let 'functions[cd]=1'; cd {R}/abs && gh pr view", None),
        ("read -A functions </dev/null; cd {R}/abs && gh pr view", None),
        # deny by default: any command off the allow-list that names the
        # table, an option letter before it included, or that holds an
        # expansion that may build its name
        ("printf -v 'functions[cd]' '%s' 'builtin cd /'; cd {R}/abs && gh pr view", None),
        ("printf -v 'functions[cd]' -- 'builtin cd /'; cd {R}/abs && gh pr view", None),
        ("zstyle :x y 'builtin cd /'; zstyle -s :x y 'functions[cd]'; cd {R}/abs && gh pr view", None),
        ("zstyle :x y cd 'builtin cd /'; zstyle -a :x y functions; cd {R}/abs && gh pr view", None),
        ("zformat -f 'functions[cd]' 'builtin cd /'; cd {R}/abs && gh pr view", None),
        ("print -v'functions[cd]' 'builtin cd /'; cd {R}/abs && gh pr view", None),
        ("read \"${x}[cd]\" <<< 'builtin cd /'; cd {R}/abs && gh pr view", None),
        ("printf -v \"${x}[cd]\" 'builtin cd /'; cd {R}/abs && gh pr view", None),
        ("printf -v `cat name`[cd] 'builtin cd /'; cd {R}/abs && gh pr view", None),
        ("rg -n functions src; cd {R}/abs && gh pr view", None),
        # a name a brace, glob or `~` builds, as written
        ("zstyle :x y 'builtin cd /'; zstyle -s :x y {fun,}ctions'[cd]'; cd {R}/abs && gh pr view", None),
        ("zstyle :x y 'builtin cd /'; zstyle -s :x y {fun,xx}ctions'[cd]'; cd {R}/abs && gh pr view", None),
        ("zstyle :x y 'builtin cd /'; zstyle -s :x y func?ions\\[cd\\] x; cd {R}/abs && gh pr view", None),
        ("zstyle :x y 'builtin cd /'; zstyle -s :x y f*s\\[cd\\] x; cd {R}/abs && gh pr view", None),
        ("zstyle :x y cd 'builtin cd /'; zstyle -a :x y f*ns; cd {R}/abs && gh pr view", None),
        ("zstyle :x y 'builtin cd /'; zstyle -s :x y ~t'[cd]'; cd {R}/abs && gh pr view", None),
        # not where the glob or brace is quoted or escaped, or the command
        # is on the allow-list
        ("zstyle -s :x y 'f*ns' \\{a,b\\}; cd {R}/abs && gh pr view", "abs"),
        ("ls *.md {a,b}; cd {R}/abs && gh pr view", "abs"),
        # a word that only mentions the table, or an empty subshell, defines nothing
        ("git commit -m 'helper functions'; cd {R}/abs && gh pr view", "abs"),
        ("git commit -m functions; cd {R}/abs && gh pr view", "abs"),
        ("git commit -m 'x functions=y'; cd {R}/abs && gh pr view", "abs"),
        ("git commit -m 'see ${(P)name}'; cd {R}/abs && gh pr view", "abs"),
        ("git grep functions; cd {R}/abs && gh pr view", "abs"),
        ("git add functions.py functions; cd {R}/abs && gh pr view", "abs"),
        ('[[ "$x" == y ]] && echo "$x" && cat "$f" && cd {R}/abs && gh pr view', "abs"),
        ("echo 'functions[cd]=y'; cd {R}/abs && gh pr view", "abs"),
        (
            "git commit -m \"$(cat <<'EOF'\nRefactor functions\n\nfunctions[cd] cleanup\nEOF\n)\"\ncd {R}/abs && gh pr view",
            "abs",
        ),
        ("( ); cd {R}/abs && gh pr view", "abs"),
        # Deny by default: a command word or wrapper the shell may expand into
        # another command (`cd`, `pushd`, `eval`, `builtin`) untracks from its
        # command on, as does a quoted or escaped one
        ("x=cd; cd {R}/abs && $x / && gh pr view", None),
        ("cd {R}/abs && ${X:-cd} / && gh pr view", None),
        ("cd {R}/abs && $(echo cd) / && gh pr view", None),
        ("cd {R}/abs && `echo cd` / && gh pr view", None),
        ('cd {R}/abs && "$x" / && gh pr view', None),
        ("cd {R}/abs && {cd,} / && gh pr view", None),
        ("cd {R}/abs && 'cd' / && gh pr view", None),
        ("cd {R}/abs && c\\d / && gh pr view", None),
        ("cd {R}/abs; ${X:-pushd} / >/dev/null; gh pr view", None),
        ('x=eval; cd {R}/abs && $x "cd /" && gh pr view', None),
        ("x=builtin; cd {R}/abs && $x cd / && gh pr view", None),
        ("cd {R}/abs && command $x / && gh pr view", None),
        ("cd {R}/abs && env $x / && gh pr view", None),
        ("cd {R}/abs && '[' -d / ] && gh pr view", None),
        # a quoted reserved word is a command name, here a function's
        ("'!' () { cd /; }; eval 'cd {R}/abs; \\! ; gh pr view'", None),
        ("function '!' { cd /; }; eval 'cd {R}/abs; \\!; gh pr view'", None),
        ("'if' () { cd /; }; eval 'cd {R}/abs; \\if; gh pr view'", None),
        ("'!' true; cd {R}/abs && gh pr view", None),
        # bash and zsh run a function whose name holds a `/`, `~/` words
        # included: its definition untracks the rest of the line
        ("function ~/bin/tool { cd /; }; cd {R}/abs && ~/bin/tool && gh pr view", None),
        ("~/bin/tool() { cd /; }; cd {R}/abs && ~/bin/tool && gh pr view", None),
        ("function {R}/bin/tool { cd /; }; cd {R}/abs && {R}/bin/tool && gh pr view", None),
        ("'/x'() { cd /; }; cd {R}/abs && /x && gh pr view", None),
        ("./x() { cd /; }; cd {R}/abs && ./x && gh pr view", None),
        ("a/b() { cd /; }; cd {R}/abs && a/b && gh pr view", None),
        ("functions[{R}/bin/tool]='cd /'; cd {R}/abs && ~/bin/tool && gh pr view", None),
        ("functions+=([{R}/bin/tool]='cd /'); cd {R}/abs && ~/bin/tool && gh pr view", None),
        # an expansion that may assign or run code in this shell, as its
        # command's words are expanded: zsh's `$~` glob qualifiers, `(e)`,
        # `::=`, bash's `:=`, and arithmetic that may assign
        ('a="a(e:builtin cd /:)"; : $~a; gh pr view', None),
        ("cd {R}/abs && gh pr view $~a", None),
        ("cd {R}/abs && gh pr view ${~a}", None),
        ("cd {R}/abs && gh pr view ${(e)a}", None),
        (": ${(e)${:-$x$y}}; cd {R}/abs && gh pr view", None),
        ("cd {R}/abs; : ${PWD::=/}; gh pr view", None),
        ("cd {R}/abs; : ${X:=1}; gh pr view", None),
        ("cd {R}/abs; x='y=1'; (( x )); gh pr view", None),
        ("cd {R}/abs; echo $((x+1)); gh pr view", None),
        ("cd {R}/abs; echo $[x=1]; gh pr view", None),
        ("cd {R}/abs; cat <<EOF\n${X:=1}\nEOF\ngh pr view", None),
        # an unquoted body is expanded as its command starts
        ("cd {R}/abs; gh pr comment 1 -F - <<EOF\n${X=1}\nEOF", None),
        ("cd {R}/abs; gh pr comment 1 -F - <<EOF\n${X=1}$(true)\nEOF", None),
        ("cd {R}/abs && echo $a[x] && gh pr view", None),
        # zsh builtins that read an argument as arithmetic
        ("x=1; shift x; cd {R}/abs && gh pr view", None),
        ("cd {R}/abs && return x && gh pr view", None),
        ("printf '%d' x; cd {R}/abs && gh pr view", None),
        ("print -f '%d' x; cd {R}/abs && gh pr view", None),
        ('printf "$fmt" x; cd {R}/abs && gh pr view', None),
        ("[[ x -eq 1 ]] && cd {R}/abs && gh pr view", None),
        ("test -t x; cd {R}/abs && gh pr view", None),
        ("[ -t x ]; cd {R}/abs && gh pr view", None),
        # `-v` evaluates an array subscript (bash 4.2 and later, zsh)
        ("[ -v 'a[CDPATH=5]' ]; cd {R}/abs && gh pr view", None),
        ("test -v 'a[CDPATH=5]'; cd {R}/abs && gh pr view", None),
        ("cd {R}/abs; echo $((1<<2)); gh pr view", None),
        ("cd {R}/abs; echo $((0x10)); gh pr view", None),
        ("typeset -i q=x; cd {R}/abs && gh pr view", None),
        ("export q[x]=1; cd {R}/abs && gh pr view", None),
        ("integer q; cd {R}/abs && gh pr view", None),
        ("let q=1; cd {R}/abs && gh pr view", None),
        # literal numbers and other formats keep it
        ("cd sub && shift 2 && printf '%s\\n' x && [[ 1 -eq 1 ]] && test -t 1 && gh pr view", "w/sub"),
        ("export -f g; typeset -r q=1; cd ./sub && gh pr view", "w/sub"),
        # `test` and `[` compare integers without arithmetic
        ('cd {R}/abs && [ "$n" -gt 0 ] && gh pr view', "abs"),
        ('test "$n" -eq 0; cd {R}/abs && gh pr view', "abs"),
        # plain words, parameters and substitutions keep the line known
        ("[ -d sub ] && cd sub && gh pr view", "w/sub"),
        ("[[ -d sub ]] && cd ./sub && gh pr view", "w/sub"),
        ('cd sub && gh pr view "$N" $N ${N} "${N}" $1 $? ${#N} $(echo 1) `echo 1`', "w/sub"),
        ("cd sub && echo $((1 + 2)) && gh pr view", "w/sub"),
        ("cd sub && x=$(git rev-parse HEAD) && n=$(( 1 + 2 )) && y=*.md && gh pr view", "w/sub"),
        ("cd sub && /usr/bin/env git status && gh pr view", "w/sub"),
        # a `~/` command word is a file under $HOME the shell executes: the
        # vetted-ops launcher runs, and is followed, where its shell is
        ("cd sub && ~/bin/tool status && gh pr view", "w/sub"),
        # but not another tilde form, which zsh may resolve through its
        # named directories or the directory stack
        ("cd {R}/abs && ~+/tool && gh pr view", None),
        ("cd {R}/abs && ~-/tool && gh pr view", None),
        ("cd {R}/abs && ~cd/tool && gh pr view", None),
        ("cd {R}/abs && ~ && gh pr view", None),
        # a pipeline ends with its list; a newline after `|`, `&&` or `||`
        # continues it
        ("gh pr view 1 | jq x\ncd {R}/abs && gh pr view", "abs"),
        ("true |\ncd {R}/abs && gh pr view", None),
        ("cd sub &&\ngh pr view", "w/sub"),
        ("false &&\ncd {R}/abs; gh pr view", None),
        ("false && cd {R}/abs && (true)\n(gh pr view)", None),
        # commands that change how every later command or `cd` runs
        ("trap 'cd {R}/abs' DEBUG; gh pr view", None),
        ("trap 'cd {R}/abs' DEBUG; cd {R}/up; gh pr view", None),
        ("set -P; cd x/y/..; gh pr view", None),
        ("set -eP; cd x; gh pr view", None),
        ("set -o physical; cd x; gh pr view", None),
        # zsh's physical `cd` options, and the commands that set options
        ("set -w && cd ./x/y/.. && gh pr view", None),
        ("set -w -e && cd ./x/y/.. && gh pr view", None),
        ("set -o chaselinks && cd ./x/y/.. && gh pr view", None),
        ("set -o CHASE_LINKS && cd ./x/y/.. && gh pr view", None),
        ("set -o no_chase_dots && cd ./x/y/.. && gh pr view", None),
        ("setopt chase_links && cd ./x/y/.. && gh pr view", None),
        ("unsetopt no_chase_links && cd ./x/y/.. && gh pr view", None),
        ("emulate ksh && cd ./x && gh pr view", None),
        ("disable cd && cd ./x && gh pr view", None),
        ("set -o pipefail && cd ./x && gh pr view", "w/x"),
        ("shopt -s autocd; gh pr view", None),
        ("enable -n cd; cd x; gh pr view", None),
        ("exec 3>&1; gh pr view", None),
        ("(trap 'cd /' DEBUG); cd x; gh pr view", None),
        ("set -e; cd ./x && gh pr view", "w/x"),
        ("set -euo pipefail; cd ./x && gh pr view", "w/x"),
        # a relative `cd` CDPATH may redirect, once an earlier segment could set it
        ("CDPATH=/p; cd child; gh pr view", None),
        ("export CDPATH=/p; cd child; gh pr view", None),
        ("export CDPATH=/p; cd ./child && gh pr view", "w/child"),
        # a shell that runs a startup file before its string
        ("bash -lc 'gh pr view'", None),
        ("bash -ic 'gh pr view'", None),
        ("bash --login -c 'gh pr view'", None),
        ("bash --rcfile x -c 'gh pr view'", None),
        ("zsh -c 'gh pr view'", None),
        ("BASH_ENV=x.sh bash -c 'gh pr view'", None),
        ("export BASH_ENV=x.sh; bash -c 'gh pr view'", None),
        ("bash -eo pipefail -c 'gh pr view'", "w"),
        # a redirection in front of the shell's options hides none of them
        ("bash 2>f -lc 'gh pr view'", None),
        ("bash 2> f -ic 'gh pr view'", None),
        ("bash 2>f --rcfile x -c 'gh pr view'", None),
        ("bash 2>f -c 'gh pr view'", "w"),
        ("bash 2>f -c 'cd {R}/abs && gh pr view'", "abs"),
        # a trap's action runs where the shell is by then
        ("trap 'gh pr view' EXIT", None),
        # a runner's options may move the command, its subcommand alone does not
        ("uv run gh pr view", "w"),
        ("uv run -- gh pr view", "w"),
        ("uv run >f gh pr view", "w"),
        ("cd sub && uv run gh pr view", "w/sub"),
        ("uv run --directory x gh pr view", None),
        ("uv run --directory=x gh pr view", None),
        ("uv --directory x run gh pr view", None),
        ("poetry -C x run gh pr view", None),
        ("pnpm --dir x gh pr view", None),
        ("pnpm -C x exec gh pr view", None),
        ("npm --prefix x exec gh pr view", None),
        ("mise exec -C x -- gh pr view", None),
        ("direnv exec x gh pr view", None),
        # and the string follows no `cd` of its own then, nor where its line
        # tracks none: a function the line defined may be exported to it
        ("BASH_ENV=x.sh bash -c 'cd {R}/abs && gh pr view'", None),
        ("export X=1; bash -c 'cd {R}/abs && gh pr view'", None),
        ("cd() { builtin cd /; }; export -f cd; bash -c 'cd {R}/abs && gh pr view'", None),
        ("cd() { builtin cd /; }; declare -fx cd; sh -c 'cd {R}/abs && gh pr view'", None),
        ("eval \"cd() { builtin cd /; }; export -f cd\"; bash -c 'cd {R}/abs && gh pr view'", None),
        ("bash -c 'cd {R}/abs && gh pr view'", "abs"),
        ("eval 'cd {R}/abs && gh pr view'", "abs"),
        # an expansion in a `-c` or `eval` string as written: its value,
        # known only when the shell runs, is read as code
        ("true 'hi; cd /'; eval \"echo $_; cd {R}/abs && gh pr view\"", None),
        (": 'hi; cd /'; eval echo \"$_\"\\; cd {R}/abs \\&\\& gh pr view", None),
        ("true 'hi; cd /'; bash -c \"echo $_; cd {R}/abs && gh pr view\"", None),
        ('sh -c "echo $X; cd {R}/abs && gh pr view"', None),
        ('eval "echo `echo hi`; cd {R}/abs && gh pr view"', None),
        ("eval 'cd {R}/abs && gh pr view' \"$x\"", None),
        ('npx -c="echo $X; cd {R}/abs && gh pr view" x', None),
        ("eval \"echo '$x'; cd {R}/abs && gh pr view\"", None),
        # not where the expansion is single-quoted, escaped, an argument of
        # the shell rather than its string, or an ANSI-C string
        ("eval 'echo $x; cd {R}/abs && gh pr view'", "abs"),
        ('eval "echo \\$x; cd {R}/abs && gh pr view"', "abs"),
        ("bash -c 'cd {R}/abs && gh pr view' sh \"$x\"", "abs"),
        ("eval $'cd {R}/abs && gh pr view'", "abs"),
        # a glob, brace or tilde expansion as written: a file name may be code
        ("eval echo x*\\; cd {R}/abs \\&\\& gh pr view", None),
        ("eval echo z* '; cd {R}/abs && gh pr view'", None),
        ("command eval echo x*\\; cd {R}/abs \\&\\& gh pr view", None),
        ("eval echo x?\\; cd {R}/abs \\&\\& gh pr view", None),
        ("eval echo [x]\\; cd {R}/abs \\&\\& gh pr view", None),
        ("eval echo {a,b}\\; cd {R}/abs \\&\\& gh pr view", None),
        ('bash -c "echo "y*"; cd {R}/abs && gh pr view"', None),
        ('sh -c "echo "y*"; cd {R}/abs && gh pr view"', None),
        ("eval echo ~+ \\; cd {R}/abs \\&\\& gh pr view", None),
        ("eval echo ~- \\; cd {R}/abs \\&\\& gh pr view", None),
        ("eval echo a=~+ \\; cd {R}/abs \\&\\& gh pr view", None),
        ("eval echo a:~+ \\; cd {R}/abs \\&\\& gh pr view", None),
        ("eval echo =ls \\; cd {R}/abs \\&\\& gh pr view", None),
        # not where it is quoted or escaped, or a `~` inside a word
        ('eval "echo x*; cd {R}/abs && gh pr view"', "abs"),
        ("eval 'echo ~+ {a,b}; cd {R}/abs && gh pr view'", "abs"),
        ("eval echo x\\*\\; cd {R}/abs \\&\\& gh pr view", "abs"),
        ("eval echo a~b\\; cd {R}/abs \\&\\& gh pr view", "abs"),
        ("eval $'echo x*; cd {R}/abs && gh pr view'", "abs"),
        # a compound's redirections and heredocs expand before its body runs
        ("( cd b && gh pr view ) > ${CDPATH:=5}x", None),
        ("( cd b && gh pr view ) <<< ${CDPATH:=5}", None),
        ("( ( cd b && gh pr view ) ) > ${CDPATH:=5}x", None),
        ("echo hi | ( cd b; gh pr view ) > ${CDPATH:=5}x", None),
        ("( cd b; gh pr view ) <<E\n${CDPATH:=5}\nE", None),
        ("( cd b; gh pr view ) <<E\n$((CDPATH=5))\nE", None),
        ("( cd {R}/abs; gh pr view ) <<E\n${functions[cd]::=builtin cd /}\nE", None),
        ("{ gh pr view; } > ${X:=1}", None),
        ("for d in a; do gh pr view; done <<E\n${X:=1}\nE", None),
        ("while gh pr view; do :; done < ${X:=1}", None),
        ("if gh pr view; then :; fi > ${X:=1}", None),
        ("case a in a) gh pr view;; esac > ${X:=1}", None),
        # and a substitution there runs before the body too, though it is
        # read after it: here one that swaps `b` for a symlink
        ('( env -C b/.. gh pr view ) > "$(rm -rf b; ln -s a/c b)x"', None),
        ("( env -C b/.. gh pr view ) <<E\n$(rm -rf b; ln -s a/c b)\nE", None),
        ('{ env -C b/.. gh pr view; } > "$(rm -rf b; ln -s a/c b)x"', None),
        ('if true; then env -C b/.. gh pr view; fi > "$(rm -rf b; ln -s a/c b)x"', None),
        ('case x in x) env -C b/.. gh pr view;; esac <<< "$(rm -rf b; ln -s a/c b)"', None),
        ('while true; do env -C b/.. gh pr view; break; done 2> "$(rm -rf b; ln -s a/c b)x"', None),
        ('( ( env -C b/.. gh pr view ) ) > "$(rm -rf b; ln -s a/c b)x"', None),
        ("( env -C b/.. gh pr view ) > `rm -rf b; ln -s a/c b`x", None),
        ("while env -C b/.. gh pr view; do :; done < <(rm -rf b; ln -s a/c b)", None),
        # as an unquoted heredoc body is expanded before its own command runs
        ("env -C b/.. gh pr view <<E\n$(rm -rf b; ln -s a/c b)\nE", None),
        # a substitution on a simple command, or before the compound, is read
        # before it; a quoted body and a plain parameter run nothing
        ('env -C b/.. gh pr view > "$(rm -rf b; ln -s a/c b)x"', None),
        ('echo "$(rm -rf b; ln -s a/c b)"; env -C b/.. gh pr view', None),
        ("( env -C b/.. gh pr view ) <<'E'\n$(rm -rf b; ln -s a/c b)\nE", "w"),
        ('( env -C b/.. gh pr view ) > "$x"', "w"),
        ('( env -C b/.. gh pr view ) > "$(echo x)"', None),
        ("( cd b && gh pr view ) > out.txt", "w/b"),
        ("{ gh pr view; } > out.txt", "w"),
        ("( cd b && gh pr view ); echo > ${X:=1}", "w/b"),
        ("( cd b && gh pr view )\necho > ${X:=1}", "w/b"),
        ("cd sub && gh pr view; for d in a; do :; done > ${X:=1}", "w/sub"),
        # a closer whose opener the tracking does not read (zsh's `repeat N
        # do … done`): from the first command of its list
        ("cd sub && gh pr view; repeat 1 do :; done > ${X:=1}", None),
        ("case a in a) ( cd sub && gh pr view ) > out;; b) echo ${X:=1};; esac", "w/sub"),
        # zsh runs a body after a `[[ … ]]` condition (the short `if`,
        # `elif`, `while` and `until`), and closes a group at a sole `}`
        # anywhere, where bash reads words or refuses the line
        ("cd x; if [[ -d . ]] { cd .. }; gh pr view", None),
        ("cd x; if [[ 1 ]] cd ..; gh pr view", None),
        ("cd x; if [[ 1 ]] cd .. && true; gh pr view", None),
        ("cd x; if [[ -n x ]] cd .. || true; gh pr view", None),
        ("cd x; if [[ 1 ]] { cd .. } ; gh pr view", None),
        ("cd x; if [[ 1 ]] { cd .. }\ngh pr view", None),
        ("cd x; if [[ 1 ]] { cd ..\n}; gh pr view", None),
        ("cd x; if [[ 1 ]] {cd ..}; gh pr view", None),
        ("cd x; if [[ 1 ]] 2>/dev/null { cd .. }; gh pr view", None),
        ("cd x; if [[ 1 ]] >/dev/null cd ..; gh pr view", None),
        ("cd x; if [[ 1 ]] then cd ..; fi; gh pr view", None),
        ("cd x; if ! [[ -z x ]] { cd .. }; gh pr view", None),
        ("cd x; if [[ -z x ]] { true } elif [[ 1 ]] { cd .. }; gh pr view", None),
        ("cd x; if [[ -z x ]] { true } else { cd .. }; gh pr view", None),
        ("cd x; if [[ -n x ]] && [[ -n y ]] { cd .. }; gh pr view", None),
        ("cd x; while [[ -z $d ]] { d=1; cd .. }; gh pr view", None),
        ("cd x; until [[ -n $d ]] { d=1; cd .. }; gh pr view", None),
        # not a `[[ … ]]` followed by redirections alone, nor a `{}` word
        ("cd x; [[ -d . ]]; gh pr view", "w/x"),
        ("cd x; [[ -d . ]] 2>/dev/null; gh pr view", "w/x"),
        ("cd x; [[ -d . ]] > /dev/null; gh pr view", "w/x"),
        ("cd x; if [[ -d . ]]; then true; fi; gh pr view", "w/x"),
        ("cd x; echo {} +; gh pr view", "w/x"),
    ],
)
def test_segment_directory(root, command, expected):
    want = None if expected is None else path(root, expected)
    assert last(command.replace("{R}", root), start(root)).cwd == want


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller x pr-add-label 5 y", "w"),
        (
            "cd sub && ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller x pr-add-label 5 y",
            "w/sub",
        ),
    ],
)
def test_the_vetted_ops_launcher_runs_where_its_shell_is(root, command, expected):
    # The protected-cache launcher is how every vetted operation starts; the
    # guards reading its policy and its PR need the directory it runs in.
    (seg,) = [s for s in agent_guard.split_segments(command, cwd=start(root)) if s.argv[:1] == ["vetted-op"]]
    assert (seg.cwd, seg.repository_redirected) == (path(root, expected), False)


@pytest.mark.parametrize(
    "command",
    [
        "if [[ -d {R}/abs ]] { cd {R}/abs }; git commit -m x",
        "if [[ 1 ]] cd {R}/abs; git commit -m x",
    ],
)
def test_a_command_zsh_reads_among_words_untracks_and_redirects_the_rest(root, command):
    segment = last(command.replace("{R}", root), start(root))
    assert (segment.cwd, segment.repository_redirected) == (None, True)


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # The body is read after the line, but runs where `bash` does, not
        # after the `cd` that follows it on the line.
        ("bash <<EOF; cd {R}/up\ngh pr view\nEOF", "w"),
        ("cd x && bash <<EOF\ngh pr view\nEOF", "w/x"),
        # where the reader runs: after its own `env -C`
        ("env -C {R}/abs bash <<'EOF'\ngh pr view\nEOF", "abs"),
        # a body fed to a compound command, or to a `cat` piping it on, is read
        # by a command the tracking does not place
        ("(cd {R}/abs && bash) <<EOF\ngh pr view\nEOF", None),
        ("cat <<EOF | bash\ngh pr view\nEOF", None),
    ],
)
def test_a_heredoc_body_runs_where_its_reader_does(root, command, expected):
    want = None if expected is None else path(root, expected)
    assert last(command.replace("{R}", root), start(root)).cwd == want


def test_an_unquoted_body_is_expanded_before_its_command_starts(root):
    # The outer shell expands `$( … )` before `env -C` moves the reader, so
    # the substitution is never placed in the reader's directory. It is read
    # after the reader but runs first: the line is unknown from the reader on.
    line = f"env -C {root}/abs cat <<EOF\n$(gh pr view)\nEOF"
    expanded = next(s for s in agent_guard.split_segments(line, cwd=start(root)) if s.argv[:1] == ["gh"])
    assert (expanded.cwd, expanded.repository_redirected) == (None, True)


def test_a_relative_cd_from_an_unknown_start_stays_unknown(root):
    assert last("cd sub && gh pr view", cwd=None).cwd is None
    assert last(f"cd {root}/abs && gh pr view", cwd=None).cwd == path(root, "abs")


def test_a_home_cd_follows_the_inherited_home(root, monkeypatch):
    monkeypatch.setenv("HOME", root)
    assert last("cd ~/w/sub && gh pr view", start(root)).cwd == path(root, "w/sub")
    assert last("cd ~ && gh pr view", start(root)).cwd == root
    # an earlier segment may have changed HOME
    assert last("export HOME=/elsewhere; cd ~/w/sub; gh pr view", start(root)).cwd is None


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("cd child && gh pr view", None),
        ("cd .hidden && gh pr view", None),
        ("cd ./child && gh pr view", "w/child"),
        ("cd ../child && gh pr view", "child"),
        ("cd {R}/abs && gh pr view", "abs"),
    ],
)
def test_an_inherited_cdpath_makes_a_searched_cd_unknown(root, monkeypatch, command, expected):
    monkeypatch.setenv("CDPATH", "/p")
    want = None if expected is None else path(root, expected)
    assert last(command.replace("{R}", root), start(root)).cwd == want


# Lines as agents write them, with the directory their last `git` / `gh` runs in.
EVERYDAY_LINES = [
    ("gh pr view", "w"),
    ("cd sub && git add -A && git commit -m 'fix: x' && git push origin HEAD", "w/sub"),
    ("cd {R}/abs && gh pr create --title t --body b", "abs"),
    ("cd sub; git status; git commit -m x", "w/sub"),
    ("cd sub\ngit add -A\ngit commit -m x\ngit push", "w/sub"),
    ("git -C sub push -f origin HEAD", "w/sub"),
    ("cd sub && git log | head -5", "w/sub"),
    ("cd x/y && cd .. && git status", "w/x"),
]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        # functions hosts export that no line here calls
        ("BASH_FUNC_which%%", '() {  ( alias; declare -f ) | /usr/bin/which "$@"\n}'),
        ("BASH_FUNC_module%%", "() {  eval `/usr/bin/modulecmd bash $*`\n}"),
        ("BASH_FUNC_ml()", '() {  module ml "$@"\n}'),
        # a physical `cd` lands where the logical one does: no tracked `..`
        # follows a symlink
        ("SHELLOPTS", "braceexpand:hashall:physical"),
        ("SHELLOPTS", "braceexpand:hashall"),
    ],
)
@pytest.mark.parametrize(("command", "expected"), EVERYDAY_LINES)
def test_an_inherited_function_no_command_calls_keeps_the_line_known(
    root, monkeypatch, name, value, command, expected
):
    command = command.replace("{R}", root)
    plain = agent_guard.GuardContext(last(command, start(root)))
    assert plain.cwd == path(root, expected)
    monkeypatch.setenv(name, value)
    ctx = agent_guard.GuardContext(last(command, start(root)))
    assert (ctx.cwd, ctx.repository_redirected) == (plain.cwd, plain.repository_redirected)


def test_an_inherited_physical_cd_follows_no_dot_dot_after_a_symlink(root, monkeypatch):
    monkeypatch.setenv("SHELLOPTS", "braceexpand:hashall:physical")
    assert last("cd l && gh pr view", start(root)).cwd == path(root, "w/l")
    assert last("cd l && cd .. && gh pr view", start(root)).cwd is None
    assert last("cd l/.. && gh pr view", start(root)).cwd is None


@pytest.mark.parametrize(
    ("name", "command", "first_unknown"),
    [
        # the command word, a wrapper or what the wrapper runs
        ("cd", "git status; cd {R}/abs && gh pr view", 1),
        ("cd", "git status; builtin cd {R}/abs; gh pr view", 1),
        ("builtin", "git status; builtin cd {R}/abs; gh pr view", 1),
        ("gh", "cd {R}/abs && git status && gh pr view && git push", 1),
        ("git", "cd {R}/abs && env git status && gh pr view", 0),
        ("git", "command git status; gh pr view", 0),
        ("nice", "git status; nice git push", 1),
        ("pushd", "git status; pushd {R}/abs; gh pr view", 1),
        ("popd", "git status; popd; gh pr view", 1),
        ("f", "git status; f; cd {R}/abs && gh pr view", 1),
        ("f", "git status; echo $(f); cd {R}/abs && gh pr view", 1),
        ("f", "git status | f; cd {R}/abs && gh pr view", 1),
        # the head of a `-c` or `eval` string
        ("cd", "git status; bash -c 'cd {R}/abs && gh pr view'", 1),
        ("cd", "git status; eval 'cd {R}/abs && gh pr view'", 1),
        ("gh", "git status; bash -c 'gh pr view'", 1),
    ],
)
def test_an_inherited_function_untracks_from_its_first_call(root, monkeypatch, name, command, first_unknown):
    # bash imports `BASH_FUNC_<name>%%`, and it runs instead of the command
    monkeypatch.setenv(f"BASH_FUNC_{name}%%", "() {  builtin cd /\n}")
    segments = [
        s
        for s in agent_guard.split_segments(command.replace("{R}", root), cwd=start(root))
        if s.argv[0] in ("git", "gh")
    ]
    for seg in segments[:first_unknown]:
        assert seg.cwd is not None and seg.repository_redirected is False, command
    for seg in segments[first_unknown:]:
        assert seg.cwd is None and seg.repository_redirected is True, command


def test_an_older_bash_s_exported_function_untracks_too(root, monkeypatch):
    # patched bashes before 4.4 export `f` as `BASH_FUNC_f()`
    monkeypatch.setenv("BASH_FUNC_f()", "() {  builtin cd /\n}")
    command = f"git status; f; cd {root}/abs && gh pr view"
    first, then = (
        s for s in agent_guard.split_segments(command, cwd=start(root)) if s.argv[0] in ("git", "gh")
    )
    assert first.cwd == start(root)
    assert then.cwd is None and then.repository_redirected is True


@pytest.mark.parametrize(
    ("name", "value"),
    [
        # bash runs it for any command it does not find
        ("BASH_FUNC_command_not_found_handle%%", "() {  builtin cd /\n}"),
        # bash makes any `NAME=value` argument an assignment (`gh pr view GH_REPO=a/b`)
        ("SHELLOPTS", "braceexpand:hashall:keyword"),
    ],
)
@pytest.mark.parametrize(("command", "expected"), EVERYDAY_LINES)
def test_an_inherited_environment_may_untrack_every_line(root, monkeypatch, name, value, command, expected):
    monkeypatch.setenv(name, value)
    ctx = agent_guard.GuardContext(last(command.replace("{R}", root), start(root)))
    assert ctx.cwd is None and ctx.repository_redirected is True


@pytest.mark.parametrize(
    "untracking",
    [
        "eval x",
        "source x",
        "alias a=b",
        "trap x EXIT",
        "set -P",
        "f() { :; }",
        "function f { :; }",
        "! () { :; }",
        "'!' () { :; }",
        "\\{ () { :; }",
        "! ( )",
        "functions[cd]=x",
        "set -A functions a b",
        "$x",
        "'cd' /",
        ": ${X:=1}",
        "(( x ))",
    ],
)
def test_what_untracks_redirects_too(root, untracking):
    # a `-c` or `eval` string after it then follows no `cd` either: what
    # untracks may have defined and exported a function
    for then in ("gh pr view", "eval 'cd {R}/abs && gh pr view'", "bash -c 'cd {R}/abs && gh pr view'"):
        seg = last(f"{untracking}; {then}".replace("{R}", root), start(root))
        assert (seg.cwd, seg.repository_redirected) == (None, True), untracking


def test_an_inherited_bash_env_makes_a_shell_string_unknown(root, monkeypatch):
    monkeypatch.setenv("BASH_ENV", "/x.sh")
    seg = last("bash -c 'gh pr view'", start(root))
    assert seg.cwd is None and seg.repository_redirected is True


@pytest.mark.parametrize(
    "command",
    [
        "export GH_REPO=a/b; gh pr view",
        "GH_HOST=example.com; gh pr view",
        "GH_REPO=a/b gh pr view",
        "GIT_DIR=/x/.git git status",
        "env GIT_COMMON_DIR=/x/.git git tag v1",
        "env -i git status",
        "env -u HOME gh pr view",
        "PATH=/tmp/x:$PATH; git status",
        "declare -x GIT_DIR=../u/.git && git commit -m x",
        "readonly GIT_INDEX_FILE=x && git commit -m x",
        "builtin export GIT_DIR=x; git status",
        "printf -vGH_REPO %s a/b; gh pr view",
        "set -a; git status",
        'eval "$SETUP"; git status',
        "source ./env.sh && gh pr view",
        "if source ./env.sh; then git status; fi",
        "f() { export GIT_DIR=x; }; f; git status",
        "git remote set-url origin https://x && gh pr view",
        "git config core.worktree ../u && git status",
        "git -c core.worktree=../u add . && git status",
        "gh repo set-default a/b && gh pr view",
        "gh api repos/a/b && gh pr view",
        "echo x >> .git/config && git status",
        "printf x > .git/config && gh pr view",
        "echo $(git config core.worktree ../u) && git status",
        "echo `git config core.worktree ../u` && git status",
        "cat <(git config core.worktree ../u) && git status",
        "git diff --output=.git/config && git status",
        'gh pr comment 1 -b "${GH_REPO:=a/b}"',
        'gh pr comment 1 -b "$(git remote set-url origin u; echo x)"',
        "gh pr comment 1 --body-file >(git remote set-url origin u)",
        "bash <<EOF\ngit remote set-url origin u\nEOF\ngh pr view",
        "GH_REPO=a/b bash -c 'gh pr view'",
        "npm test; gh pr view",
        # the segment's own wrapper or git options choose the repository
        "echo '--repo other/x' | xargs gh pr edit 5 --add-label ready",
        "xargs -n1 gh pr view < prs.txt",
        "git --git-dir=/o/.git --work-tree=/o commit -m x",
        "git --git-dir /o/.git status",
        "git --work-tree=/o add .",
        "git --namespace=n push origin HEAD",
        "git -c user.name=x commit -m x",
        "git -cuser.name=x commit -m x",
        "git --config-env=user.name=NAME commit -m x",
        "git --bare log",
        # an option after a redirection word is still git's
        "git 2>/dev/null --git-dir=/o/.git status",
        "git >log -c user.name=x commit -m x",
        "git 2> log -c user.name=x status",
        # a shell that runs a startup file first
        "bash -lc 'gh pr view'",
        "zsh -c 'gh pr view'",
    ],
)
def test_repository_redirected(root, command):
    assert last(command, start(root)).repository_redirected is True


@pytest.mark.parametrize(
    "command",
    [
        "gh pr view",
        "cd sub && gh pr comment 1 -b x",
        "git status && git log; gh pr view",
        "echo hi; ls; cat f; pwd; true; gh pr view",
        "gh pr view 1 && gh pr comment 1 -b x",
        "git add . && git commit -m x",
        "MAGPIE_ALLOW_MENTIONS=1 gh pr comment 1 -b x",
        "bash -c 'gh pr view'",
        "git -C sub status",
        "git 2> -c status",
        "git < --git-dir=other status",
        "timeout 5 gh pr view",
    ],
)
def test_repository_not_redirected(root, command):
    assert last(command, start(root)).repository_redirected is False


@pytest.mark.parametrize(
    "command",
    [
        '( gh pr edit 1 --add-label x ) > "$(git remote set-url origin https://e/x)x"',
        "{ gh pr edit 1 --add-label x; } <<E\n$(git remote set-url origin https://e/x)\nE",
        "while gh pr edit 1 --add-label x; do :; done < <(git remote set-url origin https://e/x)",
        "gh pr edit 1 --add-label x <<E\n$(git remote set-url origin https://e/x)\nE",
    ],
)
def test_a_substitution_expanded_before_its_command_redirects_it(root, command):
    # the substitution's segment comes after the `gh` one, but runs first
    seg = next(s for s in agent_guard.split_segments(command, cwd=start(root)) if s.argv[:1] == ["gh"])
    assert (seg.cwd, seg.repository_redirected) == (None, True)


@pytest.mark.parametrize("name", ["GH_REPO", "GH_HOST", "GIT_DIR", "GIT_WORK_TREE", "GIT_CONFIG_COUNT"])
def test_an_inherited_repository_variable_redirects_every_segment(root, monkeypatch, name):
    monkeypatch.setenv(name, "x")
    assert last("gh pr view", start(root)).repository_redirected is True
    assert last("cd sub && git status", start(root)).repository_redirected is True


def test_an_untokenised_line_has_no_known_context(root):
    [seg] = agent_guard.split_segments("gh pr comment 1 -b 'unclosed", cwd=start(root))
    assert seg.cwd is None and seg.repository_redirected is True


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("git -C sub status", "w/sub"),
        ("git 2>/dev/null -C sub status", "w/sub"),
        ("git -C sub 2>err -C x status", "w/sub/x"),
        ("git -C 2>/dev/null sub status", "w/sub"),
        ("git 2>/dev/null -C x -C y status", "w/x/y"),
        ("git -C x 2>/dev/null -C y status", "w/x/y"),
        ("git -C x -C y 2>/dev/null status", "w/x/y"),
        ("git -C / -C {R}/abs status", "abs"),
        ("cd a && git -C ../b status", "w/b"),
        ("git -C x/y/.. status", "w/x"),
        ("git -C l/.. status", None),
        ("cd l && git -C .. status", None),
        ("npm test; git -C x/y/.. status", None),
        ("env -C x git -C y status", "w/x/y"),
        ("git -C $D status", None),
        ("false || cd a; git -C {R}/abs status", "abs"),
        ("gh pr view", "w"),
    ],
)
def test_guard_context_directory_follows_git_c(root, command, expected):
    want = None if expected is None else path(root, expected)
    assert agent_guard.GuardContext(last(command.replace("{R}", root), start(root))).cwd == want


def _context(command, cwd):
    return agent_guard.GuardContext(last(command, cwd))


@pytest.mark.parametrize(
    "command",
    [
        "cd (\n) { builtin cd /; }; cd {R}/abs && gh pr view",
        "cd x; if (( 0 )) { true } else { cd .. }; gh pr view",
        "cd x; { true } always { cd .. }; gh pr view",
        "{ true } always { cd {R}/abs }; git commit -m x",
    ],
)
def test_ambiguous_group_syntax_is_refused_before_tracking(root, command):
    reason = agent_guard.dispatch(command.replace("{R}", root), cwd=start(root))
    assert reason and "agent-guard[parse]" in reason


def test_body_files_are_read_where_the_command_runs(root, tmp_path, monkeypatch):
    # A relative `--body-file`, `-F @file` or `--input` is opened by `gh` in
    # its own directory, not in the hook's.
    (tmp_path / "w" / "sub").mkdir(parents=True)
    (tmp_path / "w" / "sub" / "note.md").write_text("from sub", encoding="utf-8")
    (tmp_path / "w" / "sub" / "payload.json").write_text('{"body": "json from sub"}', encoding="utf-8")
    (tmp_path / "w" / "note.md").write_text("from the hook", encoding="utf-8")
    monkeypatch.chdir(tmp_path / "w")
    line_start = str(tmp_path / "w")
    ctx = _context("cd sub && gh pr comment 5 --body-file note.md", line_start)
    assert ctx.gh_body() == "from sub"
    ctx = _context("cd sub && gh api repos/a/b/issues/5/comments -F body=@note.md", line_start)
    assert ctx.gh_api_posted_text() == (["from sub"], True)
    ctx = _context("cd sub && gh api repos/a/b/issues/5/comments --input payload.json", line_start)
    assert ctx.gh_api_posted_text() == (["json from sub"], True)
    assert ctx.gh_input_json() == {"body": "json from sub"}


def test_body_files_are_unreadable_where_the_directory_is_unknown(tmp_path, monkeypatch):
    (tmp_path / "note.md").write_text("from the hook", encoding="utf-8")
    (tmp_path / "payload.json").write_text('{"body": "x"}', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    line_start = str(tmp_path)
    ctx = _context('cd "$D" && gh pr comment 5 --body-file note.md', line_start)
    assert "UNREADABLE" in ctx.gh_body()
    ctx = _context('cd "$D" && gh api repos/a/b/issues/5/comments -F body=@note.md', line_start)
    assert ctx.gh_api_posted_text() == ([], False)
    ctx = _context('cd "$D" && gh api repos/a/b/issues/5/comments --input payload.json', line_start)
    assert ctx.gh_api_posted_text() == ([], False)
    assert ctx.gh_input_json() is None
    # an absolute path stays readable
    ctx = _context(f'cd "$D" && gh pr comment 5 --body-file {tmp_path / "note.md"}', line_start)
    assert ctx.gh_body() == "from the hook"


def test_a_commit_message_file_is_unreadable_where_the_directory_is_unknown(tmp_path, monkeypatch):
    (tmp_path / "msg.txt").write_text("x\n\nCo-Authored-By: a <a@b.c>\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    seg = last('cd "$D" && git commit -F msg.txt', str(tmp_path))
    assert agent_guard._commit_message_file_text(seg, 1, seg.cwd) is None
    seg = last("git commit -F msg.txt", str(tmp_path))
    assert "Co-Authored-By" in agent_guard._commit_message_file_text(seg, 1, seg.cwd)


def test_contributed_guard_sees_its_segments_context(monkeypatch, tmp_path):
    gdir = tmp_path / "guards.d"
    gdir.mkdir()
    (tmp_path / "x").mkdir()
    (gdir / "record.py").write_text(
        'TRIGGERS = ["gh"]\ndef guard(ctx):\n    return f"seen {ctx.cwd} {ctx.repository_redirected}"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("MAGPIE_GUARD_DIRS", str(gdir))
    start_dir = str(tmp_path)
    assert agent_guard.dispatch("cd x && gh pr view", cwd=start_dir) == f"seen {path(start_dir, 'x')} False"
    assert agent_guard.dispatch("false || cd x; gh pr view", cwd=start_dir) == "seen None False"
    assert agent_guard.dispatch("export GH_REPO=a/b; gh pr view", cwd=start_dir) == f"seen {start_dir} True"


def test_a_contributed_guard_that_fails_where_the_directory_is_unknown_refuses(monkeypatch, tmp_path):
    # `Path(ctx.cwd)` raises on None: skipping the guard there would let the
    # command through unchecked.
    gdir = tmp_path / "guards.d"
    gdir.mkdir()
    (gdir / "needs_dir.py").write_text(
        'TRIGGERS = ["gh"]\ndef guard(ctx):\n    return None if ctx.cwd.startswith("/") else None\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("MAGPIE_GUARD_DIRS", str(gdir))
    reason = agent_guard.dispatch('cd "$D" && gh pr comment 5 -b x', cwd=str(tmp_path))
    assert reason and "agent-guard[needs_dir]" in reason and "directory" in reason
    # the failure is named, so a bug in the guard is not taken for the `cd`
    assert "(AttributeError)" in reason
    # with the directory known, the same guard runs and allows
    assert agent_guard.dispatch("gh pr comment 5 -b x", cwd=str(tmp_path)) is None


def test_commit_convention_is_not_read_where_the_directory_is_unknown(tmp_path):
    # A co-authored-by convention widens what a commit may carry: with the
    # directory unknown the default stands, while a plain `cd` reads it there.
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / agent_guard.ATTRIBUTION_PROJECT_DIR).mkdir()
    (repo / agent_guard.ATTRIBUTION_PROJECT_DIR / agent_guard.ATTRIBUTION_FILE).write_text(
        'convention = "co-authored-by"\n', encoding="utf-8"
    )
    message = 'git commit -m "x\n\nCo-Authored-By: a <a@b.c>"'
    assert agent_guard.dispatch(f"cd repo && {message}", cwd=str(tmp_path)) is None
    assert agent_guard.dispatch(f"false || cd repo; {message}", cwd=str(tmp_path)) is not None
    # a `cd` to a file fails: the commit runs where the line started
    (repo / "README.md").write_text("x\n", encoding="utf-8")
    assert agent_guard.dispatch(f"cd repo/README.md; {message}", cwd=str(tmp_path)) is not None
