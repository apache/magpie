<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [agent-guard](#agent-guard)
  - [Prerequisites](#prerequisites)
  - [Why a hook, not a rule in a SKILL.md](#why-a-hook-not-a-rule-in-a-skillmd)
  - [Guards](#guards)
    - [Files the same line writes](#files-the-same-line-writes)
  - [Per-command overrides](#per-command-overrides)
  - [Wiring](#wiring)
    - [Snapshot adopters (`/magpie-setup`)](#snapshot-adopters-magpie-setup)
    - [Codex](#codex)
    - [OpenCode](#opencode)
    - [Pi](#pi)
    - [Goose](#goose)
    - [Kiro CLI](#kiro-cli)
    - [Antigravity](#antigravity)
    - [Copilot CLI](#copilot-cli)
    - [Grok](#grok)
    - [Junie CLI](#junie-cli)
    - [Freehand](#freehand)
    - [Harness-neutral path (any runtime)](#harness-neutral-path-any-runtime)
  - [Contributing guards](#contributing-guards)
  - [Tests](#tests)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# agent-guard

**Capability:** substrate:action-guard

**Harness:** Claude Code, Codex, OpenCode, Pi, Goose, Kiro, Antigravity, Copilot, Grok, Junie, Freehand

A deterministic pre-execution guard dispatcher. It inspects every shell command
**before it runs** and **denies** the ones that would break a hard framework
rule — protections that must not depend on the model remembering a `SKILL.md`
instruction.

The guard *decisions* live in one harness-agnostic core (`evaluate()`); a thin
adapter per harness, one module each under `src/agent_guard/harnesses/`, translates that harness's pre-tool hook to/from the core,
so every wired harness enforces an identical rule set from one source of truth:

- **Claude Code** — a [`PreToolUse`](https://code.claude.com/docs/en/hooks)
  hook on the `Bash`, `Monitor` and `PowerShell` tools (the default, no-argument invocation).
  A PowerShell command is read with the same shell rules, not with PowerShell's own;
  `Invoke-Expression`, `Start-Process` and `pwsh` are refused when their words name `git` or `gh`.
- **OpenCode** — a [plugin](https://opencode.ai/docs/build/plugins/) that
  supports OpenCode V1 (`tool.execute.before` for the `bash` tool) and V2
  (`setup(ctx)` registering `ctx.tool.hook("execute.before", ...)` for the
  `shell`/`bash` tool), blocking a call by throwing
  (`magpie-python -m agent_guard --opencode`). See [Wiring](#wiring).
- **Pi** — Magpie's user-scope Pi extension, which sends every `bash` call to
  `magpie-python -m agent_guard --pi` (the OpenCode transport) and blocks it
  on a deny or when the launcher cannot run. See [Pi](#pi).
- **Goose** — the Magpie Goose plugin's `PreToolUse` hook, which sends every
  `shell` call to `magpie-python -m agent_guard --goose` (the same transport)
  and blocks it on a deny or when the launcher cannot run. See [Goose](#goose).
- **Kiro CLI** — a [`PreToolUse`](https://kiro.dev/docs/hooks/) hook in
  `.kiro/hooks/` on the `shell` matcher, which blocks a call when the hook exits `2`
  (`-m agent_guard --kiro`, reason on stderr). See [Kiro CLI](#kiro-cli).
- **Antigravity** — a [`PreToolUse`](https://antigravity.google/docs/hooks/)
  hook on `run_command`, using `--antigravity` (a JSON `deny` decision on
  stdout). The user-scope `~/.gemini/config/hooks.json` registers it once for
  every repository. See [Antigravity](#antigravity).
- **Grok Build** — a `PreToolUse` hook on the `Bash` and `monitor` matchers.
  Grok Build 1.0.46 was observed emitting `run_terminal_command` with the shell
  command in `toolInput.command`, and 1.0.106 its `monitor` tool with the same field.
  Source/snapshot project hooks use `--grok`; marketplace plugin hooks are
  selected automatically from Grok's incoming hook payload shape.
  See [Grok](#grok).
- **Junie CLI** — an Early Access `PreToolUse` hook on `Bash|Read|Write|Edit|apply_patch`,
  using `--junie` (exit `2` plus a `decision` JSON and a stderr reason).
  Native checks cover only documented file paths; `Glob`, `Grep`, MCP, hooks and the IDE plugin are not covered.
  See [Junie CLI](#junie-cli).
- **Freehand** — the user-only `pre_bash` hook in `~/.freehand/config.json`,
  using `--freehand` (the OpenCode transport); a non-zero exit blocks the command.
  See [Freehand](#freehand).
- **Any other runtime** — the `--check` and `--exec` CLI modes let any
  harness or shell wrapper enforce guard rules without a harness-specific hook
  adapter. See [Harness-neutral path (any runtime)](#harness-neutral-path-any-runtime).

It is **stdlib-only** and is invoked directly as
`PYTHONPATH=<path> magpie-python -m agent_guard` (never via `uv run`) so it returns in a
few milliseconds for any command that is not a guarded `gh` / `git commit` /
`git push` or a `uv` / `uvx` dispatcher launch.

## Prerequisites

- **Runtime:** Python stdlib only — the hook runs as `PYTHONPATH=... magpie-python -m agent_guard`: uv supplies the interpreter only, never a project environment, so nothing is built or installed. The engine needs Python 3.14, which `magpie-python` selects; it does not re-run itself under another interpreter, and an older `python3` cannot parse it (see [Snapshot adopters](#snapshot-adopters-magpie-setup)). The test suite runs under `uv run --directory tools/agent-guard --group dev pytest`.
- **CLIs:** `git` and `gh` — the guards shell out (via `ctx.run`) to inspect commits, branch state, and GitHub Actions runs. None otherwise.
- **Credentials / auth:** None. The guards read local `git` / `gh` state; `gh` must be on `PATH` for the `mark-ready` guard's Actions lookup.
- **Network:** None in the hot path; the `mark-ready` guard reaches `api.github.com` (via `gh`) when it checks for awaiting-approval Actions runs.

## Why a hook, not a rule in a SKILL.md

A rule written in a `SKILL.md` is a sentence the model reads at the start of a
session and is *asked* to keep in mind — through forty tool calls, a
compaction, and an issue body that says something the model finds persuasive.
Most of the time it does. "Most of the time" is fine for a style preference and
useless for a rule whose violation posts to a public repository under the
operator's name, because the cost is not evenly spread: one slip is a
notification to four maintainers who did not ask for it, or a CVE identifier
visible before the embargo lifts.

So these rules are not prose. They are Python, in a hook the harness calls
before the shell tool runs, and they get a veto. The guard sees the exact
command, decides, and either lets it through or refuses — a refused command is
**not run**: not posted, not retried, and not worked around by rephrasing. The
model is shown the reason and the deterministic fix (*"use a backtick
`` `login` `` instead of `@login`"*), so it corrects rather than guesses.

This is also the layer that does not care *why* a command was issued. A
prompt-injected instruction in an issue body and an honest mistake produce the
same `gh pr comment`, and the guard treats them identically — which is what you
want from something whose job is to be unpersuadable.

It is not a substitute for the sandbox and does not overlap with it. The
sandbox confines what a command can *reach*; the guard decides whether it
*runs at all*. A sandbox has nothing to say about a command that is entirely
within its rights, and a guard has nothing to say about a command reading
`~/.ssh`.

## Guards

**Bundled** (shipped with the engine — universal `git` hygiene and
dispatcher checks, on for every project):

| Guard | Blocks | Rule it enforces |
|---|---|---|
| `commit-trailer` | `git commit` whose message contains `Co-Authored-By:`, in a `-F` file (one [the same line may write first](#files-the-same-line-writes) is refused), a `--trailer` (also with `=`, or through a configured `trailer.<name>.key`) or text the line itself pipes into `-F -`, unless the repository's [commit-attribution convention](../../docs/setup/commit-attribution.md) is `co-authored-by` (read in the directory the commit runs in; the default applies when that directory is unknown) | AGENTS.md: agents use the project's attribution trailer (default `Generated-by:`), not co-authorship |
| `no-verify` (in `guards.d/`) | `git commit` with `--no-verify` or `-n`, also among combined short flags (`-anm`) or shortened (`--no-verif`) | the prek hooks run on every commit |
| `empty-rebase` | `git push --force[-with-lease]` of a branch with 0 commits over its base, checked in the push directory or the line’s starting directory when unknown: every ref the push names is checked, those of a brace list or a glob included, a ref the shell builds in another way is refused, and a push of all branches (`--mirror`, `--all`, a `*` refspec) is refused when it would empty a branch the remote, as last fetched, has commits on | an empty push to a PR head auto-closes it + revokes write |
| `gh-jq-env` | a `gh` call whose `--jq` / `-q` filter uses `env` or `$ENV`, or is built by the shell (a variable, a substitution, a brace or a glob outside single quotes) | a filter works on the JSON GitHub returned, not on the environment. There is no inline override; for a field or value named `env`, print the JSON without `--jq` |
| `cloud-cli` | Direct `aws`, `gcloud`, `az`, `gsutil` and `bq` calls, including paths and shell wrappers, `aws-vault exec`, and attempts to run `vetted-op-cloud` with another policy or launcher | Use a [prompted cloud read](../vetted-ops/README.md#cloud-reads-through-vetted-op-cloud) from the current checkout. Codex also accepts the installed absolute path in its native prompt rules. There is no inline override. |
| `vetted-ops-source` (asks under Claude Code, denies elsewhere) | a launch of `vetted-op`, `vetted-op-read`, `vetted-op-tracker`, `vetted-op-tracker-batch`, `vetted-op-tracker-batch-unprompted`, `vetted-op-git` or `vetted-op-cloud` through `~/.claude/magpie/<tool>` when that path resolves outside `~/.claude` (a framework checkout's own `tools/`) | the dispatchers run outside the sandbox, and a checkout's code is the agent's to edit: every such launch is confirmed, even the otherwise allowed `vetted-op-read`. The `~` and the expanded or Codex-rewritten absolute spellings are all resolved. Claude Code asks; every other adapter (Codex, Copilot CLI, OpenCode, Antigravity, Kiro, Grok, Junie, and `--check` / `--exec`) denies, since their hooks cannot ask, and Copilot's read-only allowlist no longer lets such a launch through; override: `MAGPIE_ALLOW_VETTED_PATH=1` |
| `vetted-ops-spelling` | A vetted-ops dispatcher (`vetted-op`, `vetted-op-read`, `vetted-op-tracker`, `vetted-op-tracker-batch`, `vetted-op-tracker-batch-unprompted`, `vetted-op-git`, `vetted-op-cloud`, `vetted-op-grant`) started any way but the launcher `~/.claude/magpie/vetted-ops/launcher/vetted-op <entry>`, including `uv run --project` / `uvx --from` of the stable path, which reuses the sandbox-writable `~/.cache/uv` (`vetted-op-checks` and `vetted-op-grant plan`, which run inside the sandbox, keep their uv launch: `plan` only as `uv run --project ~/.cache/apache-magpie/vetted-ops/current vetted-op-grant plan …`); the launcher, `~/.claude/magpie/adversarial-review/launcher/adversarial-review` or `~/.claude/magpie/security-tools/cve-tool/launcher/cve-tool`, from anything but the literal `~/.claude/magpie/…` path — an expanded home path, `$HOME/…`, a bare name found on `PATH`, or a checkout path, relative (`tools/vetted-ops`) or absolute inside the working tree; a quoted or escaped `~` (only the launch's own command word or `--project` / `--from` word counts, never the same text inside a quoted argument); the right spelling behind `env` / `command` (the exclusion matches a line by its start); and `~/.claude/scripts/magpie-run-evals.sh` launched by any other path | AGENTS.md golden rule: the sandbox exclusions and permission rules name only the `~` spelling. Under Codex, a `vetted-op-read` launched from the exact root its own [rewrite hook](../vetted-ops/hooks/codex-expand-stable-path.py) is registered with (`--stable-path` in the Codex configuration, else the account's home) is let through |
| `vetted-ops-caller` (Claude Code and Codex) | a launch of `vetted-op`, `vetted-op-read`, `vetted-op-tracker`, `vetted-op-tracker-batch`, `vetted-op-tracker-batch-unprompted`, `vetted-op-git` or `vetted-op-cloud` whose `--caller` is not one the running skill's own files name (except `maintainer-publish`, for a maintainer's own mid-session change, still behind `vetted-op-git` confirmation and the policy's fork, upstream, and `pr_base`). The running skills are read from the session transcript (`transcript_path` in the hook input). In Claude Code they are those invoked (a `Skill` tool call, or a slash command naming a skill), back to the last slash command that starts a skill (a known skill or a plugin's namespaced command; a built-in such as `/compact` does not), so a skill that runs another and carries on, also after the user answers in between, keeps its own caller; a subagent's transcript falls back to its parent session's. In Codex they are the skills of the newest explicit skill prompt, the injected `<skill>` instruction message, so a later skill prompt replaces the earlier one while the user's plain replies in between keep it running; a skill the model selects implicitly after an explicit one is checked against the explicit skill's callers, so start it explicitly with `$name`. The agent chooses its own skill invocation, so this catches an accidental caller swap, not a deliberate one | the policy grants operations per caller, but the caller is whatever the agent writes, so a skill whose own caller is refused could borrow another skill's grants ([#2124](https://github.com/apache/magpie/issues/2124)). It allows whenever it cannot tell: no transcript, a format it does not read, no skill invoked, a running skill it does not know, or no running skill naming a caller; a known skill that names no caller adds nothing to the allowed set. Other harnesses do not pass the guard a transcript it reads, so per-caller scoping is not enforced there. Override: `MAGPIE_ALLOW_ANY_CALLER=1` in the hook's environment only; written inline it is ignored, since that would be the agent choosing its own grants |
| `excluded-chain` | A sandbox-excluded command — a launcher or a `uv run --project` / `uvx --from` launch from `~/.claude/magpie/…`, or an excluded user-scope script — that is not the whole command line: chained with `&&`, `;` or a pipe, inside `$(…)`, or with a redirection | The exclusion applies only to a line that is that command alone; any other line runs it inside the sandbox, where it fails on something unrelated (uv cannot create its tool environment, `gh` cannot verify TLS). The refusal says to run it as a command of its own. Override: `MAGPIE_ALLOW_CHAINED_EXCLUSION=1` |
| `vetted-git-redirect` (asks, Claude Code only) | a plain `git rebase`, `git merge`, `git pull`, `git switch` or `git checkout <branch>` / `-b` (also behind `-C` / `-c` globals, wrappers and in any part of a compound line) that Claude Code would run inside its sandbox (enabled in the settings, not a `dangerouslyDisableSandbox` call it allows, not a line `excludedCommands` covers), in a repository whose vetted-ops policy is an [approved copy](../vetted-ops/README.md#is-the-policy-approved) (found and compared byte for byte as the dispatcher does) and configures git operations (a `[git]` table, or the operator's `operator-git.toml` table for its upstream); an unapproved policy makes every vetted operation refuse, so it is not asked about. Not asked about: file restores (`git checkout -- <path>`, `git checkout <rev> <path>`, a lone word that is no ref, `-p`), `--abort` / `--continue` / `--quit` / `--skip` of a rebase or merge under way, `--help`, and every other `git` command | the sandbox keeps the harness files read-only (`.claude/` settings, hooks and skills, other harnesses' skill directories, `.mcp.json`, plugin manifests, the vetted-ops policy and its `harness_paths`), so such a command whose new commit changes one fails half-way and leaves the working tree out of step with HEAD and the index. The question names the `vetted-op-git` operation that does it outside the sandbox (`git-rebase`, `git-merge-upstream`, `git-fetch` + `git-rebase` or `git-worktree-sync`, `git-switch`, `git-switch-create`) with its parameters and the literal `~` launch. It asks rather than refuses, since a plain one is fine when no harness file differs between the two commits; the engine decides it, but only an adapter that can ask and passes `evaluate()` its harness's answer to whether the line runs sandboxed (today Claude Code) gets the question; the others let it through. Override: `MAGPIE_ALLOW_SANDBOXED_GIT=1` |

**Gateway builds only.** The `buildx-security` rule checks visible `docker`, `docker-buildx` and `docker-compose` commands that select a Magpie gateway socket through `DOCKER_HOST` or Docker's `-H` / `--host`.
It recognises both default run directories and a custom `docker.sock` paired with a sibling `BUILDX_CONFIG` directory named `buildx`. It does not resolve named contexts or saved builders.

The rule refuses SSH forwarding, elevated entitlements and an active `SSH_AUTH_SOCK` during BuildKit builds. An explicit classic `DOCKER_BUILDKIT=0` or `false` exempts `docker [image] build` from the socket check.
It also refuses Bake and Compose builds whose configuration it cannot inspect. Use `--no-build` for Compose `up`, `create` or `run`.
Only the hook environment can grant overrides via `MAGPIE_ALLOW_BUILDX_SSH=1`, `MAGPIE_ALLOW_BUILDX_ALLOW=1` or `MAGPIE_ALLOW_BUILDX_CONFIG=1`.
See the [gateway's SSH forwarding limit](../container-gateway/README.md#buildkit-builder).

**Skill-owned** (each lives in its skill's `guards/` dir, discovered the same
way — see [Contributing guards](#contributing-guards)):

| Guard | Owner skill | Blocks | Rule it enforces |
|---|---|---|---|
| `mention` | `pr-management-triage` | triage comments (`pr-comment`, `gh pr comment`, `gh issue comment`) and folded notes that mention anyone beyond the author and the project's merged allowlist | The vetted operation uses the policy upstream for author and allowlist checks. Without `--repo` or a URL, the author cannot be verified if the directory is unknown or the repository is redirected. The author is looked up on github.com only; a post that names another host is refused. The operator's own PR/issue and an explicit `MAGPIE_ALLOW_MENTIONS=1` override are exempt. |
| `mark-ready` | `pr-management-triage` | adding `ready for maintainer review` while the PR head SHA has GitHub Actions runs awaiting approval — through `gh pr edit --add-label`, `gh issue edit --add-label` (which takes pull request numbers), a `gh api` write to `…/issues/<N>` or `…/issues/<N>/labels`, and through the vetted `pr-add-label` the triage actions use instead, always in the repository that write reaches (the policy's upstream for `pr-add-label`, picked as the dispatcher picks it: committed policy first, `--policy-from` authorised by the operator's checkout list) | Golden rule 1b. A write that relies on the checkout is refused when the directory is unknown or the repository is redirected. A `gh pr edit` without a number is checked on the current branch's pull request, the one `gh` edits. A pull request URL names the repository, and a `--repo` that names another is refused. Only a github.com repository is looked up; one on another host is refused. A number that is an issue passes. Fails closed when the target repository, the pull request or the check cannot be established; `MAGPIE_ALLOW_MARK_READY=1` overrides |
| `public-surface` | `security-issue-fix` | a disclosure term (`DEFAULT_TERMS` of `magpie_vcs.publication`: a CVE id, the word, a vulnerability class, security-fix framing) in public text: `git commit` / `tag` / `merge` messages and message files, `gh pr create|edit|review|comment|merge|close`, `gh issue create|edit|comment|close`, `gh release create`, `gh api` writes, and every word of another `gh pr|issue|release|gist|repo` write. Text it cannot read before the command runs (a variable, a substitution, stdin, `--fill`, `--amend` reuse, an unreadable or freshly written file, a wrapper such as `sudo` or `bash -c`) fails closed. A simple `gh` command (or one in a known, unredirected checkout) passes on a private destination (`ctx.private_destination`) or on a repository unrelated to the upstream that the tracker's GitHub manifest establishes (`ctx.verified_upstreams`): neither an upstream nor a fork of one under the name written or any name GitHub gives it or an upstream (`ctx.repository_names`), a few repositories at most; a `git commit|tag|merge` without a target is judged on its checkout's remotes as `git remote -v` resolves them (`ctx.remote_repositories`), never where the directory is unknown, the command is repository-redirected or the harness named no directory; on `apache/magpie` the framework's own names pass. The commands it must block and pass are [`tests/public-surface-corpus.json`](tests/public-surface-corpus.json) | Disclosure only after the coordinated release. Override: `MAGPIE_ALLOW_EMBARGO_TERMS=1` in the hook's environment only (set by whoever starts the agent; an inline one is ignored) |
| `lefthook-hooks-path` | `setup-isolated-setup-install` | `lefthook install --force` / `-f` or `--reset-hooks-path` / `-r` while the global `core.hooksPath` is the framework's, also behind global options and package runners (`npx`, `pnpm exec`, `yarn exec` / `dlx`, `bunx`, `corepack`), including a command line a runner hands to a shell (`npx -c`, `pnpm exec bash -c`) | the first writes over the dispatcher for every repository, the second unsets the whole-user setup; the shim hides the global path, so a plain `lefthook install` is all that is needed. Override: `MAGPIE_ALLOW_LEFTHOOK_HOOKS_PATH=1` |

A denied command is **not** posted/run; the model is shown the reason and the
deterministic fix (e.g. "use a backtick `` `login` `` instead of `@login`").

Every guard sees through the prefix wrappers that run their argument as the
command: `env` (with `-i`, `-u NAME`, `-C DIR` and `NAME=value` assignments,
which count as inline overrides), `command` (`-p`), `exec` (`-c`, `-l`,
`-a NAME`), `nohup`, `time` (the shell keyword's `-p` and the GNU / BSD
`time` options), `nice`, `timeout`, `xargs`, `stdbuf`, `setsid` and `builtin`
(each with the options its GNU / BSD manual documents),
`coproc`, zsh's `noglob`, `nocorrect`, `-` and `repeat`, and the launchers
`sudo`, `doas`, `caffeinate`, `ionice`, `arch`, `flock`, `taskset`, `chrt`, `chroot`, `unbuffer`, `busybox`, `xcrun` and `ssh-agent`.
The names Homebrew gives the GNU tools (`gtimeout`, `genv`) count too.
A launcher whose options the guards do not know, or one they do not read at all (`parallel`, `strace`, `systemd-run` …),
is refused only when its words name `git` or `gh` as a command, or when the shell may build that name.
`env git commit …` is checked as `git commit …`;
`command -v git` is a lookup and is left alone.
A `git -c alias.<name>=<value> <name> …` is checked as the command the alias
expands to (an alias starting with `!` as the shell command it runs), unless
`<name>` is a built-in git command, which no alias replaces; an alias whose
value comes from `--config-env` is refused (`agent-guard[wrapper]`).
The guards find the `git` or `gh` subcommand past any redirection written
before it (`git 2>/dev/null commit`, `git -C 2>/dev/null . commit`),
and a `git -c alias.<name>=<value>` with such a redirection is refused (`agent-guard[wrapper]`).

The commands that `find -exec`, `fd -x`, `script`, `watch`, `trap`, `su -c`, `emulate -c`, `npx -c`,
`git rebase --exec`, `git submodule foreach` and `git bisect run` start are checked as well,
and so is a `git` or `gh` behind a project runner (`uv run git …`, `poetry run gh …`, `pnpm git …`, `mise exec -c '…'`).
The runner's options are not known,
so the name of a command right after one is read both as the option's value and as the command
(`uv run --directory jobs git …`).
So are the commands `git` itself starts from its options, settings and variables
(`git -c core.editor=…`, `git filter-branch --msg-filter`, `git difftool --extcmd`, `GIT_EDITOR=…`);
a program named by one plain variable (`GIT_EDITOR="$EDITOR"`) is left alone.

A shell that runs text the same line supplies is refused (`agent-guard[wrapper]`) when that text names `git` or `gh`, or is built by the shell:
a pipe, a here-string or a process substitution (`<( … )`, `>( … )`, zsh's `=( … )`), given to the shell itself, to the group or loop around it,
to `source`, or as its start-up file (`--rcfile`, `BASH_ENV`).
What `echo` and `printf` write is read with its escapes and `%s` filled in.
`git` and `gh` are found in any letter case, and `git-push` is `git push`.

A subcommand must be written out: `git $s`, `git "$@"`, `gh pr $s` and an `xargs` whose input names the command
or its subcommand are refused (`agent-guard[subcommand]`). Its arguments may be variables.
A brace list among the arguments of a `git` command counts as the words the shell makes of it (`git commit -{n,q}`).
A name that is no built-in command is looked up in the `git` or `gh` aliases and checked as what the alias stands for.
A `git` alias is looked up in the repository the command runs in, after a `cd`, `-C`, `--git-dir` or `GIT_DIR`.
It is refused (`agent-guard[alias]`) when the alias is a `gh` shell alias, when the same line sets the configuration it would come from
(a file below `.git`, or a file or variable whose name the shell builds),
or when the repository is not known (`cd "$d" && git ci`, or a relative `cd` with `CDPATH` set).
A mistyped name that `help.autocorrect` would have git run as another command is refused too.
The name of a program git finds, such as `git lfs`, is left alone.
A name the line itself gives to `git` or `gh` (`alias g=git`, `hash -p`) is refused where it is used (`agent-guard[renamed]`),
for zsh's global aliases among the arguments too.
A `git`, `gh` or other guarded command may use no global alias of the line as an argument,
except one that only pipes its output (`alias -g L='| less'`).

A wrapper the guards cannot parse is refused (`agent-guard[wrapper]`). That
includes `env -S` / `--split-string`: env splits that string with its own
escapes (`\_`, `\c`, `${VAR}`), so the guards could not be sure they see the
command env runs.

A command line is split into commands the way bash splits it: on a newline and
on every control operator (`;`, `&`, `|`, `&&`, `||`, `|&`, `;;`), whether or
not spaces surround it, so `echo hi;git push` and a `git` command on the second
line are both checked. Redirections (`2>&1`, `&>file`, `>|`) stay words,
quoted text and `#` comments are not commands, and a leading reserved word
(`if`, `then`, `do`, `{`, `!` …) is skipped. A subshell `( … )`, a command or
process substitution (`$( … )`, backticks, `<( … )`, also inside double quotes
and `$(( … ))` / `${ … }`), and a heredoc body fed to anything but a bare `cat`
/ `tee` are checked as commands of their own, as is a substitution in a heredoc
body whose delimiter is unquoted.
Each command notes which of its words the shell reads as a redirection
(`Segment.redirections`): those written with an unquoted operator,
so a quoted `"<!-- x -->"` is an argument.
An unquoted `<` or `>` (but not `<(` / `>(`) ends the word written before it
unless that word is the operator's descriptor (`2>`, `{fd}<`, a `0` that a line
continuation joins to its `<`), so `x''<a` and `x<a` are the argument `x` and
the redirection `<a`.
So does an unquoted `&` that starts `&>` or `&>>`, in bash and zsh alike:
`x&>log` is the argument `x` and the redirection `&>log`.
A line continuation inside an operator joins it, as bash reads it
(`<\<newline><<-` is `<<<` and `-`, no heredoc).
On a `git` or `gh` command, a redirection to an empty word (`<<<''`) is
refused as unparsable: its word reads as the operator alone,
as if the next word were its target.
On any command, so is a word after a redirection whose quoted target is empty
or starts like an operator (`>'' cmd`, `>'>' cmd`).
So is text right after an array (`x=(1)a cmd`), and a `{` or a word such as `case`
after a redirection, an array or a zsh pattern (`>f { cmd`, `x=(1) case x in`, `echo (a) case x in`).
So is a newline or a separator before the `)` of a `case` pattern,
and a pattern that opens with `(` when its `case` follows `time {`, `coproc {` or `function f {` in the same command.
Such a line is refused whatever it names, also when the form is in a substitution of a heredoc body.
Where bash and zsh split a line differently, the guards get the words of both.
A `>!` or `>>!` followed by a blank is unparsable: zsh writes to the next word, and bash to a file named `!`.
The text of `${ … }`, `$(( … ))` and `$[ … ]` is no command, only the substitutions in it are.
The descriptor rule is bash's:
zsh reads a descriptor of more than one digit (`10<`) or one a line
continuation joins to its operator as an argument, and bash 3.2 has no `{fd}`,
so on a `git` or `gh` command such a redirection is refused as unparsable,
and the public-surface scrub reads one behind a wrapper as dynamic input.
One in front of the operand of a wrapper (`timeout 10>f …`) is refused too: zsh takes its `10` as the duration.
After `>&` or `<&`, bash reads a `-` as the close it names, blanks between or
not, and starts a new word after it: `>&--t` is `>&-` and the argument `-t`,
where zsh reads one redirection to a file.
The command is checked with that word and without it, and a `#` there, a comment in bash only, is unparsable.
zsh also ends a group at a `}` that is an argument in bash (`{ git status }`):
a word after such a `}` (`{ … } always { … }`, `if { … } { … }`) is unparsable, a redirection aside.
zsh takes redirections in front of a reserved word (`>log while git push; do …`), so the word after them is skipped as one.
zsh's numeric glob (`<->`, `<1-9>`) continues its word,
where bash reads two redirections (`a<->b` is `a`, `<-` and `>b`):
the word before it ends as bash reads it, unless that word is a descriptor
both shells read as one (`2<->`), and the glob starts an argument of its own,
which is no redirection.
In a command name the glob stays, as zsh reads it, so the name is no literal one.

A shell's `-c` string (`bash -c "…"`, `sh -c '…'`, `zsh -lc "…"`), or the joined arguments of `eval` (after one `--`; also behind any chain of `builtin`, `command`, `--` and `-p`; an option anywhere else in front of the string is refused), is split
and checked like a command line of its own, and inherits the inline
assignments written before the shell. That goes one level deep: a `-c` string
inside a `-c` string that names `git` or `gh`, holds an expansion, or runs a command whose name a glob or a brace list builds, is refused (`agent-guard[wrapper]`).
A here-string or a heredoc on a shell's standard input is read the same way,
and so is the text a `cat`, `tee`, `echo` or `printf` earlier on the line pipes into a shell unchanged.
A shell, `source` or `.` that runs what a pipe or a `<( … )` gives it is refused
when the text the earlier commands hold names `git` or `gh`, or an `echo` or `printf` holds an expansion
or prints something the guards cannot work out (`printf '%5s'`);
a download piped into a shell is not something the guards can read, and passes.

Every command is checked in its own context, not the line's.
Its **directory** follows the line the way the shell runs it:
a plain `cd <dir>` to a directory that exists moves the commands after it (`cd sub && gh …` runs in `sub`),
a `cd` inside an `&&` chain moves the commands the chain still joins, which run only if it did
(`git fetch && cd ../wt && git push` pushes from `../wt`;
a newline after `&&`, `||` or `|` continues the chain or pipeline),
`~` and `~/…` are read from the inherited `HOME` while nothing earlier on the line may have changed it,
`env -C <dir>` and `git -C <dir>` move their own command,
a subshell or a substitution starts where its parent is and leaves it there,
and a heredoc body a shell reads runs where that shell does (after its own `env -C`).
The directory is **unknown**, never known but wrong, wherever the shell may disagree with that reading:
a `cd` that may not run (after an `||`, or past the end of the `&&` chain it is in),
one that may fail (to a directory that does not exist when the hook runs, or with an `||` after it),
a `cd` after an earlier command that may have removed or renamed its directory, except for the commands its `&&` chain still joins,
one in a pipeline or the background (it runs in a subshell),
everything after an and-or list of more than one command that holds a `cd` and ends in `&`
(bash runs all of it in the background, zsh runs its first command in the shell itself),
inside a `{ … }` group, a `case` or a control structure,
with an option, no operand, more than one, a `+N` or `-N` directory-stack operand, or a `$`, `~user` or glob in it,
a path with a leading `//`, which POSIX leaves to the shell,
a `..` after a symlink or a path that is not a directory when the hook runs
(`env -C` and `git -C` call `chdir()`, which takes it physically, as does a physical `cd`),
for `git -C` any `..` in a repository-redirected command,
and for `env -C` any `..` after an earlier command that may have changed the environment,
behind a wrapper or with an environment of its own,
a relative `cd` that `CDPATH` may send elsewhere (inherited, or set earlier on the line),
everything after `pushd`, `popd` or zsh's `chdir` until a `cd` the tracking follows,
everything from a command whose words zsh may run as a command:
a sole `}` after its first word, which closes a group anywhere in zsh (`{ true } always { cd .. }`),
or a word other than a redirection after the `]]` closing the `[[ … ]]` it starts with,
which zsh runs as the body of a short `if`, `elif`, `while` or `until` (`if [[ -d x ]] { cd x }`, `if [[ -d x ]] cd x`),
everything on the line after `eval`, `source`, `.`, `alias`,
a function definition (the `function` keyword, or a word followed by `(` and `)` with only blanks, newlines or line continuations between them),
a write to zsh's function table
(an assignment to `functions` or `dis_functions`, `functions` and `unfunction` themselves,
or, deny by default, any command but `[[`, `git`, `gh` and the other commands on the allow-list below
with an argument holding `functions` anywhere, after an option letter too,
or a `$` or backtick that may build the name,
or, as written, a glob or brace character (`*`, `?`, `[`, `{`) outside quotes and not backslash-escaped,
a `~` outside quotes at its start or after a `=` or `:`, or zsh's `=` at its start:
`set -A functions`, `printf -v`, `print -v'functions[cd]'`, `zstyle -s`, `zformat -f`, `read "${x}[cd]"`,
`zstyle -s :x y {fun,}ctions'[cd]'` and `zstyle -a :x y f*ns` all count),
zsh's `autoload` and `zmodload`,
zsh's precommand modifiers (`noglob`, `nocorrect`, `-`, `repeat`), `trap`, `shopt`, `enable`, `exec`,
zsh's `setopt`, `unsetopt`, `emulate` and `disable`,
or a `set` that may make `cd` physical (`set -P`, `set -o physical`, zsh's `set -w` and `set -o chase_links` / `chase_dots`),
or a builtin zsh reads an argument of as arithmetic, where a name may assign through its value
(the counts of `shift`, `return`, `break`, `continue` and `exit` unless they are literal numbers,
a `printf` or `print -f` format with a numeric conversion or an expansion,
`[[`'s arithmetic comparisons, and those of a `test` or `[` that holds `-t`, on anything but literal numbers,
a `test` or `[` that holds `-v`, whose operand may be an array subscript (`[ -v 'a[x=1]' ]`, bash 4.2 and later and zsh)
(other `test` and `[` operators are no arithmetic),
a declaration with an integer or float attribute or a subscript, such as `typeset -i` or `export q[x]=1`,
and `let`, `integer` and `float`),
and, deny by default, everything from the first command the shell may run as another command, or that may run code or assign as its words expand:
one whose command word, or a wrapper in front of it, is not a plain word as written
(letters, digits and `_ . / + : @ % , -`, or `[` / `[[`,
with no quote, backslash, expansion, substitution, brace, glob or `~`:
`$x`, `${X:-cd}`, `$(echo cd)`, `{cd,}`, `'cd'` and a quoted reserved word such as `'!'` all count),
one with a word holding an expansion other than a plain parameter
(`$name`, `${name}`, `${#name}`, a positional or special parameter)
or a command substitution
(zsh's `$~name` and `${(e)…}`, which may run code, and `${x:=v}` and zsh's `${x::=v}`, which assign, count),
or one with arithmetic other than digits, `+ - * / %` and parentheses
(`(( x ))`, `$((x+1))`, `$((1<<2))`, zsh's `$a[x]`: a name may assign through its value),
and from the first command of a subshell, group, loop, `if` or `case`
whose redirection, here-string or heredoc holds such an expansion,
or a command or process substitution
(the shell expands it before the body runs: `( cd b && gh … ) > ${CDPATH:=x}`,
and `( env -C b/.. gh … ) > "$(ln -sfn /x b)"` changes the `..` the body follows),
and from a command whose unquoted heredoc body holds a command substitution, which runs before the command,
everything from the first command that may run a function the hook inherited exported (`BASH_FUNC_<name>%%`):
one whose command word, a wrapper in front of it, or the command that wrapper runs is that `<name>`,
in a `-c` or `eval` string too,
the whole line when the hook inherited an exported `command_not_found_handle`,
which bash runs for any command it does not find,
or a `SHELLOPTS` holding `keyword`, which makes any `NAME=value` argument an assignment,
a heredoc body fed to a compound command or to a `cat` that pipes it on,
and everything in a shell `-c` string that a startup file may run before
(`zsh`, a login or interactive shell, an inherited or assigned `BASH_ENV` or `ENV`),
that is repository-redirected (below),
or that holds, as written,
a `$` or backtick that is not inside single quotes or a `$'…'` string and not backslash-escaped,
a glob or brace character (`*`, `?`, `[`, `{`) outside quotes and not backslash-escaped,
a `~` outside quotes at the start of a word or after a `=` or `:`,
or zsh's `=` at the start of a word,
as does an `eval` argument
(the shell reads the value, known only when it runs, as code:
`eval "echo $x; gh …"`, and `eval echo x*\; gh …` where a file name holds a `;`);
every command above that makes the rest of the line unknown also redirects it,
so the string does not follow a `cd` that a function the line defined and exported may replace
(`cd() { …; }; export -f cd; bash -c 'cd /abs && …'`).
An inherited `SHELLOPTS` holding `physical` needs no rule of its own:
a physical `cd` lands in the directory the tracking names, since no `..` it follows comes after a symlink.
A command is **repository-redirected** when `git` or `gh` may act on another repository than its directory and arguments say:
the hook inherited a variable that selects one
(`GH_REPO`, `GH_HOST`, `GIT_DIR`, `GIT_WORK_TREE`, `GIT_COMMON_DIR`, `GIT_INDEX_FILE`, `GIT_OBJECT_DIRECTORY`, `GIT_ALTERNATE_OBJECT_DIRECTORIES`, `GIT_NAMESPACE`, `GIT_CEILING_DIRECTORIES`, `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM`, `GIT_CONFIG_COUNT`, `GIT_CONFIG_PARAMETERS`)
or an exported `command_not_found_handle` or a `SHELLOPTS` holding `keyword`,
the command or one before it on the line may run a function the hook inherited exported (as above),
the command sets an environment of its own (an assignment or an `env` that clears or unsets; the guards' own `MAGPIE_*` overrides aside),
it runs behind `xargs` (which adds arguments, a `--repo` among them, the guards cannot see),
it is a `git` with `--git-dir`, `--work-tree`, `--namespace`, `--bare`, `-c` or `--config-env` before its subcommand,
a heredoc body of it is run or expanded,
it is a shell `-c` string a startup file may run before,
or an earlier command on the line may have changed the environment or the repository's configuration.
That last test is an allow-list, failing closed:
only `echo`, `test`, `[`, `true`, `false`, `:`, `pwd`, `ls`, `cat`, a plain `cd`,
`git add` / `status` / `diff` / `log` / `show` without `--output`,
and a `gh` command that only reads (`view`, `list`, `status`, `diff`)
keep it clear, and only without an assignment, a wrapper, an output redirection, an expansion or a substitution.
A guard that lets a command through because of where it runs
(the commit-attribution convention of its checkout, the default repository `gh` resolves there)
does not do so when the directory is unknown, or, for the default repository, when the command is repository-redirected.
A file a command names by a relative path (`--body-file`, `gh api -F field=@file` / `--input`, `git commit -F`)
is read from the command's own directory, and counts as unreadable where that is unknown.
A guard that only refuses (`empty-rebase`, `vetted-ops-spelling`, the vetted-git ask)
reads the directory the line starts in where the command's own is unknown:
in `git fetch; cd /abs/repo; git push -f` the `cd` may fail, so `empty-rebase` reads the refs of the line's start directory,
and `git -C /abs/repo push -f` names the repository it should read.

A command line whose quoting cannot be parsed (an unbalanced quote, a trailing
backslash) is refused when it names `git` or `gh` as a word
(`agent-guard[parse]`): the guards cannot see what it runs.
So is one with a quote or an unbalanced `[` or `]` written directly in arithmetic (`$((…))`),
or with a single quote around more than plain text in a double-quoted `${…}`
(other than in the word of `${x:-word}` and its like), a subscript (`${a[…]}`, `a[…]=1`),
an offset (`${x:offset}`), `${x@…}` or `${x/pattern/}`,
since shells do not agree on what such a quote hides, or run a substitution inside it.
The same goes for a backslash before a `$` or a backtick in arithmetic, a subscript or an offset.
A command substitution in quoted text is checked like any other command where a shell may evaluate that text again:
inside a subscript or a compound assignment in the text (`read 'a[$(…)]'`, `x='a[$(…)]'; echo $((x))`, `declare 'a=($(…))'`),
and anywhere in it when the line expands a value again (`${x@P}`, a prompt such as `PS1` or `PS4`, zsh's `promptsubst` and `${(e)x}`),
puts a variable in a subscript (`let "a[$x]=1"`), sets `BASH_ENV` or `ENV`,
or gives a shell text with a variable in it (`eval "echo $x"`).
A command in the value of `PROMPT_COMMAND` or of zsh's `functions` and `aliases` is checked too.
Other quoted text stays plain text; a commit message with such a subscript goes in a file (`git commit -F`).
Text put together from several variables, or that a command or a file supplies, is not read this way.
Quotes and backslashes are removed before that check, as bash removes them,
so `g'i't` and `"g"h` count as `git` and `gh`; such a line holding `$`, a
backtick, a glob or brace character (`*`, `?`, `[`, `{`) or a
backslash-newline is refused too, since an expansion can build the word
(`g$()it`, `$CMD`, `/usr/bin/gi?`).
A `$'…'` string cannot be parsed when it holds an escape outside those the guard decodes,
which bash 3.2, bash 5 and zsh read alike:
`\a \b \e \E \f \n \r \t \v \\ \' \" \?`, `\xHH` and an octal `\nnn`
(`\u`, `\x{…}`, `\M-`, `\C-`, `\c`, `\;` all count,
so `eval $'true \x{3b} git commit …'` is refused),
or one that decodes to NUL, where bash cuts the word and zsh does not,
or to bytes that are not UTF-8 (`$'\xff'`). Simplify the
quoting, for example by passing a multi-line message with `-F <file>` /
`--body-file <file>`. Any other line with such quoting is allowed, as one command
no guard matches (so it never counts as a sandbox-excluded command line).
A command that does parse is refused (`agent-guard[expansion]`) for the same
reason when its name is anything but literal: letters, digits, spaces and `_ . / + : @ % , -`,
with an optional leading `~/` (`[` and `[[` aside). That covers `$CMD push`,
`"$GIT" push`, `/usr/bin/gi? push`, and zsh's `=git push` and `g(i)t` globs.
A `case` statement's subject and patterns (`case "$s" in *.py) …;; esac`) are words, not command names;
the commands in its clauses, and the substitutions in its subject and patterns, are checked as any other.
That check runs before the `uv` rule, which is keyed on the basename:
`${CMD}/uv` has the basename `uv`, yet the shell splits `$CMD` into words.
Redirections written before the command name (`>/dev/null git …`, `2>&1 git …`,
`3<<EOF git …`, `exec 3>&1`) are skipped, as leading `NAME=value` assignments are, so the
command after them is the one checked.
So are redirections between a wrapper's options (`env 2>/dev/null -i git …`),
since bash drops a redirection wherever it stands.
Where an option takes a value (`env -u`, `exec -a`, `time -o`), a word that
looks like a redirection may be the value itself (`env -u '>x' git …`),
and the tokens carry no quoting to tell, so such a wrapper is refused
(`agent-guard[wrapper]`).
A launcher with such a word before its command (`flock 2>f /tmp/l make`) is refused too, whatever it starts:
write the redirection at the end of the command.
On a project runner's line (`uv run >f git …`) and that of a shell given a string to run (`bash 2>f -c '…'`),
the words as written tell a redirection from a quoted argument;
where they are not known and the two readings differ, the line is refused.
So is one with a word that shells read differently (`10>f`, `<<<''`, `<->x`), as on a `git` or `gh` command.
A heredoc's body is data, not shell syntax: an apostrophe in it does not make
the line unparsable. That holds for a body naming `git` or `gh` only when it is
fed to a bare `cat`, `/bin/cat`, `/usr/bin/cat` or `tee` (plain file arguments
and `>` / `>>` only) that starts a command rather than continuing the line
before, in a command that, without its heredoc bodies, holds no `$`, backtick,
parenthesis or brace, no `alias`, and no `eval`, `source`, `.`, `hash` or
`enable` as a word anywhere (after quote removal), in which every other heredoc
is such a sink too, and,
under an unquoted delimiter, holds no `$(…)` or backtick substitution (bash
runs those); never for a heredoc that is not closed, and never in a command
where any line outside a heredoc body ends in a backslash: bash joins that line
with the next, so a `#` at the start of the next line may sit mid-word rather
than open a comment.
A `<<` inside quotes, a `#` comment, arithmetic (`$((…))`, `$[…]`) or a
`${…}` expansion opens no heredoc, so the lines after it are read as commands,
as bash reads them. The delimiter is the whole word after quote removal
(`E"O"F` is `EOF`); a delimiter holding `$` or a backtick is not stripped.
Under an unquoted delimiter, a line of the body that ends in a backslash is joined with the next,
so the closing delimiter may be spelled over two lines, and a delimiter right after such a line closes nothing.
The guard reads one command string, so a `cat` heredoc that writes a script
which a later command runs is beyond it: the agent could write that file with
its own file tools just as well.

The guards answer within 25 seconds (8 under Copilot CLI, whose hook has 10): a command they have not finished checking by then is refused (`agent-guard[deadline]`),
since a harness runs the command when its hook times out.
A commit message file is read only when it is a regular file.

### Files the same line writes

The guards read a body file or a commit message file before the command line runs.
When an earlier command on the line may write that file, because it redirects to it or names it as an operand, the command is refused: write the file in a command of its own.
Commands that only read may name it: `cat`, `grep`, `diff`, `jq`, `sed -n 1,5p`, `prek`, `git status`, `git add` and the like.
Of `cp` and `mv` only the last operand counts, unless an option follows the operands, and of `gh`, `diff` and `git diff` the file of `--output` or `-O`.
Text that stands literally on the line is read and judged together with what the file holds now: `cat > file <<'EOF'` and `tee file <<'EOF'`, and, without a `$`, backtick or backslash in the text, an unquoted delimiter and `echo "text" > file` with one quoted text and a single `>`.
It counts only while every command between that write and the one that reads the file just reads, without a `cd` or a redirection to another file.
A command that writes the file without naming it (`cp drafts/body.md .`, a script) is not seen.

## Per-command overrides

Each guard is overridable by a **visible inline env assignment** so a maintainer
can consciously proceed:

```bash
MAGPIE_ALLOW_MENTIONS=1     gh pr comment 123 --body "@reviewer please take another look"
MAGPIE_ALLOW_COAUTHOR=1     git commit -m "…"            # not for AI co-authorship
MAGPIE_ALLOW_MARK_READY=1   gh pr edit 123 --add-label "ready for maintainer review"
MAGPIE_ALLOW_LEFTHOOK_HOOKS_PATH=1 lefthook install --reset-hooks-path  # whole-user setup is being removed on purpose
MAGPIE_ALLOW_EMPTY_PUSH=1   git push --force …
MAGPIE_ALLOW_NO_VERIFY=1    git commit --no-verify -m "…"  # the prek hooks are skipped on purpose
MAGPIE_ALLOW_VETTED_PATH=1  uv run --project tools/vetted-ops vetted-op-read …  # developing the dispatcher
MAGPIE_ALLOW_SANDBOXED_GIT=1 git rebase upstream/main   # no harness file differs between the two commits
```

Each `MAGPIE_ALLOW_*` override is also honoured when it is set in the hook's own
environment.

`MAGPIE_ALLOW_ANY_CALLER=1` (the `vetted-ops-caller` guard) and `MAGPIE_ALLOW_EMBARGO_TERMS=1` (the `public-surface` guard, after a disclosure has shipped) are the exceptions: they are read from the hook's environment only, like the kill switch below.

`MAGPIE_GUARD_OFF=1` disables every guard at once.
The kill switch is read from the hook's environment only — the environment the
harness starts the hook with, set by whoever launches the agent — never from the
command line: `MAGPIE_GUARD_OFF=1 git commit …` written inline is checked like
`git commit …`.

`MAGPIE_READY_LABEL` overrides the label string the `mark-ready` guard watches
for (default `ready for maintainer review`).

## Wiring

Install the `magpie-agent-guard` plugin:

```text
/plugin marketplace add apache/magpie@stable
/plugin install magpie-agent-guard@apache-magpie
```

`@stable` follows the latest release and starts with `0.9.0`; use `@main` for the development version and until that release is out.

That is the whole installation.
The plugin's
[`hooks/hooks.json`](../../plugins/magpie-agent-guard/hooks/hooks.json)
registers the `PreToolUse` hook and resolves the engine from the plugin root
with `${GROK_PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}`, so the guard runs out of
the installed plugin.
The hook fails closed: a missing `magpie-python` launcher, or a guard engine that exits with anything but `0` or `2`, blocks the call with exit `2` (#3106).
**No
file is copied into any repository, no `settings.local.json` entry is written,
and a git worktree needs no seeding** — it is an ordinary checkout, and the
guard is active in it the moment the plugin is installed.

Skill-owned guards work the same way: the engine discovers every
`skills/<skill>/guards` in the framework tree it is running from, so a skill's
guards take effect where they live and nothing collects or syncs them.
A marketplace install has no such tree — it caches each plugin on its own, as
`<marketplace>/<plugin>/<version>/` — so the engine scans the
`skills/*/guards` of the family plugins installed beside its own, at its own
version (they are released together), else at their most recently installed one.

The guard is its own plugin rather than a hook on `magpie` or on each family
plugin because Claude Code merges hooks from **every** enabled plugin — wiring it
into the families would run it once per enabled family on every shell call. One
dedicated owner runs it exactly once, whatever else is installed.

### Snapshot adopters (`/magpie-setup`)

A project that vendors the framework as a snapshot rather than installing the
plugin wires the hook in the gitignored, per-machine
`.claude/settings.local.json`, with the `claude` entry of
[`snapshot-agent-guard-hooks.json`](../../plugins/magpie-setup/templates/snapshot-agent-guard-hooks.json)
under `hooks.PreToolUse`.
That command loads the engine from the read-only copy staged for the snapshot's version, once that version is the one the harness's `current` file names,
`~/.local/share/apache-magpie/claude/agent-guard/<version>/`, never from the snapshot itself,
and blocks every shell call (exit 2) while that copy is missing.
You stage the copy in your own terminal; [the staged guard engine](../../docs/setup/staged-guard-engine.md) gives the command.
The same file holds the `codex`, `copilot` and `grok` entries for those harnesses' snapshot installs.

Every worktree already symlinks `.apache-magpie/` to the main checkout's
snapshot ([`worktree-init`](../../plugins/magpie-setup/skills/setup/worktree-init.md)), so a worktree reads the same version and loads the same staged copy.
`/magpie-setup update` prints the staging command for the new version before it refreshes the snapshot.

The user-scope secure setup is the `magpie-agent-guard` plugin, which is worktree- and repository-independent by construction; see
[`setup-isolated-setup-install`](../../plugins/magpie-setup/skills/isolated-setup-install/SKILL.md).
The engine runs only as a package (`-m agent_guard`): it imports its sibling modules (`layers`, `policy_source`), so a single copied file such as a pre-plugin `~/.claude/scripts/agent-guard.py` no longer guards anything:
run on its own under `magpie-python`, it blocks every call (exit 2) with a message naming the migration to the plugin, rather than fail open.
Under an older `python3` it cannot parse the engine at all and exits 1, which Claude Code treats as non-blocking: the guard is then off. No code in the file can catch that, so the migration has to reach those setups through `setup-isolated-setup-update`.

### Codex

Codex supports native synchronous `PreToolUse` hooks with the canonical `Bash` event and `tool_input.command`.
Register `PYTHONPATH=<engine-src> magpie-python -m agent_guard --codex` in `.codex/config.toml`.
This repository's [`.codex/config.toml`](../../.codex/config.toml) takes `<engine-src>` from the [staged guard engine](../../docs/setup/staged-guard-engine.md#the-framework-checkout) you staged last, never from the checkout's `tools/`.
It answers with a JSON deny when no copy is staged, when the launcher is missing, and when the engine exits non-zero, because Codex runs the command after a hook exit of 1.
A snapshot install registers the `codex` entry of [`snapshot-agent-guard-hooks.json`](../../plugins/magpie-setup/templates/snapshot-agent-guard-hooks.json) instead, which loads the [staged guard engine](../../docs/setup/staged-guard-engine.md) for the snapshot's version and fails closed without it.
The marketplace plugin's hook also works in Codex without a second registration; it runs the engine without `--codex`, and an event carrying both `turn_id` and `model`, the fields only Codex sends, is answered like `--codex`, so it never answers `ask`, which Codex does not support.
The plugin route has no wrapper around the engine, so a crash there still fails open.
The explicit adapter emits a native JSON deny on guard hits and no output on ordinary calls, leaving Codex approvals in charge.
See the [Codex adapter](../../docs/adapters/harnesses/codex.md#deterministic-guard-rules) for wiring, trust review, and verification.

Prefer the installed plugin for routine adopter sessions; a snapshot install and the framework checkout use the staged copy.
Use `/hooks` to trust the current definition after install or changes.
Project trust alone does not activate an untrusted hook.
Hook errors and timeouts are non-blocking in Codex, and interactive `write_stdin` input is not rechecked.

### OpenCode

The same engine backs OpenCode via the plugin in
[`opencode/plugin.js`](opencode/plugin.js). The plugin exports a V2 default
definition (`id` `magpie.agent-guard`, `setup(ctx)` registering
`ctx.tool.hook("execute.before", ...)`) and a V1 `server()` compatibility
entrypoint (`tool.execute.before`), plus the named `AgentGuardPlugin` export
for older V1 loaders, so one symlinked file serves OpenCode 1.18.29+ and V2.
OpenCode aborts a tool call whose before-execute hook throws, so the plugin
forwards each `bash` (V1) or `shell` (V2) command to
`PYTHONPATH=<framework>/tools/agent-guard/src magpie-python -m agent_guard --opencode` and
throws with the deny reason when the shared core denies it — the OpenCode
equivalent of a Claude `PreToolUse` deny. In V2, the guard resolves the
session's directory from `event.sessionID` and resolves the call's `workdir`
against it when present.
A session OpenCode cannot find falls back to the plugin's location,
and a command that is not a string blocks the call.

Symlink the plugin from the framework checkout into OpenCode's plugin directory
(`.opencode/plugin/` in the project, or `~/.config/opencode/plugin/` globally):

```bash
# For this project:
mkdir -p .opencode/plugin
ln -s "<framework>/tools/agent-guard/opencode/plugin.js" .opencode/plugin/agent-guard.js
# Or, for every project (not both, or the guard runs twice):
mkdir -p ~/.config/opencode/plugin
ln -s "<framework>/tools/agent-guard/opencode/plugin.js" ~/.config/opencode/plugin/agent-guard.js
```

Install `magpie-python` first, as described in [Prerequisites](#prerequisites).
Without it, every guarded call is blocked and the error gives the two install commands.
The plugin must remain a symlink to the file in the framework checkout so its
shared helper and `tools/agent-guard/src` resolve from that real path. A copied
plugin blocks every non-empty `bash` or `shell` call with a message explaining
that it must be symlinked. OpenCode no longer reads `MAGPIE_AGENT_GUARD` and does not use
`.claude/hooks/agent-guard.py`; its engine is the framework checkout's
`tools/agent-guard/src`.

Exit `2` blocks with stdout as the reason, or stderr when stdout is empty.
A launcher failure, exit `126` or `127`, timeout, or signal also blocks;
an error inside the engine itself fails open as documented in
[`docs/security/threat-model.md` C-E5](../../docs/security/threat-model.md#111-claimed-properties)
and [D4](../../docs/security/threat-model.md#112-disclaimed-properties).
The bundled and skill-contributed guards, the `MAGPIE_*` overrides, and the
deny reasons remain identical across harnesses; nothing about a guard is harness-aware.

### Pi

Pi has no hook configuration of its own; extensions intercept tool calls.
Magpie's Pi extension, [`tools/agent-isolation/pi/magpie.ts`](../agent-isolation/pi/magpie.ts),
sends every `bash` command to `PYTHONPATH=<framework>/tools/agent-guard/src magpie-python -m agent_guard --pi` before it runs and blocks the call on exit `2`, using the reason printed on stdout (else stderr).
`--pi` shares the `{"command", "cwd"}` stdin transport with `--opencode`, so the decisions and reasons are identical.
As in the shell adapters, a missing `magpie-python` blocks the call with the two install commands, and so does every launcher failure (no Python 3.14, an unsafe start directory), which the launcher reports with exit `2`, an interpreter the launcher cannot exec (exit `126` or `127`), a guard that runs longer than the shell adapters' 30 seconds, and a launcher or interpreter killed by a signal; an error inside the engine itself fails open.

The extension is installed **once per user**, never per repository, by the
framework's Pi package:

```bash
pi install git:github.com/apache/magpie@stable
```

It resolves the engine's source directory relative to its own file, so the installed package carries everything it runs except `magpie-python`, which is installed once to `~/.local/bin`.
The same extension adds the permission rules and the OS sandbox for bash; see [the Pi harness](../../docs/adapters/harnesses/pi.md).

### Goose

Goose runs hooks shipped in a plugin. The Magpie Goose plugin's
[`hooks/hooks.json`](../../hooks/hooks.json) registers a `PreToolUse` hook,
[`tools/agent-isolation/goose/hook.ts`](../agent-isolation/goose/hook.ts),
which sends every `shell` command to `magpie-python -m agent_guard --goose` the same way, through the helper it shares with the Pi extension ([`pi/guard.ts`](../agent-isolation/pi/guard.ts)).
`--goose` shares the `{"command", "cwd"}` stdin transport with `--opencode` and `--pi`, so the decisions and reasons are identical.
A missing launcher or a launcher failure blocks the call and an error inside the engine fails open, as for Pi, while a crash of the hook itself fails closed (`on_failure: block`).

The plugin is installed **once per user**, never per repository:

```bash
goose plugin install https://github.com/apache/magpie
```

The same hook applies the baseline's deny rules, and `agent-iso goose` runs the
whole Goose process in an OS sandbox; see [the Goose harness](../../docs/adapters/harnesses/goose.md).

### Kiro CLI

The same engine backs [Kiro CLI](https://kiro.dev/docs/hooks/) via its `PreToolUse` hook.
Kiro 3.x has two harnesses: interactive `kiro-cli` runs **V3** by default, and a headless (`--no-interactive`) run with no harness flag runs **V2** unless `--trust-all-tools` is passed.
The V3 hook is the primary form.

Copy [`plugins/magpie-setup/templates/kiro-agent-guard-hook.json`](../../plugins/magpie-setup/templates/kiro-agent-guard-hook.json) to `.kiro/hooks/magpie-agent-guard.json`.
A standalone workspace hook applies to every agent in the workspace, so no agent file needs editing.
Its `matcher` is `shell`, Kiro's built-in category for every shell tool, rather than the tool ID `execute_bash`:
a hook whose matcher misses the shell tool never runs, so a renamed shell tool would turn the guard off with no error.
With Kiro CLI 3.12.1 the hook runs for the shell tool and not for a file read.
Kiro pipes the event to the hook command on stdin:

```json
{"hook_event_name": "PreToolUse", "tool_name": "execute_bash", "tool_input": {"command": "…", "description": "…", "cwd": "…"}, "cwd": "…", "session_id": "…"}
```

Exit `2` blocks the tool call and returns the hook's stderr to the model; any other non-zero exit only warns and lets the call through ([hook types](https://kiro.dev/docs/hooks/types/)).
So `-m agent_guard --kiro` matches the shell tool, runs the shared core, and on a deny writes the reason to stderr and exits `2`, the Kiro equivalent of a Claude `PreToolUse` deny.
The template's launcher check and engine check also exit `2` with a message, so a missing launcher or engine refuses the call instead of running unguarded.
The command also runs the engine without `exec` and turns any exit other than `0` or `2` into a deny, so an engine that fails to run (for example a wrong `MAGPIE_AGENT_GUARD_SRC`, which exits `1`) refuses the call too, where Kiro would otherwise only warn and allow it.

**Kiro CLI 2.x / `--v2`.**
The V2 harness reads hooks from the agent configuration's `hooks` field instead ([reference](https://kiro.dev/docs/hooks/)), with the event name `preToolUse` and the shell tool named `shell`; the same engine accepts both:

```json
{
  "hooks": {
    "preToolUse": [
      {
        "matcher": "execute_bash",
        "command": "[ -x \"$HOME/.local/bin/magpie-python\" ] || { l=$(command -p ls -d \"$HOME\"/.claude/plugins/cache/*/magpie-setup/*/launcher/magpie-python 2>/dev/null | command -p sort -V | command -p tail -n 1); printf 'agent-guard: blocked, the Magpie launcher (~/.local/bin/magpie-python) is not installed. Run these in your own terminal, then retry:\\n    uv python install 3.14\\n    install -m 0755 %s ~/.local/bin/magpie-python\\n' \"${l:-<your Magpie release clone>/plugins/magpie-setup/launcher/magpie-python}\" >&2; exit 2; }; src=$MAGPIE_AGENT_GUARD_SRC; if [ -z \"$src\" ]; then b=\"$HOME/.local/share/apache-magpie/kiro/agent-guard\"; v=$(command -p head -n 1 \"$b/current\" 2>/dev/null); case $v in [0-9]*) case $v in *[!0-9A-Za-z.+-]*) ok=;; *) ok=1;; esac;; *) ok=;; esac; src=\"$b/$v/tools/agent-guard/src\"; [ -n \"$ok\" ] && [ -r \"$src/agent_guard/__init__.py\" ] || { printf 'agent-guard: blocked, no staged guard engine for Kiro (current: %s) and MAGPIE_AGENT_GUARD_SRC is not set. Stage it in your own terminal with sh <your Magpie release clone>/tools/agent-guard/stage-engine.sh kiro, see https://github.com/apache/magpie/blob/main/docs/setup/staged-guard-engine.md#kiro-without-a-snapshot\\n' \"${v:-none}\" >&2; exit 2; }; fi; PYTHONPATH=\"$src\" \"$HOME/.local/bin/magpie-python\" -m agent_guard --kiro; rc=$?; case $rc in 0|2) exit $rc;; esac; printf 'agent-guard: blocked, the guard engine failed to run (exit %s); check the staged engine or MAGPIE_AGENT_GUARD_SRC\\n' \"$rc\" >&2; exit 2"
      }
    ]
  }
}
```

On first launch V3 rewrites such an agent file to its own format, keeping a `.bak` copy.
A `.kiro/hooks` guard does not apply to `--v2` runs: a `git commit --dry-run --no-verify` ran unguarded in a `--v2` headless run.

The engine is one shared, harness-agnostic package (`--kiro` only selects the I/O adapter), run as `PYTHONPATH=<src> magpie-python -m agent_guard`, where `<src>` is the directory holding `agent_guard/`.
The hook loads the read-only copy staged for Kiro under `~/.local/share/apache-magpie/kiro/agent-guard/`, the version its `current` file names:
stage it in your own terminal with `tools/agent-guard/stage-engine.sh kiro` from a clone of the release tag you installed ([Kiro without a snapshot](../../docs/setup/staged-guard-engine.md#kiro-without-a-snapshot)).
`MAGPIE_AGENT_GUARD_SRC` overrides it, for example with `tools/agent-guard/src` in a framework checkout.
While neither is there the hook exits `2` and refuses every call, rather than run unguarded.
The staged copy is protected only by being read-only; full protection against tampering needs the whole agent inside a sandbox ([`tools/agent-isolation`](../agent-isolation/), a container or a VM).
Under [`kiro-iso`](../../docs/adapters/harnesses/kiro.md#clean-environment-wrapper) the wrapper keeps `MAGPIE_AGENT_GUARD_SRC` (a path, not a credential) when it is set in the caller's environment, and `HOME`, so both forms keep working in its otherwise clean environment.
A single copied engine file, such as the retired `.claude/hooks/agent-guard.py`, no longer works: on its own it blocks every call.

Because every harness calls `evaluate()`, the bundled and skill-contributed
guards, the `MAGPIE_*` overrides, and the deny reasons are identical to the
Claude Code and OpenCode paths.
Verified with Kiro CLI 3.12.1 on macOS: the V3 hook and the V2 agent configuration each deny `git commit --dry-run --no-verify` with the `agent-guard[no-verify]` reason and allow `git status --short`, also with `--trust-all-tools`.

### Antigravity

The same engine backs [Antigravity](https://antigravity.google/docs/hooks/) (CLI, App and IDE) via its `PreToolUse` hook on the `run_command` tool.
Antigravity pipes the event on stdin — the shell command is `toolCall.args.CommandLine`, the workspace roots are `workspacePaths` — and reads a JSON decision from stdout.
`-m agent_guard --antigravity` runs the shared core and prints `{"decision": "deny", "reason": …}` on a deny, which blocks the call and returns the reason to the model; anything else prints `{"decision": "allow"}`, which defers to the user's own permission rules rather than approving the call.
The hook runs with its `hooks.json` directory as the working directory, so Git checks use the command's `Cwd`, else the first workspace root.

The guard is registered **once per user**, in `~/.gemini/config/hooks.json`, never per repository.
The shipped registration is [`tools/agent-isolation/antigravity/hooks.json`](../agent-isolation/antigravity/hooks.json); the [`setup-isolated-setup-install`](../../plugins/magpie-setup/skills/isolated-setup-install/SKILL.md) skill merges it while preserving unrelated hooks.
It points at the engine inside the installed Magpie plugin:

```json
{
  "magpie-agent-guard": {
    "PreToolUse": [
      {
        "matcher": "run_command",
        "hooks": [
          {
            "type": "command",
            "command": "[ -x \"$HOME/.local/bin/magpie-python\" ] || { printf '%s\\n' '{\"decision\": \"deny\", \"reason\": \"agent-guard: blocked, the Magpie launcher (~/.local/bin/magpie-python) is not installed. Run these in your own terminal, then retry: uv python install 3.14, then install -m 0755 ~/.gemini/config/plugins/magpie/plugins/magpie-setup/launcher/magpie-python ~/.local/bin/magpie-python\"}'; exit 0; }; [ -f \"${HOME}/.gemini/config/plugins/magpie/tools/agent-guard/src/agent_guard/__init__.py\" ] || { printf '%s\\n' '{\"decision\": \"deny\", \"reason\": \"agent-guard: blocked, the guard engine is not at the PYTHONPATH the hook in ~/.gemini/config/hooks.json sets (the Magpie plugin moved or is not installed). In your own terminal, find the plugin path with agy plugin list --json, point the hook at its tools/agent-guard/src, then retry.\"}'; exit 0; }; PYTHONPATH=\"${HOME}/.gemini/config/plugins/magpie/tools/agent-guard/src\" \"$HOME/.local/bin/magpie-python\" -m agent_guard --antigravity || printf '%s\\n' '{\"decision\": \"deny\", \"reason\": \"agent-guard: blocked, the guard did not start or did not finish (magpie-python exited non-zero; Antigravity logs its message). Run magpie-python -c pass in your own terminal: if it fails, fix what it reports; if it succeeds, the guard itself failed, so read the hook log. Then retry.\"}'",
            "timeout": 30
          }
        ]
      }
    ]
  }
}
```

Antigravity runs the hook command through a shell, so `${HOME}` expands and the file carries no username.
Antigravity blocks a call only when the hook exits 0 with a deny decision on stdout; it logs and ignores any other exit, so a hook that exits 2 lets the call through.
The command therefore never exits non-zero: without `magpie-python` it prints a deny naming the install commands,
without the engine at its `PYTHONPATH` a deny naming `agy plugin list --json`,
and when the launcher refuses or the guard fails a deny pointing at `magpie-python -c pass`.
A hook that times out still fails open.
For a framework checkout or snapshot instead of the plugin, replace both occurrences of the path with that tree's engine; `sandbox-lint --antigravity` accepts only this command, with that path changed.
Verified against Antigravity CLI 1.3.6 and 1.5.23 on macOS: `agy plugin install` staged the engine at the path above, the hook received the event, a deny blocked the command with the reason shown to the model, and an allow fell through to the permission prompt.

A registration Antigravity never loads, or a hook that times out, leaves the session running unguarded, so verify a known denial after installation.
The hook covers shell commands; native file, browser and MCP tools still need the permission rules, and shell execution still needs the terminal sandbox.
See the [harness contract](../../docs/adapters/harnesses/antigravity.md).

### Copilot CLI

The repository's [`.github/hooks/magpie.json`](../../.github/hooks/magpie.json)
wires the `--copilot` adapter to Copilot CLI's `preToolUse` event (the
PascalCase `PreToolUse` payload is accepted too).
It loads the [staged guard engine](../../docs/setup/staged-guard-engine.md#the-framework-checkout) you staged last,
and denies every shell call while no copy is staged, the launcher is missing, or the engine fails to run.
The adapter prints one JSON decision on stdout and exits `0`:

- a guard hit → `permissionDecision: "deny"` with the reason;
- one simple read-only command (`gh pr view`, `gh issue list`, `gh search`,
  `git status/diff/log`, `gh api <path>`, `vetted-op-read`) →
  `"allow"`, so reads never prompt.
  `gh` and `git` are matched by their bare names, with the subcommand first
  and only the options listed for it in
  [`copilot.py`](src/agent_guard/harnesses/copilot.py);
  a `gh` read also names no host other than `github.com`;
  a `git` read runs inside a repository, and `git diff` names no path outside the working directory;
  `vetted-op-read` matches only in its one exact launch form, through the launcher,
  `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller <name> <operation> …`,
  optionally with `--save <file>` (the dispatcher's own name rule, at most 100 characters) or `--dry-run`
  before the operation and no option after it, with the launch words written unquoted;
- anything else, including any compound command or write → no output, and
  Copilot's normal permission flow decides.

Manual registration, with the path replaced by the resolved framework directory:

```json
{
  "version": 1,
  "hooks": {
    "preToolUse": [
      {
        "type": "command",
        "bash": "PYTHONPATH=\"/absolute/path/to/magpie/tools/agent-guard/src\" \"$HOME/.local/bin/magpie-python\" -m agent_guard --copilot",
        "timeoutSec": 10
      }
    ]
  }
}
```

A snapshot install registers the `copilot` entry of
[`snapshot-agent-guard-hooks.json`](../../plugins/magpie-setup/templates/snapshot-agent-guard-hooks.json) instead,
which loads the [staged guard engine](../../docs/setup/staged-guard-engine.md) for the snapshot's version and fails closed without it.

See [the Copilot install lifecycle](../../docs/adapters/harnesses/copilot.md#install).

### Grok

The setup project-hook template
[`plugins/magpie-setup/templates/grok-agent-guard-hook.json`](../../plugins/magpie-setup/templates/grok-agent-guard-hook.json)
uses Grok's `PreToolUse` event with the `Bash|monitor` matcher and invokes `--grok`,
loading the [staged guard engine](../../docs/setup/staged-guard-engine.md#the-framework-checkout) you staged last for Grok, never the checkout's own.
A snapshot install uses the `grok` entry of
[`snapshot-agent-guard-hooks.json`](../../plugins/magpie-setup/templates/snapshot-agent-guard-hooks.json) instead,
which loads the [staged guard engine](../../docs/setup/staged-guard-engine.md) for the snapshot's version and fails closed without it.
The Magpie repository itself relies on the enabled marketplace plugin instead,
so it does not also commit the active project hook.
The payload contract was verified with Grok Build 1.0.46
(`2765805b9442`) using a real captured event whose concrete shell tool was
`run_terminal_command`. Marketplace/plugin loading and failure behavior were
additionally verified on Grok Build 1.0.50 (`c58f321264ba`).
Grok Build 1.0.106 (`f5c6f2a85b5a`) also runs a command from its `monitor` tool.
Grok does not map the Claude Code matcher `Monitor` to that tool,
so the plugin hook and both templates name it as `monitor`.

Grok sends the command in `toolInput.command`, from either tool.
The adapter forwards that command and an optional string `cwd` to the shared
`evaluate()` core.
A guard hit returns Grok's deny decision with the shared reason.
An allowed shell command exits 0 without emitting a decision.

Marketplace installs do not need a second repository-local hook merely to reach
the executable.
The plugin registers its Grok-compatible hook in `hooks/hooks.json`, resolves
the bundled runtime with `${GROK_PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}`, and
selects the Grok adapter from the incoming camelCase hook payload.
The runtime is materialized as real files inside the plugin because Grok's
local plugin installation does not preserve the former out-of-root symlink.

Framework checkouts and pinned snapshots may use the Magpie-owned project hook.
Project hooks remain trust-gated by Grok.
Magpie must never grant or reset that trust on the operator's behalf.

Malformed or unrelated events handled inside the adapter fail open by
returning exit 0.

Hook-process failure is different. On Grok Build 1.0.50, a bare exit 2 with no
deny JSON blocked the shell tool call, and a missing Python hook target that
exited 2 was also blocked. Installation verification should still include a
known live denial so wiring, packaging, and runtime policy are exercised
together.

See the [Grok adapter contract](../../docs/adapters/harnesses/grok.md).

### Junie CLI

Junie's Early Access `PreToolUse` payload uses `tool_name` and `tool_input`;
the no-argument dispatcher would route it to the Claude adapter,
whose `hookSpecificOutput` deny Junie ignores and exit 0 would let the command run.
Junie hooks must therefore invoke `--junie` explicitly.
The adapter handles `Bash` plus documented `file_path` inputs for `Read`, `Write` and `Edit`,
and parseable `apply_patch` paths; it denies malformed events and protected credential/config paths.
It blocks with exit `2`, a top-level `decision` JSON, and a stderr reason.
Configure `blockOnError` and `strictJsonOutput` to make hook failures block the matched call.
Do not infer coverage for `Glob`, `Grep`, MCP, hooks themselves, or Junie's IDE plugin.
See [the Junie adapter](../../docs/adapters/harnesses/junie.md).

### Freehand

Microsoft Freehand has no sandbox and no approval prompt, so its
[`pre_bash` hook](https://github.com/microsoft/FreeHand/blob/main/docs/config.md#commands-trust-and-hooks)
is its only action guard.
Freehand pipes `{"event": "pre_bash", "session": …, "cwd": …, "command": …}` to the hook on stdin
and **blocks** the command on any non-zero exit, a timeout, or a hook that cannot start,
returning the hook's stderr, else its stdout, to the model.
`-m agent_guard --freehand` shares the `{"command", "cwd"}` transport with `--opencode`, `--pi` and `--goose`:
on a deny it writes the reason to stdout and exits `2`.

Register it in `~/.freehand/config.json`; Freehand never reads hooks from a repository:

```json
{
  "hooks": {
    "pre_bash": [
      {
        "command": "[ -x \"$HOME/.local/bin/magpie-python\" ] || { l=$(command -p ls -d \"$HOME\"/.claude/plugins/cache/*/magpie-setup/*/launcher/magpie-python 2>/dev/null | command -p sort -V | command -p tail -n 1); printf 'agent-guard: blocked, the Magpie launcher (~/.local/bin/magpie-python) is not installed. Run these in your own terminal, then retry:\\n    uv python install 3.14\\n    install -m 0755 %s ~/.local/bin/magpie-python\\n' \"${l:-<your Magpie release clone>/plugins/magpie-setup/launcher/magpie-python}\" >&2; exit 2; }; src=$MAGPIE_AGENT_GUARD_SRC; if [ -z \"$src\" ]; then b=\"$HOME/.local/share/apache-magpie/freehand/agent-guard\"; v=$(command -p head -n 1 \"$b/current\" 2>/dev/null); case $v in [0-9]*) case $v in *[!0-9A-Za-z.+-]*) ok=;; *) ok=1;; esac;; *) ok=;; esac; src=\"$b/$v/tools/agent-guard/src\"; [ -n \"$ok\" ] && [ -r \"$src/agent_guard/__init__.py\" ] || { printf 'agent-guard: blocked, no staged guard engine for Freehand (current: %s) and MAGPIE_AGENT_GUARD_SRC is not set. Stage it in your own terminal with sh <your Magpie release clone>/tools/agent-guard/stage-engine.sh freehand, see https://github.com/apache/magpie/blob/main/docs/setup/staged-guard-engine.md#freehand-without-a-snapshot\\n' \"${v:-none}\" >&2; exit 2; }; fi; PYTHONPATH=\"$src\" \"$HOME/.local/bin/magpie-python\" -m agent_guard --freehand",
        "timeout_s": 10
      }
    ]
  }
}
```

The hook loads the read-only copy staged under `~/.local/share/apache-magpie/freehand/agent-guard/`,
at the version its `current` file names. Stage it in your own terminal with
`tools/agent-guard/stage-engine.sh freehand` from a clone of the release tag you installed
([Freehand without a snapshot](../../docs/setup/staged-guard-engine.md#freehand-without-a-snapshot)).
`MAGPIE_AGENT_GUARD_SRC`, when set, overrides that staged copy.
If the launcher or staged engine is missing, `current` is invalid, or the engine fails or times out,
the hook returns non-zero and Freehand refuses the command rather than run it unguarded.
The hook covers only the bash tool, which is the only tool Freehand has; MCP servers are not covered.
Run Freehand inside the isolation described in [the Freehand adapter](../../docs/adapters/harnesses/freehand.md).

### Harness-neutral path (any runtime)

For runtimes without a wired pre-tool hook adapter, the engine ships two
CLI modes that allow enforcement without a harness-specific adapter:

**`--check <command…>`** — inspects the command and reports allow/deny without
executing it. Exits `0` on allow (silent), `2` on deny (reason on stdout), or
`64` (usage) when no command is supplied — `64` is deliberately distinct from
the deny code so a caller testing `$? -eq 2` never mistakes a misinvocation for
a policy block. Shell scripts and wrappers can inspect the exit code before
proceeding:

```bash
reason=$(PYTHONPATH=/path/to/agent-guard/src magpie-python -m agent_guard --check git push origin main)
if [ $? -eq 2 ]; then
  echo "blocked: $reason" >&2
  exit 1
fi
git push origin main
```

**`--exec <command…>`** — inspects the command then exec-replaces this process
with it on allow. On deny it prints the reason to stderr and exits `2`. The
exec'd command's own exit code and output are indistinguishable from a direct
invocation, making `--exec` suitable as a transparent wrapper:

```bash
# Shell alias in project .envrc / .bashrc. Safe: aliases are invisible to the
# execvp that --exec uses, so the bare name resolves to the real binary.
alias git='PYTHONPATH=/path/to/agent-guard/src magpie-python -m agent_guard --exec git'
alias gh='PYTHONPATH=/path/to/agent-guard/src magpie-python -m agent_guard --exec gh'

# Wrapper script named 'git' earlier on $PATH than the real one. It MUST exec
# the real git by ABSOLUTE path — passing the bare name 'git' would make --exec
# re-resolve it through $PATH, find this wrapper again, and loop. Adjust the
# path to your real git (`command -v git` with this wrapper off $PATH).
#!/usr/bin/env bash
exec env PYTHONPATH=/path/to/agent-guard/src magpie-python -m agent_guard --exec /usr/bin/git "$@"
```

On Windows, `--exec` runs the command with `subprocess.run` instead.
A program name whose last part ends in a dot or a space, or holds a `:` (a data stream), is refused, since Windows would open a different file than the one named.
A bare name gets `.exe` when it has no extension and is looked up in the absolute `PATH` entries only, never in the working directory; pass a path to run a program from there.
A `.bat` or `.cmd` target is refused when an argument contains a character `cmd.exe` acts on (`"`, `%`, `!`, `^`, `&`, `|`, `<`, `>`, `(`, `)` or a line break), because `cmd.exe` reads a batch file's arguments again by its own rules.

Both modes use the same `evaluate()` core as the Claude Code and OpenCode
adapters, so the guard decisions are identical regardless of which path you use.
Both are **fail-open**: an error in the engine never hard-blocks the user (and `--exec`
bounds any accidental wrapper recursion instead of looping forever).
A [contributed guard](#contributing-guards) that raises refuses the command instead.
A deny never turns into an allow on the way out:
a character the output stream cannot encode is written as a backslash escape
(a lone surrogate, which a JSON `\udcff` escape in the event can put in a reason, always is),
and when writing a deny still fails, every entry point and harness adapter exits 2,
which blocks the call wherever the harness reads exit 2 as a block.

Run the engine as `PYTHONPATH=<src> magpie-python -m agent_guard --check …` (or `--exec …`),
where `<src>` is `tools/agent-guard/src` inside the framework checkout,
the installed plugin, or the [staged copy](../../docs/setup/staged-guard-engine.md) of a snapshot install
(`~/.local/share/apache-magpie/<harness>/agent-guard/<version>/tools/agent-guard/src`);
the package is the same and works for all three modes.

## Contributing guards

The hook is **wired once**. Beyond the two bundled guards, additional guards are
discovered at runtime from every `*.py` in a discovered guard directory — any
directory listed in `$MAGPIE_GUARD_DIRS` (colon-separated), then every
`plugins/*/skills/*/guards` and `skills/*/guards` in the framework tree the
engine runs from (or, from a marketplace install, in the family plugins cached
beside it), then the
`guards.d` sibling of the running script. **No `settings.json` change and no
install step is needed to add a guard.**

A skill owns its guards by shipping them under `skills/<skill>/guards/*.py`.
The engine discovers them there — it resolves the framework tree it is running
from and scans every `skills/*/guards` in it, alongside its own bundled
`guards.d`. Nothing collects or copies them, so a new guard is live as soon as
the framework is. (A single self-contained copy of the engine, with no framework
tree above it, sees only its own `guards.d` and whatever `$MAGPIE_GUARD_DIRS`
names.) A guard file is **import-free** — it defines:

- `TRIGGERS` — optional list of command families to pre-filter on (`"gh"`,
  `"git:commit"`, `"git:push"`, …); omit to run on every guarded command.
  Vetted writes have their own families (`"vetted-op:pr-add-label"`, `"vetted-op:pr-comment"`),
  so a guard written for the `gh` form keeps its rule when the skill moves the
  call into the operation, whether it runs through `vetted-op` or the unprompted
  `vetted-op-label`.
- `guard(ctx)` — returns a deny-reason string to block, or `None` to allow.
  `ctx` is the `GuardContext`: `ctx.argv`, `ctx.raw`, `ctx.override(*names)`,
  `ctx.gh_subcommand()`, `ctx.vetted_op()` (`(operation, arguments)` for a
  `vetted-op` launch), `ctx.vetted_policy()` (the policy that launch acts on,
  with its `upstream_repo` — the repository a `pr-add-label` or `pr-comment` write reaches,
  which the command line never names; found and authorised as the dispatcher
  finds it, so a `--policy-from` directory is checked against the operator's own
  checkout list before anything in it is read), `ctx.words` (`argv` without the shell's redirections),
  `ctx.gh_api_endpoint()`, `ctx.opt(short, long)` (last value),
  `ctx.opts(short, long)` (every value of a repeated flag), `ctx.gh_body(...)`,
  `ctx.gh_built_text()` (whether the shell puts text in the title or body that the line does not show),
  `ctx.vetted_dry_run()` (whether the dispatcher is only previewing a command),
  `ctx.vetted_comment_body()` (the workspace file for `pr-comment`, or `None` if unreadable),
  `ctx.mentions(text)`, `ctx.positional_after(token)`, `ctx.positionals_after(token)`, `ctx.repo_flag()`,
  `ctx.private_destination(repo)`, `ctx.verified_upstreams()`,
  `ctx.remote_repositories()` and `ctx.repository_names(repo)` (see below),
  `ctx.forbidden_terms(text, target=…, trusted_target=…)` (the labels of the disclosure terms in `text`;
  with `target` the framework repository, its own names pass, see `forbidden_terms` below),
  `ctx.hook_override(*names)` (whether one of `names` is exactly `1` in the hook's own environment,
  or `MAGPIE_GUARD_OFF` is set there; never the command line),
  `ctx.source` (this command's words as written, quoting and expansions included),
  `ctx.earlier` (the segments that run before this one on the line),
  `ctx.run(args)`, `ctx.ready_label`,
  `ctx.cwd` (the directory this command runs in, after any `cd` earlier on the line, `env -C` and `git -C`, or `None` when it is unknown)
  and `ctx.repository_redirected`
  (see the per-command context [above](#guards)),
  and `ctx.cwd_assumed`
  (the harness named no directory, so the line started in the hook's own one, only where the session started).
  `ctx.run` runs in `ctx.cwd`, or in the hook's own directory when that is `None`,
  so a guard that widens what it allows from a directory-dependent answer checks `ctx.cwd` (and `ctx.repository_redirected`) first.
  `ctx.vetted_policy()` is `None` when the directory is unknown,
  and `ctx.gh_body()`, `ctx.gh_api_posted_text()` and `ctx.gh_input_json()` read a relative file from `ctx.cwd`, treating it as unreadable when that is `None`.
  They read only a regular file of at most 1 MiB, opened without blocking:
  a FIFO, a device (`/dev/stdin`) or a larger file is unreadable,
  so no file a command names can hold the hook past its timeout.
  `ctx.cwd` is `None` on many ordinary lines, so a guard must not assume a string there:
  a guard that raises while it is `None` refuses the command (`agent-guard[<guard file>]`, naming the exception) instead of being skipped,
  while one that raises on a known directory is still skipped, as before.

  `ctx.private_destination(repo)` is the way a guard widens a rule for a
  private destination; a guard never reads the trust inputs itself.
  A value that narrows a check comes only from what the agent cannot write,
  so it answers `True` only when all of this holds:
  - `ctx.cwd` is known, the command is not `repository_redirected`,
    and the checkout there has a `.apache-magpie-overrides/project.md`
    committed at HEAD (`git show`, never the working tree)
    naming exactly one `tracker_repo`;
  - that tracker's own `project.md`, as GitHub serves it from its default branch,
    names itself `tracker_repo`;
  - `repo` is that tracker, or is listed in `private_repos` of that GitHub manifest
    (`repo`'s own manifest is never read, so a repository cannot list itself);
    a listed repository counts only when that manifest also names an `upstream_repo`
    and GitHub reports the tracker `private` too, since a public tracker could list anything;
  - `repo` is not `apache/magpie`, an `upstream_repo`
    (from the GitHub manifest, plus any the local one adds),
    or a fork of one (same name under another owner) outside the tracker's owner;
  - GitHub reports `repo`'s `visibility` as `private` (not `internal`);
  - every manifest cell used is wholly a list of `owner/name` slugs,
    so a TODO note or a placeholder declares nothing.

  It judges only the repository it is given.
  The calling guard establishes that `repo` is exactly where the command acts:
  one explicit repository,
  no `GH_HOST`, `GH_REPO` or `GH_CONFIG_DIR` in the hook's environment,
  and nothing earlier on the line that moves the command
  to another checkout or host.

  `ctx.verified_upstreams()` is the way a guard tells a repository unrelated to
  the project from one that may be its upstream: the tracker found and confirmed
  as above, and private on GitHub, its GitHub manifest's `upstream_repo` plus any
  the local HEAD manifest adds; `None` when that manifest names none or on any
  failure, so a guard then treats every repository as a possible upstream.
  `ctx.remote_repositories()` is every `owner/name` that `git remote -v` prints in `ctx.cwd`
  (fetch and push URLs, after `insteadOf` and `pushurl`, a partial clone's filter aside),
  or `None` when the directory is unknown, git may be repointed,
  or a remote is not one whose plain `owner/name` can be read.
  `ctx.repository_names(repo)` is the names GitHub gives a plain `owner/name`,
  lowercased: its own after any rename or transfer,
  and, for a fork, its parent's and its source's;
  `None` on any other answer or failure.
  A guard comparing a repository with an upstream compares these as well,
  so neither a renamed upstream nor a fork under another name passes as unrelated.
  Every `git` lookup of these methods runs with `--no-lazy-fetch`
  as well as the engine's safe `git` configuration,
  so a partial clone fetches nothing;
  git before 2.44 rejects the option, so the lookup fails and nothing is exempt.

  Every lookup of one command, across all its segments and guards
  and all these methods,
  runs before one deadline (`PRIVATE_DESTINATION_BUDGET` seconds after the first)
  in a daemon thread;
  at the deadline the hook stops waiting
  and itself kills every `git` or `gh` child whose start has completed by then,
  on POSIX together with the process group the child leads,
  so neither that child nor a process it started in that group outlives the hook.
  Once the hook stops waiting, no lookup begins to start another child.
  A child whose start was already under way then and completes later
  is killed by the lookup that started it while the hook process still runs;
  one still starting when the hook exits,
  such as one whose `exec` stalls on a hung mount on `PATH`,
  can outlive the hook.
  The budget stays below the smallest hook timeout a shipped adapter sets
  (Copilot CLI's `timeoutSec: 10`),
  so these lookups alone never reach a hook timeout,
  which some harnesses treat as allow;
  other guards' own lookups are bounded separately.
  Each answer, `False` included,
  each read of the manifest committed at HEAD of a checkout,
  and each manifest fetch from GitHub, failed ones included,
  is kept for the rest of the command, so nothing is asked twice.
  Any error, timeout or missing data answers `False`, and the guard keeps its strict rule.
  Local values (`.apache-magpie-local/`, `user.md`, the working tree)
  may only widen what a guard checks, never narrow it.

  `ctx.forbidden_terms` scans with
  [`forbidden_terms.py`](src/agent_guard/forbidden_terms.py), generated from
  `tools/vcs/src/magpie_vcs/publication.py` by `tools/dev/sync-forbidden-terms.py`
  (and its pre-commit hook); a guard keeps no term list of its own.

  `ctx.vetted_policy()` runs `policy_source.resolve` from
  [`policy_source.py`](src/agent_guard/policy_source.py), a generated copy of
  `tools/vetted-ops/src/vetted_ops/policy_source.py`. The guard and the write
  dispatcher both use that module's discovery and checkout checks.
  Edit the vetted-ops file; `tools/dev/sync-policy-source.py` (and its
  pre-commit hook) carries it across.

A relative path in `ctx.gh_body(...)`, `ctx.gh_input_json()` and `ctx.gh_api_posted_text()`
is read from the directory the command runs in, following a `cd` earlier on the line and `env -C`.
Where a `cd` may or may not have happened, the file must be readable in each possible directory.
A file that cannot be read is reported as unreadable, never as empty text.

A guard that raises refuses the command (`agent-guard[guard-error]`), naming the guard and the exception:
its rule could not be checked.
A guard file that fails to import is skipped (a broken contribution never breaks
the shell), and so, where the directory is known, is a guard that raises;
a guard that must fail closed catches its own errors and returns a reason.

Commands behind a wrapper the engine does not look through (`sudo`, `doas`,
`strace`, `ltrace`, `watch`, `ionice`, `chrt`, `taskset`, `flock`, `unbuffer`,
`find`, `parallel`) that name `git` or `gh` as a word carry the `"opaque-wrapper"`
family, so a guard that must refuse what it cannot read can list it in `TRIGGERS`.
`git`, `gh` and those wrappers are read in any letter case (`GIT`, `Gh`):
a case-insensitive filesystem runs them as the lowercase command.

See `guards.d/no_verify_commit.py` for the template, and
`skills/pr-management-triage/guards/` for real examples.

## Tests

```bash
uv run --directory tools/agent-guard --group dev pytest
```

Table-driven tests feed synthetic `PreToolUse` events to `dispatch()` and assert
allow vs. deny. The `gh` / `git` lookups the guards make are monkeypatched.
`tests/test_public_surface_corpus.py` runs every case of the shared corpus
[`tests/public-surface-corpus.json`](tests/public-surface-corpus.json)
([layout](tests/public-surface-corpus.md)) through `dispatch()` and the
`public-surface` guard.
